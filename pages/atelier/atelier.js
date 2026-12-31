"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => Array.from(document.querySelectorAll(s));
const paths = {
  home: "M3 10.5 12 3l9 7.5V20H3ZM9 20v-7h6v7",
  library: "M4 4h4v16H4ZM11 4v16M14 5l4-1 3 15-4 1Z",
  heart:
    "M20.5 6.5c-2.4-4.1-7.1-3.1-8.5.2C9.8 3 5 3 3.3 6.5c-2.5 4.7 2.1 9 8.7 13.8 6.7-5.1 11-9.3 8.5-13.8Z",
  bell: "M5 10a7 7 0 0 1 14 0v5l2 2H3l2-2ZM10 20q2 2 4 0M12 2v1",
  pc: "M3 4h18v13H3zM8 21h8m-4-4v4M6 8h4",
  mail: "M3 5h18v14H3zM3 6l9 7 9-7M3 18l6-6m6 0 6 6",
  art: "M6 3H3v18h15v-3M7 7l3-4h10v14H7ZM10 14l3-3 2 2 2-2 3 3M16 7h.1",
  lang: "M2 5h12M8 2v3m3 0Q10 13 3 17M5 8q1 5 6 7M12 21l5-13 5 13m-8-4h6",
  help: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM9.5 9a2.5 2.5 0 1 1 4 2c-1 .8-1.5 1-1.5 2.4M12 16.5h.03",
  search: "M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM16 16l5 5",
  menu: "M3 6h18M3 12h18M3 18h18",
  refresh: "M20 10a8 8 0 1 0-1 6M20 4v6h-6",
  next: "m9 6 6 6-6 6",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  close: "M6 6l12 12M6 18 18 6",
  plus: "M12 4v16M4 12h16",
  spark: "M11 3q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9ZM19 2v5m-2.5-2.5h5",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 6v6l4 2",
  start: "M7 4l13 8-13 8Z",
  play: "M4 4h16v16H4ZM10 9l5 3-5 3Z",
  down: "M12 3v17l-6-6m6 6 6-6",
  up: "M12 21V4l-6 6m6-6 6 6",
  check: "M4 12l5 5L20 6",
  copy: "M8 8h12v13H8zM4 16V3h12",
  link: "M9 9l4-4a4 4 0 0 1 6 6l-3 3M15 15l-4 4a4 4 0 0 1-6-6l3-3M8 16l8-8",
};
function icon(k) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7" aria-hidden="true"><path d="${paths[k] || paths.spark}"/></svg>`;
}
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (x) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[x],
  );
const api = window.AstrBotPluginView || window.AstrBotPluginPage;
const surface = $("#surface"),
  sheet = $("#sheet"),
  body = $("#dialogBody");
let d,
  page = "home",
  selection = "",
  query = "",
  sort = "latest",
  bound = 24,
  order = [],
  editing = "",
  msgTimer;
const art = new Map(),
  pending = new Set();
const pages = {
  home: ["工房首页", "OVERVIEW"],
  library: ["游戏库", "LIBRARY"],
  heart: ["想玩清单", "WISHLIST"],
  bell: ["版本关注", "RELEASES"],
  pc: ["Playnite", "DEVICES"],
  mail: ["每日推送", "DIGEST"],
  art: ["卡片主题", "DESIGN"],
  lang: ["翻译设置", "TRANSLATION"],
};
const button = (a, title, i = "", style = "btn", props = "") =>
  `<button type="button" class="${style}" data-action="${a}" ${props}>${i ? icon(i) : ""}${esc(title)}</button>`;
const bare = (a, i, title, props) =>
  `<button class="bare" aria-label="${esc(title)}" title="${esc(title)}" data-action="${a}" ${props || ""}>${icon(i)}</button>`;
const more = (p, label = "查看全部") =>
  `<button class="sectionMore" data-page="${p}">${label}${icon("next")}</button>`;
const heading = (name, other = "") => `<div class="heading"><h2>${esc(name)}</h2>${other}</div>`;
const facts = (rows) =>
  `<div class="facts">${rows.map(([k, v]) => `<div class="split"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join("")}</div>`;
const tabs = (values, selected, attr) =>
  `<div class="tabs">${Object.entries(values)
    .map(
      ([v, l]) =>
        `<button class="tab ${selected === v ? "on" : ""}" ${attr}="${esc(v)}">${esc(l)}</button>`,
    )
    .join("")}</div>`;
const options = (values, selected) =>
  Object.entries(values)
    .map(([v, l]) => `<option value="${esc(v)}" ${v === selected ? "selected" : ""}>${esc(l)}</option>`)
    .join("");
const blank = (i, title, tip, next = "") =>
  `<div class="blank"><span class="seal">${icon(i)}</span><h3>${esc(title)}</h3><p>${esc(tip)}</p>${next}</div>`;
const pill = (value, style = "") => `<span class="pill ${style}">${esc(value)}</span>`;
const intro = (title, desc, r = "") =>
  `<div class="split intro"><div><h1>${esc(title)}</h1><p>${esc(desc)}</p></div>${r}</div>`;
const hours = (s) => (Number(s || 0) / 3600).toLocaleString("zh-CN", { maximumFractionDigits: 1 });
const time = (s) =>
  s
    ? new Date(s * 1000).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "暂无记录";
const label = (r) => (r.ref[0] === "l" ? "本地作品" : r.ref);
const records = () => d.library.entries;
const find = (ref) => records().find((x) => x.ref === ref);
const unlinked = () => records().filter((r) => r.present && !r.vndb && !r.bgm);
const deviceName = () => d.device.device?.label || "Playnite";
const devState = () =>
  !d.device.configured
    ? "未绑定个人库"
    : !d.device.listening
      ? "同步端口未开启"
      : !d.device.device
        ? "等待配对"
        : !d.device.device.synced
          ? "正在等待首次同步"
          : "已同步";
const deviceUp = () => d.device.listening && d.device.device?.synced;
const statusDot = () => `<span class="dot ${deviceUp() ? "up" : ""}"></span>`;
function notify(s) {
  if (sheet.open) {
    const n = document.createElement("div");
    n.className = "inlineError";
    n.textContent = s;
    body.querySelector(".inlineError")?.remove();
    body.prepend(n);
    n.scrollIntoView({ block: "nearest" });
    return;
  }
  $("#toast").textContent = s;
  $("#toast").hidden = false;
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => ($("#toast").hidden = true), 3600);
}
function modal(title, html) {
  $("#dialogHead").innerHTML = `<h2 id="sheetTitle">${esc(title)}</h2>${bare("close", "close", "关闭")}`;
  body.innerHTML = html;
  body.scrollTop = 0;
  if (!sheet.open) sheet.showModal();
  loadCovers();
}
function confirmAction(title, desc, action, style = "btn") {
  modal(
    title,
    `<p>${esc(desc)}</p><div class="rule"></div><div class="actions">${button("close", "取消", "", "outline")}${button("confirm", "确认", "", style)}</div>`,
  );
  $("#dialogBody [data-action=confirm]").onclick = async (e) => {
    e.stopPropagation();
    e.currentTarget.disabled = true;
    try {
      await action();
    } catch (err) {
      notify(err.message);
      const btn = $("#dialogBody [data-action=confirm]");
      if (btn) btn.disabled = false;
    }
  };
}
function unwrap(res) {
  if (res?.status === "error") throw new Error(res.message || "工房暂时没有回应。");
  return res?.status === "ok" && "data" in res ? res.data : res;
}
async function post(op, values = {}) {
  return unwrap(await api.apiPost("action", { op, ...values }));
}
async function update(op, values, message) {
  await post(op, values);
  sheet.close();
  await refresh();
  if (message) notify(message);
}
function navigate(key) {
  if (!(key in pages)) return;
  toggleMenu(false);
  if (sheet.open) sheet.close();
  page = key;
  selection = "";
  query = "";
  sort = "latest";
  bound = 24;
  render();
  window.scrollTo(0, 0);
}
async function refresh() {
  $("#refresh").setAttribute("aria-busy", "true");
  try {
    if (!api) throw new Error("请从 AstrBot 管理面板的插件页面打开 Gal 工房。");
    await api.ready();
    const next = unwrap(await api.apiGet("overview", {}));
    if (!next?.library) throw new Error("没有收到可用的工房数据。请检查插件是否已加载。");
    d = next;
    render();
  } catch (e) {
    if (!d)
      surface.innerHTML = blank("spark", "工房还没连接", e.message, button("refresh", "重试", "refresh"));
    else notify(e.message);
  } finally {
    $("#refresh").removeAttribute("aria-busy");
  }
}
function render() {
  if (!d) return;
  $("#where").textContent = pages[page][0];
  $("#whereEN").textContent = pages[page][1];
  $("#nav").innerHTML = Object.entries(pages)
    .map(
      ([k, [title]], i) =>
        (i === 0
          ? '<div class="navCap">我的书架</div>'
          : i === 4
            ? '<div class="navCap">工房管理</div>'
            : "") +
        `<button class="navbtn" data-page="${k}" ${page === k ? 'aria-current="page"' : ""}>${icon(k)}${title}</button>`,
    )
    .join("");
  $("#footnote").innerHTML =
    `<button class="railnote" data-page="pc"><span class="inline"><b>Playnite</b>${statusDot()}</span><small>${devState()}</small><small>${deviceUp() ? time(d.device.device.synced) : "管理本机连接"}</small></button>`;
  surface.innerHTML = {
    home,
    library,
    heart: library,
    bell: watchPage,
    pc: devices,
    mail: deliveryPage,
    art: themes,
    lang: translation,
  }[page]();
  if (page === "library" || page === "heart") drawList();
  if (page === "lang") drawProviders();
  clearTimeout(catalogTimer);
  if (page === "pc" && d.catalog?.running) catalogTimer = setTimeout(pollCatalog, 3000);
  loadCovers();
}
function poster(r, mini = false) {
  let hash = 0;
  for (const c of r.title) hash = (hash * 31 + c.charCodeAt(0)) % 11;
  const src = art.get(r.ref);
  return `<span class="${mini ? "miniArt" : "art"}" data-art="${esc(r.ref)}"><img alt="" src="${esc(src || "./assets/cover" + (hash % 6) + ".webp")}">${!src && !mini ? `<span class="bookname">${esc(r.title)}</span><span class="tagline">Gal Atelier</span>` : ""}${!mini ? `<span class="state ${esc(r.status)}">${esc(d.states[r.status])}</span>` : ""}</span>`;
}
let fetchingArt = false;
async function loadCovers() {
  if (fetchingArt) return;
  const refs = [
    ...new Set(
      $$("[data-art]")
        .map((e) => e.dataset.art)
        .filter((k) => /^[vb]\d+$/.test(k) && !pending.has(k) && !art.has(k)),
    ),
  ].slice(0, 8);
  if (!refs.length) return;
  fetchingArt = true;
  refs.forEach((k) => pending.add(k));
  try {
    const images = await post("art", { ids: refs });
    for (const k of refs) {
      let val = images?.[k] || "";
      if (!/^data:image\/(jpeg|jpg|png|webp);base64,/.test(val)) val = "";
      art.set(k, val);
      if (val)
        for (const el of $$(`[data-art="${k}"]`)) {
          el.querySelector("img").src = val;
          el.querySelectorAll(".bookname,.tagline").forEach((n) => n.remove());
        }
    }
    if (art.size > 96) {
      const shown = new Set($$("[data-art]").map((el) => el.dataset.art));
      for (const key of art.keys()) if (!shown.has(key) && art.size > 80) art.delete(key);
    }
  } catch {
    refs.forEach((k) => art.set(k, ""));
  } finally {
    refs.forEach((k) => pending.delete(k));
    fetchingArt = false;
    loadCovers();
  }
}
function item(r) {
  return `<button class="game" data-game="${esc(r.ref)}" title="${esc(r.title)}">${poster(r)}<strong>${esc(r.title)}</strong><small>${icon("clock")}${r.seconds ? hours(r.seconds) + " 小时" : "尚未游玩"}</small></button>`;
}
function row(r, extra) {
  return `<button class="gameRow" data-game="${esc(r.ref)}">${poster(r, true)}<span class="name"><strong class="ellip">${esc(r.title)}</strong><small>${esc(extra || label(r))}</small></span>${icon("next")}</button>`;
}
function stat(i, name, value, unit) {
  return `<div class="stat"><span class="seal">${icon(i)}</span><div><small>${name}</small><div class="big">${value}<small>${unit}</small></div></div></div>`;
}
function home() {
  let lib = d.library,
    all = records(),
    recent = all.filter((r) => r.last).sort((a, b) => b.last - a.last),
    head = recent[0];
  let wish = all.filter((r) => r.status === "wish"),
    week = lib.week,
    peak = Math.max(1, ...week),
    sum = week.reduce((a, b) => a + b, 0),
    today = new Date(d.now * 1000);
  const datestr = today.toLocaleDateString("zh-CN", {
    year: "numeric",
    month: "long",
    day: "numeric",
    weekday: "long",
  });
  return `<section class="hero"><div class="lead">
 <div class="eyebrow">${esc(datestr)}</div>
 <h1>今天，读哪一部？</h1>
 <p>${head ? `上次停在 <em>《${esc(head.title)}》</em> · <span class="duration">${hours(head.seconds)} 小时</span>` : "让喜欢的故事，在这里相遇。"}</p>
 <div class="actions">${head ? button("recent", "查看游玩记录", "library") : button("connect", "连接 Playnite", "pc")}${button("pick", "挑一部", "spark", "outline")}</div>
 </div><span class="heroindex">The last train</span></section>
 <section class="stats">${stat("library", "库中作品", all.length, "部")}${stat("clock", "累计游玩", hours(lib.seconds), "小时")}${stat("start", "正在游玩", all.filter((r) => r.status === "playing").length, "部")}${stat("heart", "想玩清单", wish.length, "部")}</section>
 <section class="twocol"><div class="stack">
  <div class="box">${heading("最近游玩", more("library", "查看游戏库"))}${recent.length ? `<div class="posters">${recent.slice(0, 4).map(item).join("")}</div>` : blank("pc", "等一部故事开场", "连接 Playnite，最近游玩的作品就会出现在这里。", more("pc", "查看同步状态"))}</div>
  <div class="box">${heading("想玩清单", more("heart"))}${
    wish
      .slice(0, 3)
      .map((r) => row(r, "想玩 · " + label(r)))
      .join("") ||
    blank(
      "heart",
      "留住下一次心动",
      "在群里引用工房卡片回复「想玩 1」，或者在这里搜索作品。",
      button("search", "添加作品", "plus", "outline"),
    )
  }</div>
 </div><div class="stack">
  <div class="box">${heading("本周游玩", pill("周一至周日"))}<div class="big">${hours(sum)}<small>小时</small></div>
   <div class="chart" aria-label="本周每日时长">${week.map((n, i) => `<div class="${i === (today.getDay() + 6) % 7 ? "today" : ""}" title="${Math.round(n / 60)} 分钟"><span class="chartLabel">${n ? hours(n) : ""}</span><div class="bar" style="--v:${Math.max(4, (n / peak) * 92)}px"></div>${"一二三四五六日"[i]}</div>`).join("")}</div>
   <div class="rule"></div><small>${sum ? `本周有 ${week.filter((v) => v).length} 天留下游玩记录` : "首次同步作基线，周报从下次游玩开始。"}</small>
  </div>
  <div class="box">${heading("发行追踪", more("bell", "管理"))}${
    d.watches.length
      ? d.watches
          .slice(0, 3)
          .map((w) => row(w, w.rule + " · " + (w.muted ? "已静默" : "追踪中")))
          .join("")
      : "<p>从作品详情关注中文发行、平台移植与汉化补丁。</p>"
  }
  <div class="rule"></div><div class="split"><small>待关联作品 ${unlinked().length} 部</small>${more("pc", "Playnite")}</div></div>
 </div></section>`;
}
function library() {
  const wish = page === "heart";
  return (
    intro(
      wish ? "想读的故事" : "我的游戏库",
      wish ? "从工房卡片或检索结果收藏下一部作品。" : "按作品、状态和游玩时间整理故事。",
      button("search", "添加作品", "plus"),
    ) +
    `<section class="box"><div class="toolbar"><div class="row grow"><input id="query" type="search" value="${esc(query)}" placeholder="标题或编号" aria-label="筛选库中作品"><select id="sort" aria-label="排序方式">${options({ latest: "最近更新", last: "最近游玩", seconds: "时长最多", title: "标题顺序" }, sort)}</select></div><small id="count"></small></div>
 ${wish ? "" : tabs({ "": "全部", playing: "在玩", wish: "想玩", done: "玩过", paused: "搁置", dropped: "弃坑", owned: "已入库", recorded: "有游玩记录", saved: "收藏", local: "待关联", removed: "已移除" }, selection, "data-filter")}
 <div class="rule"></div><div id="list"></div></section>`
  );
}
function drawList() {
  const val = query.trim().toLowerCase();
  let data = records().filter((r) => (r.title + " " + r.ref + " " + r.bgm).toLowerCase().includes(val));
  if (page === "heart") data = data.filter((r) => r.status === "wish");
  else if (selection === "local") data = data.filter((r) => r.present && !r.vndb && !r.bgm);
  else if (selection === "removed") data = data.filter((r) => !r.present && r.local.length);
  else if (selection) data = data.filter((r) => r.status === selection);
  if (sort === "title") data.sort((a, b) => a.title.localeCompare(b.title, "zh-CN"));
  else if (sort !== "latest") data.sort((a, b) => b[sort] - a[sort]);
  $("#count").textContent = `共 ${data.length} 部作品`;
  $("#list").innerHTML = data.length
    ? `<div class="posters full">${data.slice(0, bound).map(item).join("")}</div>${bound < data.length ? `<div class="rule"></div>${button("load", "再显示 24 部", "down", "outline")}` : ""}`
    : blank(
        "library",
        "没有找到相符作品",
        "可以更换筛选条件，或搜索并添加新作品。",
        button("search", "检索作品", "search", "outline"),
      );
  loadCovers();
}
function details(ref) {
  const r = find(ref);
  if (!r) {
    const w = d.watches.find((x) => x.ref === ref);
    if (w) return releaseInfo(w);
    return;
  }
  editing = ref;
  const source = r.local.length ? (r.present ? "Playnite" : "Playnite · 已移除") : "工房";
  const links = r.local
    .map(
      (l) =>
        `<div class="info"><strong>${esc(l.title)}</strong><br>${l.catalog ? "来自 Bangumi 公开外链 · " + esc(r.bgm) : l.manual === null ? "使用本地关联" : l.manual ? "手动关联至 " + esc(l.manual) : "已取消关联"}<div class="flex">${button("match", "关联作品", "link", "outline", `data-local="${esc(l.id)}"`)}${l.manual !== null ? button("automatic", "跟随本地", "", "ghost", `data-local="${esc(l.id)}"`) : ""}${r.vndb || r.bgm ? button("unlink", "解除关联", "", "sectionMore", `data-local="${esc(l.id)}"`) : ""}</div></div>`,
    )
    .join("");
  modal(
    r.title,
    `<div class="sheetgame">${poster(r)}<div class="grow"><div class="big">${hours(r.seconds)}<small>累计小时</small></div>
 ${facts([
   ["记录来源", source],
   ["启动次数", r.plays + " 次"],
   ["最近游玩", time(r.last)],
   ["本周新增", hours(r.week) + " 小时"],
 ])}</div></div>
 <div class="rule"></div><div class="form"><label>游玩状态<div class="row"><select id="changeState">${options({ ...Object.fromEntries(Object.entries(d.states).filter(([k]) => k !== "recorded")), auto: r.local.length ? "取消标记 · 跟随 Playnite" : "移除工房状态" }, r.manual ? r.status : r.local.length ? "auto" : r.status)}</select>${button("setState", "保存", "check")}</div></label>
 <small>${r.manual ? "当前使用手动标记。" : "当前状态来自" + source + "。"}保存只影响工房记录，Playnite 的原始数据会保留。</small>
 ${r.vndb ? `<div class="split"><b>VNDB · ${esc(r.vndb)}</b>${button("release", "查看发行与关注", "bell", "outline")}</div>` : r.bgm ? `<div class="info">Bangumi · ${esc(r.bgm)}，尚未关联 VNDB。</div>` : ""}
 ${links}</div>`,
  );
}
let searched = [];
function searchDialog(local = "", key = "") {
  modal(
    local ? "为本地游戏关联作品" : "检索作品",
    `<form class="row" id="searchForm"><input id="term" type="search" maxlength="90" placeholder="作品名、v4 或 b13" value="${esc(key)}" aria-label="作品名或编号" required><button class="btn">${icon("search")} 检索</button></form>
 <p style="margin:12px 0">${local ? "请核对标题与发行日期。关联相同编号后，时长会按作品汇总。" : "搜索公开目录，选择作品加入个人想玩清单。支持 VNDB、Bangumi 编号。"}</p><div id="matches"></div>`,
  );
  $("#term").focus();
  let turn = 0;
  $("#searchForm").onsubmit = async (e) => {
    const request = ++turn;
    e.preventDefault();
    const holder = $("#matches"),
      term = $("#term").value.trim();
    if (!term) return;
    holder.innerHTML = '<div class="loading">检索中…</div>';
    try {
      const rows = await post("search", { query: term });
      if (!holder.isConnected || turn !== request) return;
      searched = rows;
      holder.innerHTML =
        rows
          .map(
            (r, i) =>
              `<button class="gameRow" data-action="choose" data-row="${i}" data-local="${esc(local)}">${poster(r, true)}<span class="name"><strong class="ellip">${esc(r.title)}</strong><small>${esc(r.ref)} · ${esc(r.release || "日期待定")}</small></span>${pill(local ? "关联" : find(r.ref) ? "查看" : "想玩")}</button>`,
          )
          .join("") || blank("search", "没有找到作品", "试试使用作品原名或 VNDB 编号。");
      loadCovers();
    } catch (error) {
      if (turn === request) holder.textContent = error.message;
    }
  };
}
function watchPage() {
  return (
    intro(
      "发行追踪",
      "每天中午检查一次。只在出现新的匹配记录或发售日变化时发送图片提醒。",
      button("search", "检索作品", "search"),
    ) +
    `<section class="box">${heading("关注中的版本", pill(d.watches.length + " 条"))}
 ${d.watches.map((r, i) => `<div class="gameRow flex">${poster(r, true)}<span class="grow"><strong class="ellip">${esc(r.title)}</strong><small>${esc(r.ref)} · ${esc(r.rule)} · 上次检查 ${time(r.checked)}</small></span>${pill(r.muted ? "已静默" : "提醒中", r.muted ? "empty" : "ok")}<span class="actions">${button("viewWatch", "详情", "", "outline", `data-row="${i}"`)}${button("mute", r.muted ? "恢复" : "静默", "", "ghost", `data-row="${i}"`)}${button("unwatch", "取消", "", "sectionMore danger", `data-row="${i}"`)}</span></div>`).join("") || blank("bell", "还没有关注的版本", "在游戏库打开已关联 VNDB 的作品，选择「查看发行与关注」。", more("library", "去游戏库"))}</section>`
  );
}
async function releaseInfo(r) {
  editing = r.ref;
  const sel = {
    中文: "所有中文记录",
    官中: "官方中文",
    简中: "简体中文",
    繁中: "繁体中文",
    "官中 简中 Windows": "Windows 官方简中",
    "简中 补丁": "简中补丁",
    "中文 Switch": "Switch 中文",
    "中文 非机翻": "中文 · 未标机翻",
  };
  if (r.rule) sel[r.rule] = r.rule;
  modal(
    "发行记录 · " + r.ref,
    `<h3>${esc(r.title)}</h3><div class="rule"></div><div class="row"><select id="rule" aria-label="关注条件">${options(sel, r.rule || "中文")}</select>${button("follow", "关注", "bell")}</div><div id="versions"></div>`,
  );
  const holder = $("#versions"),
    select = $("#rule");
  async function lookup() {
    const rule = select.value;
    holder.innerHTML = '<div class="loading">核对发行记录…</div>';
    try {
      const list = await post("releases", { ref: r.ref, rule });
      if (select.value !== rule) return;
      holder.innerHTML =
        list
          .map(
            (v) =>
              `<div class="gameRow"><div><b>${esc(v.title)}</b><small>${esc(v.date)} · ${esc(v.id)}</small></div></div>`,
          )
          .join("") || blank("bell", "暂无匹配记录", "仍可先关注，出现匹配版本时再提醒。");
    } catch (error) {
      holder.textContent = error.message;
    }
  }
  select.onchange = lookup;
  await lookup();
}
let catalogTimer;
function catalogPanel() {
  const c = d.catalog;
  if (!c?.enabled) return "";
  const matched = records().filter((r) => r.present && r.vndb).length;
  const bgm = records().filter((r) => r.present && r.bgm && !r.vndb).length;
  const fromBgm = records().filter((r) => r.present && r.local.some((l) => l.catalog)).length;
  const note = c.running
    ? `正在核对 ${c.processed} / ${c.total}`
    : c.total
      ? `上次核对 ${c.processed} 部，找到 ${c.linked} 条外链${c.errors ? "，有 " + c.errors + " 项未完成" : ""}。`
      : "只采用唯一且无冲突的作品链接。";
  return `<div class="box stack">${heading("作品编号", pill(c.automatic ? "同步后自动核对" : "手动核对"))}
  ${facts([
    ["已关联 VNDB", matched + " 部"],
    ["通过 Bangumi 补全", fromBgm + " 部"],
    ["仅关联 Bangumi", bgm + " 部"],
  ])}
  <p id="catalogProgress" role="status">${esc(note)}</p>
  <div class="flex">${button("catalog", c.running ? "正在核对" : "核对 Bangumi 外链", "link", "outline", c.running || !bgm ? "disabled" : "")}</div></div>`;
}
async function pollCatalog() {
  const panel = $("#catalogProgress");
  if (!panel || page !== "pc") return;
  try {
    const c = await post("catalogStatus");
    if (!panel.isConnected) return;
    if (!c.running) {
      await refresh();
      return;
    }
    panel.textContent = `正在核对 ${c.processed} / ${c.total}`;
    catalogTimer = setTimeout(pollCatalog, 3000);
  } catch {
    if (panel.isConnected) panel.textContent = "核对进展暂时不可用，请稍后刷新。";
  }
}
function devices() {
  const x = d.device,
    dev = x.device;
  return (
    intro(
      "连接 Playnite",
      "在电脑上游玩，在工房里整理。",
      button("refresh", "刷新", "refresh", "outline"),
    ) +
    `<section class="twocol"><div class="stack"><div class="box">${heading(deviceName(), `<span class="inline">${statusDot()}${devState()}</span>`)}
 ${facts([
   ["私人群", d.group || "未配置"],
   ["库主人", d.account || "未配置"],
   ["最近同步", time(dev?.synced)],
   ["本机同步范围", (dev?.count || 0) + " 部"],
   ["已关联目录", records().filter((r) => r.present && (r.bgm || r.vndb)).length + " 部"],
 ])}
 <div class="info">只有指定群内的本人可以调用这份游戏库。群内发出的图片会对群成员可见。</div>
 <div class="rule"></div><div class="flex">${button("pair", dev ? "重新配对" : "创建设备", "link", "btn", x.listening ? "" : "disabled")}${dev ? button("revoke", "撤销设备", "", "outline danger") : ""}</div>
 </div><div class="box">${heading("待关联作品", button("allLocal", "全部 " + unlinked().length, "next", "sectionMore"))}${
   unlinked()
     .slice(0, 5)
     .map((r) => row(r, "点击查看本地记录并关联作品"))
     .join("") || "<p>目前没有需要关联的本地作品。</p>"
 }</div></div>
 <div class="stack">${catalogPanel()}<div class="box stack"><h2>连接步骤</h2><div><b>01　设置私人群</b><p>在插件配置中填写适配器实例、群号、QQ 号和本机监听端口。部署 HTTPS 同步地址并重载插件。</p></div>
 <div><b>02　安装扩展</b><p>从项目发布页下载 GalAtelier 安装包，在 Playnite 中打开。重启 Playnite 后进入「附加组件 → 扩展设置 → Gal 工房」。</p></div>
 <div><b>03　配对并同步</b><p>创建设备，将一次显示的密钥和完整 HTTPS 地址填入扩展。默认同步路径为 <code>${esc(x.route)}</code>。</p></div>
 <div><b>04　检查同步范围</b><p>使用游戏右键菜单手动加入或排除作品。更改只作用于同步范围，本机的时长、存档和启动参数保持原样。</p></div></div></div></section>`
  );
}
function deliveryPage() {
  const states = {
    building: "生成中",
    sending: "发送中",
    sent: "调用成功",
    failed: "未确认",
    empty: "无内容",
  };
  const rows = d.deliveries;
  return (
    intro(
      "每日简讯",
      "同一群、同一天、同一栏目只自动分发一次。发送结果以适配器返回为准。",
      button("refresh", "刷新", "refresh", "outline"),
    ) +
    `<div class="stack"><div class="box">${heading("推送会话", pill("默认 " + d.defaultPolicy.time))}
 ${d.targets.map((v, i) => `<div class="gameRow flex"><span class="seal">${icon("mail")}</span><span class="grow"><strong class="ellip">${esc(v.target)}</strong><small>${esc(v.policy.time)}　${v.policy.short ? "单图摘要" : "独立分发"}　${v.policy.columns.map((c) => esc(d.sections[c])).join(" / ") || "暂停"}</small></span>${pill(v.fixed ? "白名单" : v.active ? "已订阅" : "未生效")}${button("editPolicy", "编辑", "", "outline", `data-row="${i}"`)}</div>`).join("") || blank("mail", "还没有推送会话", "在目标群发送「工房 推送 开启」，或在插件配置中维护白名单。")}
 <p>全局排除 · ${esc(d.filters)}</p></div>
 <div class="box">${heading("分发记录", pill("最近 " + rows.length + " 条"))}
 <div class="tableWrap"><table><thead><tr><th>开始时间</th><th>会话</th><th>栏目</th><th>生成</th><th>就绪后等待</th><th>结果</th><th>操作</th></tr></thead><tbody>
 ${rows.map((r, i) => `<tr><td>${time(r.started)}</td><td>${esc(r.target)}</td><td>${esc(d.sections[r.section])}</td><td>${r.ready ? (r.ready - r.started).toFixed(1) + " s" : "—"}</td><td>${r.attempted ? (r.attempted - r.ready).toFixed(2) + " s" : "—"}</td><td>${pill(states[r.state], r.state)} <small>${esc(r.error)}</small></td><td>${r.day === d.today && (r.state === "failed" || (["building", "sending"].includes(r.state) && r.started < d.now - 600)) ? button("retry", "单项补发", "", "sectionMore", `data-row="${i}"`) : "—"}</td></tr>`).join("")}</tbody></table></div>
 ${rows.length ? "" : "<p>尚未运行定时推送。</p>"}</div>
 <div class="box">${heading("近 14 天互动")}<div class="flex">${Object.entries({
   sheets: "候选图片",
   opened: "进入详情",
   wished: "加入想玩",
   digest_open: "展开简讯",
   recommend: "推荐作品",
   watch_failed: "提醒未确认",
 })
   .map(([k, v]) => pill(v + " · " + (d.metrics[k] || 0)))
   .join("")}</div></div></div>`
  );
}

const themeInfo = {
  starlit: "星轨与细金边，深蓝夜空下的经典卡片。",
  sakura: "柔光樱粉与花笺，适合白天阅读。",
  celadon: "青瓷釉面与赭金印记，轻盈安静。",
  noir: "浓墨底色与米金细线，衬托暗色封面。",
  seaside: "海边站台的黄昏。宽幅场景、立绘和对白框。",
  folio: "独立杂志的封面与内页。大字标题、分栏和页边索引。",
  cinema: "深色电影放映厅。宽银幕剧照、胶片孔与票根。",
};
function themes() {
  return (
    intro("卡片主题", "选择一张样卡查看全图。设置会应用到作品查询和未指定主题的每日推送。") +
    `<div class="themegrid">${Object.entries(d.themes)
      .map(
        ([k, title]) =>
          `<button class="themeItem ${d.theme === k ? "active" : ""}" data-action="preview" data-theme="${esc(k)}" aria-pressed="${k === d.theme}">
 <div class="sample"><img class="preview" src="./assets/${esc(k)}.webp" alt="${esc(title)}主题的作品卡片"></div>
 <div class="split"><h3>${esc(title)}</h3>${d.theme === k ? pill("使用中", "ok") : icon("next")}</div><p>${esc(themeInfo[k])}</p></button>`,
      )
      .join("")}</div>
 <div class="info themeFoot">作品资料与早报随主题变化。私人记录、周报和简短回执使用本机绘制的书简，内容不会传给远程渲染器。</div>`
  );
}
function checkBox(id, label, value, extra = "") {
  return `<label class="check"><input type="checkbox" id="${id}" ${value ? "checked" : ""} ${extra}>${esc(label)}</label>`;
}
function translation() {
  const t = d.translation;
  order = t.providers.slice();
  return (
    intro(
      "翻译设置",
      "标题保留原文，简介译成简体中文。仅处理推送中需要翻译的公开资料。",
      pill(t.enabled ? "已启用" : "未启用", t.enabled ? "ok" : "empty"),
    ) +
    `<div class="twocol"><section class="box">${heading("推送翻译", checkBox("translate", "启用翻译", t.enabled))}
 <div class="form"><div class="info">从上到下尝试供应商。超时、返回格式异常或数字不一致时自动换到下一项，全部失败就使用原文。个人书库、群号和设备信息不参与翻译。</div>
 <div><div class="split"><h3>调用顺序</h3><small id="selected"></small></div><div id="providers"></div></div>
 <div><h3>可选聊天模型</h3><div class="scroll" id="providerList"></div></div>
 <div class="pairgrid"><label>单次超时（秒）<input id="timeout" type="number" value="${t.timeout}" min="3" max="40" required></label><label>缓存天数（0 关闭）<input id="ttl" type="number" value="${t.ttlDays}" min="0" max="180" required></label></div>
 <div class="flex">${button("saveLang", "保存设置", "check")}${button("testLang", "测试顺序", "lang", "outline")}</div></div></section>
 <section class="stack"><div class="box">${heading("最近一次翻译")}<div id="lastCheck" aria-live="polite">${checkResult(t.last)}</div></div>
 <div class="box">${heading("测试原文")}<p lang="ja">夏の終わり、海辺の駅で再会する。</p><div class="rule"></div><small>测试会使用当前顺序和指定的超时调用模型，可能产生少量费用。测试不会在群内发图。</small></div></section></div>`
  );
}
function checkResult(last) {
  return last.state === "idle"
    ? "<p>还没有翻译记录。</p>"
    : `${pill(last.state === "ok" ? "翻译成功" : "保留原文", last.state)}${facts([
        ["供应商", last.provider || "—"],
        ["已跳过或失败", last.fallbacks + " 项"],
      ])}${last.text ? `<div class="info">${esc(last.text)}</div>` : ""}`;
}
function drawProviders() {
  const choices = d.translation.choices;
  $("#selected").textContent = order.length + " / 12";
  $("#providers").innerHTML =
    order
      .map((name, i) => {
        const data = `data-row="${i}"`;
        return `<div class="provider"><b class="seq">${i + 1}</b><span>${esc(name)} ${choices.includes(name) ? "" : pill("不可用", "failed")}</span>${bare("up", "up", "上移", data + (i ? "" : " disabled"))}${bare("down", "down", "下移", data + (i === order.length - 1 ? " disabled" : ""))}${bare("remove", "close", "移除", data)}</div>`;
      })
      .join("") || "<p>从下方选择模型，第一个将作为主供应商。</p>";
  $("#providerList").innerHTML =
    choices
      .map((name, i) =>
        checkBox(
          "provider" + i,
          name,
          order.includes(name),
          `data-option="${i}" ${order.length >= 12 && !order.includes(name) ? "disabled" : ""}`,
        ),
      )
      .join("") || "<p>请先在 AstrBot 中启用聊天模型。</p>";
}
function policyDialog(i) {
  const v = d.targets[i],
    p = v.policy;
  modal(
    "编辑每日推送",
    `<div class="form"><div class="info">${esc(v.target)}</div>
 <div class="pairgrid"><label>发送时间（服务器）<input type="time" id="deliverAt" value="${p.time}" required></label>
 <label>每栏上限（0 跟随默认）<input type="number" id="limit" value="${p.count}" min="0" max="24" required></label></div>
 <div><b>订阅栏目</b><div class="checks">${Object.entries(d.sections)
   .filter(([k]) => k !== "digest")
   .map(([k, n]) => checkBox("col-" + k, n, p.columns.includes(k), `data-col="${k}"`))
   .join("")}</div><small>全部取消后，这个会话会暂停每日推送。</small></div>
 ${checkBox("brief", "单图摘要 · 精选纪念日、寿星与最多三部新作", p.short)}
 ${checkBox("localTrans", "允许使用全局翻译设置", p.translate)}
 <label>图片主题<select id="style">${options({ "": "跟随全局", ...d.themes }, p.theme)}</select></label>
 <label>额外排除词<textarea id="exclude" rows="3" placeholder="每行一个词，最多 40 行">${esc(p.exclude.join("\n"))}</textarea></label>
 <div class="flex">${button("savePolicy", "保存", "check", "btn", `data-row="${i}"`)}${v.override ? button("resetPolicy", "恢复默认", "", "outline", `data-row="${i}"`) : ""}${v.fixed ? "" : button("unsubscribe", "退订", "", "sectionMore danger", `data-row="${i}"`)}</div></div>`,
  );
}
function guide() {
  modal(
    "QQ 群指令速查",
    `<p>工房把编号和提示写进图片。在 QQ 引用那张图片，回复「看 1」或「想玩 1」。也可以直接发送完整指令。个人卡片编号保留 20 分钟，早报引用可用 24 小时。</p><div class="rule"></div>${facts(
      [
        ["找作品", "工房 找 简中 校园 8小时内"],
        ["选候选", "工房 看 1"],
        ["查版本", "工房 版本 v4 官中 Windows"],
        ["发行提醒", "工房 关注 v4 官中"],
        ["加入清单", "工房 想玩 v4"],
        ["跟随本地状态", "工房 跟随 v4"],
        ["查看书库", "工房 游戏库"],
        ["本周记录", "工房 本周"],
        ["从想玩中抽取", "工房 挑一部"],
        ["展开早报", "工房 今日 新作"],
      ],
    )}<div class="info">绑定后的个人书库只在指定私人群响应本人。发出的图片对该群所有成员可见。</div>`,
  );
}
function connection() {
  confirmAction(
    d.device.device ? "替换已配对设备" : "创建设备",
    "只显示一次设备密钥，旧密钥将立即失效。在自己的 Playnite 设置中填写，请勿在群里发送。",
    async () => {
      const { token } = await post("pair", { confirm: true, label: "Playnite" });
      modal(
        "保存设备密钥",
        `<div class="form"><label>复制后粘贴到 Playnite 扩展的设备密钥栏<input readonly id="pairKey" autocomplete="off" value="${esc(token)}"></label><div class="info warm">关闭后无法再次查看。请同时填写完整 HTTPS 同步地址，路径为 ${esc(d.device.route)}。</div><div class="actions">${button("copy", "复制密钥", "copy")}${button("close", "已保存", "", "outline")}</div></div>`,
      );
      $("#pairKey").select();
      await refresh();
    },
  );
}
function valid(selector) {
  const el = $(selector);
  if (!el.reportValidity()) throw new Error("请检查输入的范围。");
  return el.value;
}

async function handle(btn) {
  const { page: p, game, action: a, row, theme, filter, local } = btn.dataset,
    i = Number(row);
  if (a === "close") return sheet.close();
  if (a === "refresh") return refresh();
  if (a === "guide") return guide();
  if (!d) return;
  if (p) return navigate(p);
  if (game) return details(game);
  if (filter !== undefined) {
    selection = filter;
    bound = 24;
    render();
    return;
  }
  const watch = d.watches[i],
    target = d.targets[i]?.target,
    r = find(editing);
  switch (a) {
    case "load":
      bound += 24;
      return drawList();
    case "recent":
      return details(
        records()
          .filter((g) => g.last)
          .sort((a, b) => b.last - a.last)[0].ref,
      );
    case "connect":
      return navigate("pc");
    case "pick": {
      const options = records().filter((x) => x.status === "wish");
      if (!options.length)
        return modal(
          "从想玩中挑一部",
          blank(
            "heart",
            "还没有想玩的作品",
            "先从公开目录选一部加入清单。",
            button("search", "添加作品", "plus"),
          ),
        );
      return details(options[Math.floor(Math.random() * options.length)].ref);
    }
    case "search":
      return searchDialog();
    case "setState":
      return update(
        "status",
        { ref: r.ref, title: r.title, status: $("#changeState").value },
        "已保存游玩状态",
      );
    case "catalog":
      return confirmAction(
        "核对公开条目",
        "仅查询 Bangumi 作品编号，每次最多 100 条。作品标题、账号和游玩记录不会提交。已核对的外链会缓存，手动关联始终优先。",
        () => update("catalog", { confirm: true }, "已检查需要核对的编号"),
      );
    case "match":
      return searchDialog(local, r.local.find((v) => v.id === local)?.title || r.title);
    case "automatic":
    case "unlink":
      return confirmAction(
        a === "automatic" ? "恢复本地关联" : "解除目录关联",
        "保留 Playnite 中的原始数据。关联变化会影响工房的时长汇总，已收藏的目录记录会保留。",
        () => update("link", { local, auto: a === "automatic", ref: "" }, "已更新关联"),
      );
    case "choose": {
      const item = searched[i];
      if (local)
        return confirmAction(
          "确认关联",
          `将本地记录关联至《${item.title}》 · ${item.ref}。同一编号下的游玩时间将合并显示。`,
          () => update("link", { local, ref: item.ref }, "关联成功"),
        );
      if (find(item.ref)) return details(item.ref);
      return update("status", { ref: item.ref, title: item.title, status: "wish" }, "已加入想玩清单");
    }
    case "viewWatch":
      return releaseInfo(watch);
    case "release":
      return releaseInfo(r);
    case "follow": {
      const rule = $("#rule").value,
        record = r || d.watches.find((w) => w.ref === editing);
      return update(
        "watch",
        { ref: editing, title: record.title, action: "关注", rule },
        "已开启发行提醒",
      );
    }
    case "mute":
      return update(
        "watch",
        { ref: watch.ref, action: watch.muted ? "恢复提醒" : "静默", rule: watch.rule },
        watch.muted ? "已恢复提醒" : "已静默",
      );
    case "unwatch":
      return confirmAction("取消发行提醒", `不再追踪《${watch.title}》的「${watch.rule}」版本。`, () =>
        update("watch", { ref: watch.ref, action: "取消关注", rule: watch.rule }, "已取消关注"),
      );
    case "allLocal":
      navigate("library");
      selection = "local";
      return render();
    case "pair":
      return connection();
    case "revoke":
      return confirmAction("撤销配对", "当前设备将停止同步，已同步到工房的记录仍然保留。", () =>
        update("revoke", { confirm: true }, "配对已撤销"),
      );
    case "copy": {
      $("#pairKey").select();
      try {
        await navigator.clipboard.writeText($("#pairKey").value);
        btn.textContent = "已复制";
      } catch {
        btn.textContent = "请按 Ctrl+C 复制";
      }
      return;
    }
    case "preview":
      return modal(
        d.themes[theme],
        `<img class="previewFull" src="./assets/${esc(theme)}.webp" alt="完整样卡"><div class="rule"></div><div class="split"><p>${esc(themeInfo[theme])}</p>${theme === d.theme ? pill("使用中", "ok") : button("setTheme", "设为默认", "check", "btn", `data-theme="${esc(theme)}"`)}</div>`,
      );
    case "setTheme":
      return update("theme", { theme }, "已切换至" + d.themes[theme]);
    case "up":
    case "down":
    case "remove": {
      const [key] = order.splice(i, 1);
      if (a !== "remove") order.splice(i + (a === "up" ? -1 : 1), 0, key);
      return drawProviders();
    }
    case "saveLang":
      return update(
        "translation",
        {
          enabled: $("#translate").checked,
          providers: order.slice(),
          timeout: Number(valid("#timeout")),
          ttlDays: Number(valid("#ttl")),
        },
        "翻译设置已保存",
      );
    case "testLang": {
      const holder = $("#lastCheck"),
        timeout = Number(valid("#timeout"));
      holder.innerHTML = '<div class="loading">依次测试中…</div>';
      try {
        holder.innerHTML = checkResult(await post("test", { providers: order.slice(), timeout }));
      } catch (error) {
        holder.textContent = error.message;
      }
      return;
    }
    case "editPolicy":
      return policyDialog(i);
    case "unsubscribe":
      return confirmAction("退订每日推送", target, () => update("unsubscribe", { target }, "已退订"));
    case "resetPolicy":
      return confirmAction("恢复默认设置", "此会话将跟随全局栏目、时间和主题。", () =>
        update("policy", { target, policy: null }, "已恢复默认"),
      );
    case "savePolicy":
      return update(
        "policy",
        {
          target,
          policy: {
            time: valid("#deliverAt"),
            count: Number(valid("#limit")),
            short: $("#brief").checked,
            theme: $("#style").value,
            translate: $("#localTrans").checked,
            columns: $$("[data-col]:checked").map((x) => x.dataset.col),
            exclude: $("#exclude")
              .value.split(/\n/)
              .map((s) => s.trim())
              .filter(Boolean),
          },
        },
        "已保存推送设置",
      );
    case "retry": {
      const item = d.deliveries[i];
      return confirmAction(
        "确认单项补发",
        `将向 ${item.target} 补发今天的「${d.sections[item.section]}」。未确认的消息可能已经到达，请先检查群记录。`,
        () =>
          update("retry", { target: item.target, section: item.section }, "已提交补发，稍后刷新查看结果"),
      );
    }
  }
}
document.addEventListener("click", async (event) => {
  const btn = event.target.closest("button");
  if (!btn || btn.disabled || (btn.type === "submit" && btn.closest("form"))) return;
  btn.disabled = true;
  try {
    await handle(btn);
  } catch (e) {
    notify(e.message || "操作没有完成，请稍后重试。");
  } finally {
    btn.disabled = false;
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "sort") {
    sort = e.target.value;
    bound = 24;
    drawList();
  }
  if (e.target.dataset.option !== undefined) {
    const item = d.translation.choices[Number(e.target.dataset.option)],
      pos = $("#providerList").scrollTop;
    if (e.target.checked) {
      if (order.length < 12 && !order.includes(item)) order.push(item);
    } else order = order.filter((v) => v !== item);
    drawProviders();
    $("#providerList").scrollTop = pos;
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "query") {
    query = e.target.value;
    bound = 24;
    drawList();
  }
});
function toggleMenu(open) {
  $("#rail").classList.toggle("open", open);
  $("#shade").hidden = !open;
  $("#menu").setAttribute("aria-expanded", String(open));
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") toggleMenu(false);
  if (
    e.key === "/" &&
    !sheet.open &&
    d &&
    !e.ctrlKey &&
    !e.metaKey &&
    !e.altKey &&
    !e.target.matches("input,select,textarea")
  ) {
    e.preventDefault();
    searchDialog();
  }
});
$("#menu").onclick = () => toggleMenu(true);
$("#shade").onclick = () => toggleMenu(false);
sheet.addEventListener("close", () => {
  if (!sheet.open) {
    body.replaceChildren();
    searched = [];
  }
});
sheet.addEventListener("click", (e) => {
  if (e.target === sheet) {
    const r = sheet.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
      sheet.close();
  }
});
for (const [id, k] of Object.entries({
  menu: "menu",
  refresh: "refresh",
  help: "help",
  searchIcon: "search",
}))
  $("#" + id).innerHTML = icon(k);
refresh();
