// SPDX-License-Identifier: AGPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Playnite.SDK;

namespace GalAtelier
{
    internal class SettingsPage : ISettings
    {
        readonly GalAtelierPlugin app;
        TextBox url;
        PasswordBox key;
        CheckBox automatic, detect, hidden, bangumi, forget;
        public SettingsPage(GalAtelierPlugin plugin) { app = plugin; }
        public UserControl Build()
        {
            var cfg = app.Config;
            var body = new StackPanel { Margin = new Thickness(12) };
            void Label(string label, int size = 14) => body.Children.Add(new TextBlock {
                Text = label, FontSize = size, Margin = new Thickness(0, 12, 0, 5), TextWrapping = TextWrapping.Wrap });
            Label("Gal 工房   /   个人游戏库", 22);
            Label("同步地址 · HTTPS");
            body.Children.Add(url = new TextBox { Text = cfg.Endpoint, Padding = new Thickness(8) });
            Label(cfg.Configured ? "设备密钥已保存 · 留空沿用，换地址时请重新填写" : "设备密钥 · 从工房管理页创建");
            body.Children.Add(key = new PasswordBox { Padding = new Thickness(8) });
            CheckBox Option(string label, bool yes)
            {
                var check = new CheckBox { Content = label, IsChecked = yes, Margin = new Thickness(0,9,0,0) };
                body.Children.Add(check);
                return check;
            }
            automatic = Option("启动、库更新及游戏结束后自动同步", cfg.Automatic);
            detect = Option("自动识别 VNDB 链接、视觉小说类型和 Gal 分类", cfg.Detect);
            bangumi = Option("同时纳入仅有 Bangumi 链接的游戏", cfg.IncludeBangumi);
            hidden = Option("自动识别隐藏游戏", cfg.AllowHidden);
            forget = Option("断开连接并清除本机凭据和云端清单缓存", false);
            Label("游戏右键菜单可以单独选择同步范围和关联作品。手动纳入优先于自动规则，排除后云端保留历史。");
            Label("只传标题、作品与本地编号、时长、最近游玩、完成状态和启动次数。不会更改 Playnite 数据。");
            return new UserControl { Content = new ScrollViewer { Content = body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto } };
        }
        public void BeginEdit() { }
        public void CancelEdit() { if (key != null) key.Clear(); }
        public bool VerifySettings(out List<string> errors)
        {
            errors = new List<string>();
            if (url == null || forget.IsChecked == true) return true;
            if (!app.Config.Configured && url.Text.Trim() == "" && key.Password.Length == 0) return true;
            if (!Options.ValidUrl(url.Text.Trim())) errors.Add("请填写完整的 HTTPS 同步地址，不能带查询参数。");
            if (key.Password.Length > 0 && !Regex.IsMatch(key.Password.Trim(), @"^gpa_[A-Za-z0-9_-]{43}$"))
                errors.Add("请检查设备密钥是否完整。");
            if (key.Password.Length == 0 && (!app.Config.Configured || url.Text.Trim() != app.Config.Endpoint))
                errors.Add("首次连接或更换地址时必须填写新设备密钥。");
            return errors.Count == 0;
        }
        public void EndEdit()
        {
            if (url == null) return;
            var cfg = Bridge.Json().Deserialize<Options>(Bridge.Json().Serialize(app.Config));
            cfg.Endpoint = forget.IsChecked == true ? "" : url.Text.Trim();
            if (forget.IsChecked == true) cfg.ProtectedToken = "";
            else if (key.Password.Length > 0) cfg.ProtectedToken = Options.Protect(key.Password.Trim());
            cfg.Automatic = automatic.IsChecked == true;
            cfg.Detect = detect.IsChecked == true;
            cfg.IncludeBangumi = bangumi.IsChecked == true;
            cfg.AllowHidden = hidden.IsChecked == true;
            key.Clear();
            app.Save(cfg);
        }
    }

    internal static class PanelView
    {
        static SolidColorBrush Ink(string hex) => new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        static TextBlock Text(string s, int size = 14, string color = "#ebeaf6") => new TextBlock {
            Text = s, FontSize = size, Foreground = Ink(color), VerticalAlignment = VerticalAlignment.Center,
            TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(2,3,2,3)
        };
        static Button Button(string s, Action call)
        {
            var button = new Button { Content = s, Margin = new Thickness(5,2,0,2), Padding = new Thickness(14,7,14,7) };
            button.Click += (_, __) => call();
            return button;
        }
        static string Hours(long seconds) => (seconds/3600.0).ToString("0.0") + " h";
        static readonly Dictionary<string,string> Labels = new Dictionary<string,string> {
            { "wish","想玩" },{ "done","玩过" },{ "paused","搁置" },{ "owned","已入库" },
            { "playing","在玩" },{ "dropped","弃坑" },{ "recorded","有记录" },{ "saved","收藏" },{ "","本地" }
        };
        static Brush BackgroundArt()
        {
            using (var stream = typeof(PanelView).Assembly.GetManifestResourceStream("GalAtelier.Platform.jpg"))
            {
                if (stream == null) return Ink("#302c4e");
                var art = new BitmapImage();
                art.BeginInit();
                art.CacheOption = BitmapCacheOption.OnLoad;
                art.StreamSource = stream;
                art.EndInit();
                art.Freeze();
                return new ImageBrush(art) { Stretch = Stretch.UniformToFill, AlignmentY = AlignmentY.Center };
            }
        }
        public static void Show(GalAtelierPlugin app, Window window)
        {
            window.Title = "Gal 工房  ·  个人游戏库";
            window.Width = 842;
            window.Height = 645;
            window.MinHeight = 450;
            window.MinWidth = 650;
            window.WindowStartupLocation = WindowStartupLocation.CenterOwner;
            var root = new DockPanel { Background = Ink("#171c31") };
            var header = new StackPanel { Margin = new Thickness(30,22,30,22) };
            header.Children.Add(Text("✦    G A L     A T E L I E R       /       P L A Y N I T E", 11, "#f4cda7"));
            var top = new DockPanel();
            var actions = new StackPanel { Orientation = Orientation.Horizontal };
            actions.Children.Add(Button("立即同步", app.SyncNow));
            actions.Children.Add(Button("设置", () => { window.Close(); app.OpenSettingsView(); }));
            DockPanel.SetDock(actions,Dock.Right);
            top.Children.Add(actions);
            top.Children.Add(Text("我的游戏库",28));
            header.Children.Add(top);
            var summary = Text("",14,"#fbd8c7");
            header.Children.Add(summary);
            var shade = new LinearGradientBrush(Ink("#ea191633").Color, Ink("#40242640").Color, 0);
            shade.GradientStops.Insert(1, new GradientStop(Ink("#ac25213e").Color, .47));
            var sky = new Border { Background = BackgroundArt(), Child = new Border { Child = header, Background = shade } };
            DockPanel.SetDock(sky,Dock.Top);
            root.Children.Add(sky);
            var tools = new DockPanel { Margin = new Thickness(24,14,24,14) };
            var query = new TextBox { MinWidth = 150, Padding = new Thickness(8), ToolTip = "输入标题或编号进行筛选" };
            var tabs = new ComboBox { Width = 165, ItemsSource = new[] { "本机同步范围","工房清单","想玩","待关联编号" }, SelectedIndex = 0 };
            DockPanel.SetDock(tabs,Dock.Left);
            tools.Children.Add(tabs);
            var hint = Text("    搜索   ",13,"#aaaac7");
            DockPanel.SetDock(hint,Dock.Left);
            tools.Children.Add(hint);
            tools.Children.Add(query);
            DockPanel.SetDock(tools,Dock.Top);
            root.Children.Add(tools);
            var footer = Text("",13,"#b9bdd9");
            footer.Margin = new Thickness(26,12,26,16);
            DockPanel.SetDock(footer,Dock.Bottom);
            root.Children.Add(footer);
            var list = new StackPanel { Margin = new Thickness(22,0,22,0) };
            var scroll = new ScrollViewer { Content = list, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
            root.Children.Add(scroll);
            window.Content = root;
            var local = app.Local;
            int take = 60;
            void Paint()
            {
                var cloud = app.Current;
                summary.Text = cloud.When == "" ?
                    $"本机待同步 {local.Count} 部    ·    其中 {local.Count(g => g.bgm != "" || g.vndb != "")} 部已关联目录" :
                    $"{cloud.count} 部同步    ·    累计 {Hours(cloud.seconds)}    ·    本周 {Hours(cloud.week)}    ·    {cloud.When}";
                list.Children.Clear();
                int total = 0;
                void Row(string title, string sub, string status, string id)
                {
                    if ((title + " " + sub).IndexOf(query.Text.Trim(),StringComparison.OrdinalIgnoreCase) < 0) return;
                    if (++total > take) return;
                    var line = new DockPanel { Margin = new Thickness(14,8,14,8) };
                    if (id != null)
                    {
                        var locate = Button("在库中定位", () => { window.Close(); app.Locate(id); });
                        DockPanel.SetDock(locate,Dock.Right);
                        line.Children.Add(locate);
                    }
                    var tag = Text(Labels.TryGetValue(status, out var value) ? value : "收藏",13,"#eec1a5");
                    tag.Width = 70;
                    DockPanel.SetDock(tag,Dock.Left);
                    line.Children.Add(tag);
                    var names = new StackPanel();
                    names.Children.Add(Text(title,16));
                    names.Children.Add(Text(sub,12,"#a0b2d2"));
                    line.Children.Add(names);
                    list.Children.Add(new Border { Child = line, Background = Ink("#232b43"), CornerRadius = new CornerRadius(6),
                        Margin = new Thickness(0,0,0,5) });
                }
                if (tabs.SelectedIndex == 0 || tabs.SelectedIndex == 3)
                {
                    var marks = new Dictionary<string, string>();
                    foreach (var row in cloud.shelf)
                    {
                        if (row.local == null || row.status == "saved") continue;
                        foreach (var id in row.local) marks[id] = row.status;
                    }
                    foreach (var work in local)
                    {
                        var key = cloud.links.TryGetValue(work.id, out string serverId) ?
                            serverId : (work.vndb + " " + work.bgm).Trim();
                        if (tabs.SelectedIndex == 3 && key != "") continue;
                        Row(work.title, (key == "" ? "未关联" : key) + "   ·   " + Hours((long)work.seconds) + "   ·   " + work.plays + " 次" +
                            (work.last <= 0 ? "" : "   ·   最近 " + DateTimeOffset.FromUnixTimeSeconds(work.last).LocalDateTime.ToString("MM-dd HH:mm")),
                            marks.TryGetValue(work.id, out string status) ? status :
                            work.completion != "" ? work.completion : (work.seconds > 0 || work.plays > 0) ? "recorded" : "owned", work.id);
                    }
                }
                else
                {
                    var ids = new HashSet<string>(local.Select(g => g.id));
                    foreach (var row in cloud.shelf)
                    {
                        if (tabs.SelectedIndex == 2 && row.status != "wish") continue;
                        Row(row.title, row.@ref.StartsWith("l") ? "手动标记" : row.@ref,row.status,row.local?.FirstOrDefault(ids.Contains));
                    }
                }
                if (total > take) list.Children.Add(Button("继续显示", () => { take += 60; Paint(); }));
                if (total == 0)
                {
                    string empty = query.Text.Trim().Length > 0 ? "没有匹配项，请调整搜索内容。" :
                        tabs.SelectedIndex == 3 ? "同步范围内没有待关联的作品。" :
                        tabs.SelectedIndex == 0 ? "可在游戏右键菜单选择「Gal 工房 → 加入同步范围」。" :
                        "在工房里标记作品为「想玩」，同步后就能在此处查看。";
                    list.Children.Add(Text("   " + empty,14,"#abbbd5"));
                }
                footer.Text = $"{app.Message}     /     当前 {total} 部     ·     只读同步，定位不会启动游戏";
            }
            void Refresh() { if (app.Local.Count > 0 || app.Current.count == 0) local = app.Local; Paint(); }
            void Filter() { take = 60; scroll.ScrollToTop(); Paint(); }
            tabs.SelectionChanged += (_, __) => Filter();
            query.TextChanged += (_, __) => Filter();
            app.Changed += Refresh;
            window.Closed += (_, __) => app.Changed -= Refresh;
            window.Loaded += async (_, __) =>
            {
                try { local = await app.Preview(app.Config); Paint(); }
                catch (Exception) { footer.Text = "暂时无法读取游戏库。请等待 Playnite 完成加载后重试。"; }
            };
            Paint();
            window.ShowDialog();
        }
    }
}
