// SPDX-License-Identifier: AGPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Playnite.SDK.Models;

namespace GalAtelier
{
    internal sealed class Options
    {
        public string Endpoint { get; set; } = "";
        public string ProtectedToken { get; set; } = "";
        public bool Automatic { get; set; } = true;
        public bool Detect { get; set; } = true;
        public bool AllowHidden { get; set; }
        public bool IncludeBangumi { get; set; }
        public List<string> Include { get; set; } = new List<string>();
        public List<string> Exclude { get; set; } = new List<string>();
        public Dictionary<string, string> Matches { get; set; } = new Dictionary<string, string>();
        public bool Configured => ValidUrl(Endpoint) && !string.IsNullOrWhiteSpace(ProtectedToken);

        public static bool ValidUrl(string url) =>
            Uri.TryCreate(url, UriKind.Absolute, out var uri) &&
            uri.Scheme == Uri.UriSchemeHttps && uri.UserInfo == "" &&
            uri.Fragment == "" && uri.Query == "" && uri.AbsolutePath.Length > 1;
        public static string Protect(string token) => Convert.ToBase64String(ProtectedData.Protect(
            Encoding.UTF8.GetBytes(token), null, DataProtectionScope.CurrentUser));
        public string Token() => Encoding.UTF8.GetString(ProtectedData.Unprotect(
            Convert.FromBase64String(ProtectedToken), null, DataProtectionScope.CurrentUser));

        public void Choose(string local, int choice)
        {
            Include.Remove(local);
            Exclude.Remove(local);
            if (choice > 0) Include.Add(local);
            if (choice < 0) Exclude.Add(local);
        }
    }

    // This allow-list is also the complete wire format. No Game object is serialized.
    internal sealed class Work
    {
        public string id, title, vndb, bgm, completion;
        public long last;
        public ulong seconds, plays;

        public static string Local(Game g) => "l" + g.Id.ToString("N");
        static readonly Regex Gal = new Regex(
            @"(?:^|[^a-z])(?:gal(?:\s*game|ゲー|游)?|visual[ \-]?novel|eroge|美少女游戏|视觉小说|視覺小說|ビジュアルノベル|ギャルゲー|ノベルゲーム|文字冒险)(?:[^a-z]|$)",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        static bool Detects<T>(IEnumerable<T> items) where T : DatabaseObject =>
            items != null && items.Any(v => v != null && Gal.IsMatch(v.Name ?? ""));

        static string Status(string name)
        {
            switch ((name ?? "").Trim().ToLowerInvariant())
            {
                case "completed": case "beaten": case "finished": case "通关": case "已通关":
                case "完美通关": case "已完成": case "玩过": case "全成就": return "done";
                case "playing": case "started": case "在玩": case "正在玩":
                case "游玩中": case "进行中": return "playing";
                case "on hold": case "搁置": case "暂停": case "已搁置": return "paused";
                case "abandoned": case "dropped": case "弃坑": case "已放弃": return "dropped";
                case "plan to play": case "想玩": case "计划玩": return "wish";
                default: return "";
            }
        }

        public static Work Export(Game g, Options cfg)
        {
            var local = Local(g);
            if (cfg.Exclude.Contains(local) || string.IsNullOrWhiteSpace(g.Name)) return null;
            bool forced = cfg.Include.Contains(local);
            if (!forced && (!cfg.Detect || (g.Hidden && !cfg.AllowHidden))) return null;

            var vids = new HashSet<string>();
            var bids = new HashSet<string>();
            if (g.Links != null)
            foreach (var link in g.Links)
            {
                if (link == null || !Uri.TryCreate(link.Url, UriKind.Absolute, out var url)) continue;
                var host = url.DnsSafeHost.ToLowerInvariant();
                if (host.StartsWith("www.")) host = host.Substring(4);
                if (host == "vndb.org")
                {
                    var m = Regex.Match(url.AbsolutePath, @"^/(v[1-9][0-9]{0,9})/?$");
                    if (m.Success) vids.Add(m.Groups[1].Value);
                }
                if (host == "bgm.tv" || host == "bangumi.tv" || host == "chii.in")
                {
                    var m = Regex.Match(url.AbsolutePath, @"^/subject/([1-9][0-9]{0,9})/?$");
                    if (m.Success) bids.Add("b" + m.Groups[1].Value);
                }
            }
            if (!forced && vids.Count == 0 && !(cfg.IncludeBangumi && bids.Count > 0) &&
                !Detects(g.Categories) && !Detects(g.Genres) && !Detects(g.Tags) && !Detects(g.Features)) return null;
            var v = vids.Count == 1 ? vids.First() : "";
            var b = bids.Count == 1 ? bids.First() : "";
            if (cfg.Matches.TryGetValue(local, out var match))
            {
                v = match.StartsWith("v") ? match : "";
                b = match.StartsWith("b") ? match : "";
            }
            string title = Regex.Replace(g.Name, @"[\p{Cc}\s]+", " ").Trim();
            if (title.Length > 220) title = title.Substring(0, Char.IsHighSurrogate(title[219]) ? 219 : 220);
            if (title.Length == 0) return null;
            var last = g.LastActivity.HasValue && g.LastActivity.Value.Year >= 1970 ?
                new DateTimeOffset(g.LastActivity.Value).ToUnixTimeSeconds() : 0;
            return new Work
            {
                id = local, title = title, vndb = v, bgm = b, last = Math.Max(0, Math.Min(last, DateTimeOffset.UtcNow.ToUnixTimeSeconds())),
                completion = Status(g.CompletionStatus?.Name), seconds = Math.Min(g.Playtime, 10000000000UL),
                plays = Math.Min(g.PlayCount, 100000000UL)
            };
        }
    }

    internal sealed class Item
    {
        public string @ref { get; set; }
        public string title { get; set; }
        public string status { get; set; }
        public List<string> local { get; set; }
    }

    internal sealed class Receipt
    {
        public int protocol { get; set; }
        public int count { get; set; }
        public long seconds { get; set; }
        public long week { get; set; }
        public List<Item> shelf { get; set; } = new List<Item>();
        public Dictionary<string, string> links { get; set; } = new Dictionary<string, string>();
        public string When { get; set; } = "";
    }

    internal sealed class Bridge
    {
        readonly string folder;
        static readonly HttpClient Http = new HttpClient(new HttpClientHandler {
            AllowAutoRedirect = false, UseCookies = false
        }) { Timeout = TimeSpan.FromSeconds(28), MaxResponseContentBufferSize = 8 * 1024 * 1024 };
        public Bridge(string folder)
        {
            this.folder = folder;
            Directory.CreateDirectory(folder);
        }
        public static JavaScriptSerializer Json() => new JavaScriptSerializer { MaxJsonLength = 8388608 };
        public T Read<T>(string name) where T : new()
        {
            string file = Path.Combine(folder, name);
            return File.Exists(file) ? (Json().Deserialize<T>(File.ReadAllText(file)) ?? new T()) : new T();
        }
        public void Write(string name, object data)
        {
            string file = Path.Combine(folder, name);
            var tmp = file + ".new";
            File.WriteAllText(tmp, Json().Serialize(data), new UTF8Encoding(false));
            if (File.Exists(file)) File.Replace(tmp, file, null);
            else File.Move(tmp, file);
        }
        public async Task<Receipt> Send(Options cfg, List<Work> games, CancellationToken cancel)
        {
            if (!cfg.Configured || games.Count > 10000) throw new InvalidDataException();
            var json = Json().Serialize(new { protocol = 1, seq = DateTime.UtcNow.Ticks, games });
            using (var request = new HttpRequestMessage(HttpMethod.Post, cfg.Endpoint))
            {
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", cfg.Token());
                request.Content = new StringContent(json, Encoding.UTF8, "application/json");
                using (var resp = await Http.SendAsync(request, cancel).ConfigureAwait(false))
                {
                    if (resp.StatusCode == HttpStatusCode.Unauthorized) throw new UnauthorizedAccessException();
                    if (resp.StatusCode == HttpStatusCode.Conflict) throw new InvalidOperationException("clock");
                    resp.EnsureSuccessStatusCode();
                    var result = Json().Deserialize<Receipt>(await resp.Content.ReadAsStringAsync().ConfigureAwait(false));
                    if (result == null || result.protocol != 1 || result.count != games.Count || result.shelf == null ||
                        result.links == null || result.shelf.Any(item => item == null || item.@ref == null || item.status == null))
                        throw new InvalidDataException();
                    result.When = DateTime.Now.ToString("MM-dd HH:mm");
                    return result;
                }
            }
        }
    }
}
