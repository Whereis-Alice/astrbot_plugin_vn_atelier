// SPDX-License-Identifier: AGPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using Playnite.SDK;
using Playnite.SDK.Events;
using Playnite.SDK.Models;
using Playnite.SDK.Plugins;

namespace GalAtelier
{
    public sealed class GalAtelierPlugin : GenericPlugin
    {
        public override Guid Id { get; } = new Guid("b7b2a37b-7bae-451d-9d9b-b892d8f2952d");
        const string Name = "Gal 工房";
        const string ConfigFile = "connection.json";
        const string ReceiptFile = "shelf.json";
        readonly IPlayniteAPI api;
        readonly Bridge bridge;
        readonly SettingsPage settings;
        readonly CancellationTokenSource stop = new CancellationTokenSource();
        readonly Dispatcher dispatcher;
        readonly Timer timer;
        readonly object schedule = new object();
        readonly ILogger log = LogManager.GetLogger();
        int running, retries, revision;
        bool queued, started, manual;
        CancellationTokenSource transfer;
        internal Options Config { get; private set; }
        internal Receipt Current { get; private set; }
        internal string Message { get; private set; }
        internal event Action Changed;
        internal List<Work> Local { get; private set; } = new List<Work>();

        public GalAtelierPlugin(IPlayniteAPI api) : base(api)
        {
            this.api = api;
            Properties = new GenericPluginProperties { HasSettings = true };
            dispatcher = api.MainView.UIDispatcher;
            bridge = new Bridge(GetPluginUserDataPath());
            try { Config = bridge.Read<Options>(ConfigFile); }
            catch { Config = new Options(); log.Warn("Gal 工房 · 配置不可读，已暂停同步"); }
            try { Current = bridge.Read<Receipt>(ReceiptFile); }
            catch { Current = new Receipt(); }
            settings = new SettingsPage(this);
            Message = Config.Configured ? "等待同步" : "尚未连接工房";
            timer = new Timer(_ => _ = SyncAsync(), null, Timeout.Infinite, Timeout.Infinite);
        }

        internal void Save(Options cfg)
        {
            bridge.Write(ConfigFile, cfg);
            if (cfg.Endpoint != Config.Endpoint || cfg.ProtectedToken != Config.ProtectedToken)
            {
                Current = new Receipt();
                bridge.Write(ReceiptFile, Current);
            }
            lock (schedule)
            {
                Interlocked.Increment(ref revision);
                timer.Change(Timeout.Infinite, Timeout.Infinite);
                transfer?.Cancel();
                queued = manual = false;
                Config = cfg;
            }
            retries = 0;
            Message = !Config.Configured ? "尚未连接工房" : Config.Automatic ? "设置已保存" : "自动同步已暂停";
            Changed?.Invoke();
            Enqueue(1);
        }

        public override ISettings GetSettings(bool firstRunSettings) => settings;
        public override UserControl GetSettingsView(bool firstRunSettings) => settings.Build();

        public override void OnApplicationStarted(OnApplicationStartedEventArgs args)
        {
            api.Database.Games.ItemUpdated += Updated;
            api.Database.Games.ItemCollectionChanged += LibraryChanged;
            started = true;
            log.Info("Gal 工房 · Playnite 扩展已就绪");
            if (Config.Configured && Config.Automatic) Enqueue(6);
            else _ = PreviewLocal();
        }

        void Updated(object sender, ItemUpdatedEventArgs<Game> args) => Enqueue(8);
        void LibraryChanged(object sender, ItemCollectionChangedEventArgs<Game> args) => Enqueue(8);
        public override void OnLibraryUpdated(OnLibraryUpdatedEventArgs args) => Enqueue(7);
        public override void OnGameStopped(OnGameStoppedEventArgs args) => Enqueue(3);

        public override void OnApplicationStopped(OnApplicationStoppedEventArgs args)
        {
            api.Database.Games.ItemUpdated -= Updated;
            api.Database.Games.ItemCollectionChanged -= LibraryChanged;
            lock (schedule)
            {
                started = false;
                stop.Cancel();
                timer.Dispose();
            }
        }

        void Enqueue(int seconds, bool force = false)
        {
            lock (schedule)
            {
                if (!started || !Config.Configured || (!Config.Automatic && !force)) return;
                manual |= force;
                if (running != 0) queued = true;
                else timer.Change(manual ? 0 : seconds * 1000, Timeout.Infinite);
            }
        }

        async Task PreviewLocal()
        {
            try
            {
                var cfg = Config;
                var games = await Preview(cfg);
                if (cfg != Config || stop.IsCancellationRequested) return;
                Local = games;
                log.Info($"Gal 工房 · 本机范围 {games.Count} 部，已关联 {games.Count(g => g.vndb != "" || g.bgm != "")} 部");
                Changed?.Invoke();
            }
            catch (OperationCanceledException) { }
            catch (Exception error) { log.Warn("Gal 工房 · 预览未完成 (" + error.GetType().Name + ")"); }
        }

        internal async Task<List<Work>> Preview(Options cfg)
        {
            // Playnite model properties are materialized on the UI dispatcher in short slices.
            Game[] games = await dispatcher.InvokeAsync(() => api.Database.Games.ToArray(), DispatcherPriority.Background, stop.Token);
            var result = new List<Work>();
            for (int i = 0; i < games.Length; i += 64)
            {
                int start = i;
                await dispatcher.InvokeAsync(() =>
                {
                    for (int j = start; j < Math.Min(games.Length, start + 64); ++j)
                    {
                        var data = Work.Export(games[j], cfg);
                        if (data != null) result.Add(data);
                    }
                }, DispatcherPriority.Background, stop.Token);
            }
            return result.OrderByDescending(item => item.last).ThenBy(item => item.title).ToList();
        }

        async Task SyncAsync()
        {
            Options cfg;
            int stamp;
            CancellationToken cancel;
            lock (schedule)
            {
                if (!started || !Config.Configured || (!Config.Automatic && !manual)) return;
                if (running != 0) { queued = true; return; }
                running = 1;
                manual = false;
                transfer = CancellationTokenSource.CreateLinkedTokenSource(stop.Token);
                cancel = transfer.Token;
                stamp = revision;
                cfg = Config;
            }
            int next = 1800;
            try
            {
                await Notify("正在读取 Playnite …");
                var games = await Preview(cfg);
                if (revision != stamp || stop.IsCancellationRequested) return;
                await Notify("正在同步 " + games.Count + " 部作品 …");
                var receipt = await bridge.Send(cfg, games, cancel).ConfigureAwait(false);
                if (revision != stamp || stop.IsCancellationRequested) return;
                await dispatcher.InvokeAsync(() =>
                {
                    if (revision != stamp) return;
                    bridge.Write(ReceiptFile, receipt);
                    Current = receipt;
                    Local = games;
                    Message = "同步完成  ·  " + receipt.When;
                    retries = 0;
                    Changed?.Invoke();
                    log.Info("Gal 工房 · 同步成功，已确认 " + games.Count + " 部作品");
                }, DispatcherPriority.Background, stop.Token);
            }
            catch (OperationCanceledException) when (cancel.IsCancellationRequested) { }
            catch (Exception error)
            {
                if (stamp != revision || stop.IsCancellationRequested) return;
                string hint;
                if (error is UnauthorizedAccessException || error is CryptographicException)
                {
                    hint = "设备凭据失效，请重新配对";
                    next = 0;
                }
                else if (error is InvalidOperationException && error.Message == "clock")
                    hint = "快照已过期，请检查电脑时钟";
                else if (error is InvalidDataException)
                    hint = "服务响应或快照异常，请检查同步地址与库大小";
                else
                {
                    next = retries >= 3 ? 1800 : new[] { 30, 120, 600 }[retries++];
                    hint = "暂未同步 · 已保留上次记录";
                }
                log.Warn("Gal 工房 · " + hint + " (" + error.GetType().Name + ")");
                await Notify(hint);
            }
            finally
            {
                lock (schedule)
                {
                    transfer.Dispose();
                    transfer = null;
                    running = 0;
                    if (queued) { queued = false; Enqueue(3, manual); }
                    else if (next > 0 && stamp == revision) Enqueue(next);
                }
            }
        }

        async Task Notify(string value)
        {
            if (!stop.IsCancellationRequested && !dispatcher.HasShutdownStarted)
                await dispatcher.InvokeAsync(() => { Message = value; Changed?.Invoke(); });
        }

        internal void SyncNow()
        {
            if (Config.Configured) Enqueue(0, true);
            else OpenSettingsView();
        }
        internal void Locate(string local)
        {
            if (string.IsNullOrEmpty(local) || local.Length != 33 || local[0] != 'l' ||
                !Guid.TryParseExact(local.Substring(1), "N", out Guid id)) return;
            if (api.Database.Games.Get(id) == null)
            {
                api.Dialogs.ShowMessage("这部作品已移出 Playnite。", Name);
                return;
            }
            api.MainView.SwitchToLibraryView();
            api.MainView.SelectGame(id);
        }

        internal void ShowShelf()
        {
            var window = api.Dialogs.CreateWindow(new WindowCreationOptions());
            PanelView.Show(this, window);
        }
        public override IEnumerable<MainMenuItem> GetMainMenuItems(GetMainMenuItemsArgs args)
        {
            yield return new MainMenuItem { MenuSection = "@" + Name, Description = "个人游戏库与想玩清单", Action = _ => ShowShelf() };
            yield return new MainMenuItem { MenuSection = "@" + Name, Description = "立即同步", Action = _ => SyncNow() };
            yield return new MainMenuItem { MenuSection = "@" + Name, Description = "连接与同步设置", Action = _ => OpenSettingsView() };
        }
        internal void Select(IEnumerable<string> ids, int mode)
        {
            var copy = Bridge.Json().Deserialize<Options>(Bridge.Json().Serialize(Config));
            foreach (var id in ids) copy.Choose(id, mode);
            Save(copy);
        }
        void Match(Game game)
        {
            var id = Work.Local(game);
            Config.Matches.TryGetValue(id, out string old);
            var input = api.Dialogs.SelectString("填写 v4 或 b13 格式的作品编号。留空恢复自动匹配。", Name, old ?? "");
            if (!input.Result) return;
            var key = (input.SelectedString ?? "").Trim().ToLowerInvariant();
            if (key != "" && !Regex.IsMatch(key, @"^[vb][1-9][0-9]{0,9}$"))
            {
                api.Dialogs.ShowErrorMessage("请输入有效作品编号。", Name);
                return;
            }
            var copy = Bridge.Json().Deserialize<Options>(Bridge.Json().Serialize(Config));
            if (key == "") copy.Matches.Remove(id);
            else { copy.Matches[id] = key; copy.Choose(id, 1); }
            Save(copy);
        }
        public override IEnumerable<GameMenuItem> GetGameMenuItems(GetGameMenuItemsArgs args)
        {
            if (args.Games == null || args.Games.Count == 0) yield break;
            var ids = args.Games.Select(Work.Local).ToList();
            yield return new GameMenuItem { MenuSection = Name, Description = "加入同步范围", Action = _ => Select(ids, 1) };
            yield return new GameMenuItem { MenuSection = Name, Description = "排除同步", Action = _ => Select(ids, -1) };
            yield return new GameMenuItem { MenuSection = Name, Description = "恢复自动识别", Action = _ => Select(ids, 0) };
            if (ids.Count == 1)
                yield return new GameMenuItem { MenuSection = Name, Description = "关联作品编号…", Action = _ => Match(args.Games[0]) };
        }
    }
}
