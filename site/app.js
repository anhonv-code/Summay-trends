// หน้าเว็บอ่านไฟล์ JSON ที่ worker เขียนไว้ในโฟลเดอร์ data/ แล้ววาดทุกส่วนใหม่ทุก 60 วินาที
"use strict";

const SIDE_COLOR = {opposition: "#ff8a5c", government: "#58c4a4", cabinet: "#9b8cff", chair: "#c9ced9", other: "#5d6680",
  management: "#7cc4ff", analyst: "#f3b448", host: "#c9ced9"};
// ข้อความที่ต่างกันในแต่ละโปรไฟล์ (สภา / ตลาดหลักทรัพย์) มาจาก data/profile.json ถ้าไม่มีจะใช้ค่าตั้งต้นนี้
const DEFAULT_LABELS = {party: "กลุ่ม", parties_all: "ทุกกลุ่ม", items: "ประเด็น", items_filter: "", events: "เหตุการณ์", event_by: "โดย",
  event_against: "ถึง", event_kind: "ช่วงเหตุการณ์", tile_groups: "กลุ่มที่พบ", tile_groups_source: "parties", stat_side: "เวลาพูดแยกตามฝ่าย",
  stat_party: "เวลาพูดแยกตามกลุ่ม", stat_speakers: "ผู้พูดนานที่สุด", stat_items: "", stat_event_by: "", stat_event_against: "", color_note: ""};
function L(k) { const l = (S.profile && S.profile.labels) || {}; return k in l ? l[k] : DEFAULT_LABELS[k]; }
const PALETTE = ["#ff8a5c", "#7cc4ff", "#58c4a4", "#f3b448", "#e37ad8", "#9b8cff", "#ff6b8b", "#9fd36a", "#4fd1d9", "#d9a46b", "#b0b8ff", "#ffd36b"];
const TZ = "Asia/Bangkok";
const S = {profile: {}, status: {}, videos: {}, cards: [], protests: [], stats: {}, pxPerMin: 4, shown: 60, phraseSide: null};

// ---------- ตัวช่วยเล็ก ๆ ----------
const $ = (id) => document.getElementById(id);
function esc(s) { // ป้องกันข้อความจาก AI ถูกตีความเป็น HTML
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
function hash(s) { let h = 0; for (const ch of String(s)) h = (h * 31 + ch.codePointAt(0)) >>> 0; return h; }
function partyColor(c) { return c.party ? PALETTE[hash(c.party) % PALETTE.length] : (SIDE_COLOR[c.side] || SIDE_COLOR.other); }
function hm(ts) { return new Date(ts * 1000).toLocaleTimeString("th-TH", {hour: "2-digit", minute: "2-digit", timeZone: TZ}); }
function dayLabel(d) {
  const dt = new Date(d + "T12:00:00+07:00");
  return dt.toLocaleDateString("th-TH", {weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: TZ});
}
function dur(sec) { sec = Math.round(sec || 0); const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60); return h ? `${h} ชม. ${m} น.` : `${m} นาที`; }
function sideName(s) { return (S.profile.sides || {})[s] || s || "-"; }
async function getJSON(name) {
  const r = await fetch(`data/${name}?t=${Date.now()}`);
  if (!r.ok) throw new Error(name);
  return r.json();
}

// ---------- ตัวเล่น YouTube ----------
let player = null, playerReady = false, playerVideo = null;
window.onYouTubeIframeAPIReady = () => {
  const vid = defaultVideo();
  if (!vid) return;
  makePlayer(vid, 0);
};
function makePlayer(vid, start) {
  $("playerEmpty").hidden = true;
  playerVideo = vid;
  player = new YT.Player("player", {videoId: vid, playerVars: {start: Math.floor(start || 0), rel: 0, playsinline: 1},
    events: {onReady: () => { playerReady = true; }}});
}
function defaultVideo() {
  if (S.status.live_video) return S.status.live_video;
  const ids = Object.keys(S.videos).sort((a, b) => (S.videos[b].start_ts || 0) - (S.videos[a].start_ts || 0));
  return ids[0] || null;
}
function seek(vid, off) {
  $("ytLink").href = `https://www.youtube.com/watch?v=${encodeURIComponent(vid)}&t=${Math.floor(off)}s`;
  if (!window.YT || !YT.Player) { window.open($("ytLink").href, "_blank", "noopener"); return; }
  if (!player) { makePlayer(vid, off); }
  else if (playerReady && playerVideo !== vid) { player.loadVideoById({videoId: vid, startSeconds: Math.floor(off)}); playerVideo = vid; }
  else if (playerReady) { player.seekTo(Math.floor(off), true); player.playVideo(); }
  $("playerPanel").scrollIntoView({behavior: "smooth", block: "start"});
}
function loadYT() { const s = document.createElement("script"); s.src = "https://www.youtube.com/iframe_api"; document.head.appendChild(s); }

// ---------- ส่วนหัวและสถานะ ----------
function renderHeader() {
  const p = S.profile, st = S.status;
  if (p.title) { $("title").textContent = p.title; document.title = p.title; }
  $("subtitle").textContent = p.subtitle || "";
  $("channelName").textContent = p.channel_name ? `จาก ${p.channel_name}` : "";
  const pill = $("statusPill");
  pill.className = "status-pill " + (st.live_video ? "live" : st.state === "need_key" || st.state === "quota" || st.state === "error" ? "warn" : "ok");
  $("statusText").textContent = st.live_video ? "กำลังถ่ายทอดสด · " + (st.message || "") : (st.message || "พร้อม");
  const vid = defaultVideo();
  if (vid) $("ytLink").href = `https://www.youtube.com/watch?v=${encodeURIComponent(vid)}`;
  const rows = [
    ["สถานะ", st.message || "-"],
    ["อัปเดตล่าสุด", st.updated_at ? hm(st.updated_at) : "-"],
    ["สรุปสำเร็จล่าสุด", st.last_ok_at ? hm(st.last_ok_at) : "-"],
    ["โมเดล AI", st.model || "-"],
    ["ข้อผิดพลาดล่าสุด", st.last_error ? `${st.last_error_at ? hm(st.last_error_at) + " · " : ""}${st.last_error}` : "ไม่มี"],
  ];
  if (p.notice) $("noticeText").textContent = p.notice;
  $("footerNote").textContent = p.footer_note || "";
  $("colorNote").textContent = L("color_note") || "";
  $("statusBox").innerHTML = "<dl>" + rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("") + "</dl>";
}

function renderTiles() {
  const c = (S.stats.coverage || {});
  const tiles = [[c.windows || 0, "ช่วงที่สรุปแล้ว"], [c.speakers || 0, "ผู้พูดที่ระบุชื่อได้"], [dur(c.seconds), "ช่วงเวลาที่ครอบคลุม"], [L("tile_groups_source") === "ministers" ? (c.ministers || 0) : (c.parties || 0), L("tile_groups")]];
  $("tiles").innerHTML = tiles.map(([v, l]) => `<div class="tile"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
}

// ---------- เส้นเวลา ----------
function renderTimelines() {
  const byDay = {};
  for (const c of S.cards) (byDay[c.day] = byDay[c.day] || {cards: [], protests: []}).cards.push(c);
  for (const p of S.protests) (byDay[p.day] = byDay[p.day] || {cards: [], protests: []}).protests.push(p);
  const days = Object.keys(byDay).sort();
  if (!days.length) { $("timelines").innerHTML = `<p class="hint">ยังไม่มีข้อมูล เมื่อระบบสรุปช่วงแรกเสร็จ แท่งสีจะปรากฏที่นี่</p>`; return; }
  const ppm = S.pxPerMin;
  $("timelines").innerHTML = days.map((d, i) => {
    const {cards, protests} = byDay[d];
    const t0 = Math.floor(Math.min(...cards.map((c) => c.t), ...protests.map((p) => p.t)) / 1800) * 1800;
    const t1 = Math.ceil(Math.max(...cards.map((c) => c.t_end), ...protests.map((p) => p.t)) / 1800) * 1800;
    const width = Math.max(320, (t1 - t0) / 60 * ppm);
    const x = (t) => ((t - t0) / 60 * ppm).toFixed(1);
    let axis = "";
    for (let t = t0; t <= t1; t += 1800) axis += `<span style="left:${x(t)}px">${hm(t)}</span>`;
    const bar = (c) => {
      const w = Math.max(3, (c.t_end - c.t) / 60 * ppm);
      const cls = ["bar", c.kind === "break" || c.kind === "other" ? c.kind : "", c.confidence === "low" ? "lowconf" : ""].join(" ");
      const label = c.kind === "protest" ? L("events") : (c.speaker || (c.kind === "break" ? "พัก" : "?"));
      return `<button class="${cls}" style="left:${x(c.t)}px;width:${w.toFixed(1)}px;background:${partyColor(c)}" data-card="${esc(c.id)}" title="${esc(hm(c.t) + "–" + hm(c.t_end) + " " + (c.speaker || "") + " · " + (c.topic || ""))}">${esc(label)}</button>`;
    };
    const laneDefs = S.profile.lanes || [{label: "ผู้พูด", sides: null}];
    const inLane = (c, ld, i) => ld.sides ? ld.sides.includes(c.side) || (i === 0 && !laneDefs.some((x) => x.sides && x.sides.includes(c.side))) : true;
    const lanes = laneDefs.map((ld, i) => `<div class="tl-lane"><span class="tl-label">${esc(ld.label)}</span>${cards.filter((c) => inLane(c, ld, i)).map(bar).join("")}</div>`).join("");
    const ticks = protests.map((p, k) => `<button class="tick" style="left:${x(p.t)}px" data-protest="${esc(d)}|${k}" title="${esc(hm(p.t) + " " + L("event_by") + " " + (p.by || "ไม่ทราบชื่อ"))}"></button>`).join("");
    return `<div class="day"><h3>วันที่ ${i + 1} · ${esc(dayLabel(d))}</h3>
      <div class="tl-scroll"><div class="tl" style="width:${width}px">
        <div class="tl-axis">${axis}</div>
        ${lanes}
        <div class="tl-lane small"><span class="tl-label">${esc(L("events"))}</span>${ticks}</div>
      </div></div></div>`;
  }).join("");
  S._protestsByDay = byDay;
}
function showDetail(html) { const d = $("detail"); d.innerHTML = html; d.hidden = false; }
$("timelines").addEventListener("click", (e) => {
  const b = e.target.closest("[data-card],[data-protest]");
  if (!b) return;
  if (b.dataset.card) {
    const c = S.cards.find((x) => x.id === b.dataset.card);
    if (c) showDetail(cardHTML(c));
  } else {
    const [d, k] = b.dataset.protest.split("|");
    const p = S._protestsByDay[d].protests[+k];
    showDetail(`<div class="card-top"><span class="card-time">${hm(p.t)}</span><span class="card-speaker">${esc(L("event_by"))} ${esc(p.by || "ไม่ทราบชื่อ")}</span>${p.party ? `<span class="badge">${esc(p.party)}</span>` : ""}</div>
      <div class="card-sum">${p.against ? esc(L("event_against")) + " " + esc(p.against) + " · " : ""}${esc(p.reason || "")}</div>
      <button class="watch" data-seek="${esc(p.video_id)}|${p.off}">▶ ดูช่วงนี้ในวิดีโอ</button>`);
  }
});
$("zoomIn").onclick = () => { S.pxPerMin = Math.min(16, S.pxPerMin * 1.5); renderTimelines(); };
$("zoomOut").onclick = () => { S.pxPerMin = Math.max(1, S.pxPerMin / 1.5); renderTimelines(); };

// ---------- สถิติ ----------
function rows(list, valueFn, labelFn, colorFn) {
  if (!list || !list.length) return `<p class="hint">ยังไม่มีข้อมูล</p>`;
  const max = Math.max(...list.map(valueFn)) || 1;
  return list.slice(0, 10).map((x) => `<div class="row"><span class="name">${esc(x.name)}${x.party ? ` <span class="muted">· ${esc(x.party)}</span>` : ""}</span><span class="val">${esc(labelFn(x))}</span>
    <span class="meter"><i style="width:${(valueFn(x) / max * 100).toFixed(1)}%;background:${colorFn ? colorFn(x) : "var(--accent2)"}"></i></span></div>`).join("");
}
function renderStats() {
  const st = S.stats;
  $("hSide").textContent = L("stat_side"); $("hParty").textContent = L("stat_party"); $("hSpeakers").textContent = L("stat_speakers");
  [["boxItems", "hItems", "stat_items"], ["boxEventBy", "hEventBy", "stat_event_by"], ["boxEventAgainst", "hEventAgainst", "stat_event_against"]]
    .forEach(([box, h, key]) => { $(box).hidden = !L(key); $(h).textContent = L(key) || ""; });
  const sides = Object.entries(st.by_side || {}).sort((a, b) => b[1] - a[1]);
  const total = sides.reduce((s, [, v]) => s + v, 0) || 1;
  $("bySide").innerHTML = sides.length ? `<div class="stack">${sides.map(([k, v]) => `<span style="width:${v / total * 100}%;background:${SIDE_COLOR[k] || SIDE_COLOR.other}"></span>`).join("")}</div>
    <div class="legend">${sides.map(([k, v]) => `<span><i style="background:${SIDE_COLOR[k] || SIDE_COLOR.other}"></i>${esc(sideName(k))} ${esc(dur(v))}</span>`).join("")}</div>` : `<p class="hint">ยังไม่มีข้อมูล</p>`;
  $("byParty").innerHTML = rows(st.by_party, (x) => x.seconds, (x) => dur(x.seconds), (x) => PALETTE[hash(x.name) % PALETTE.length]);
  $("topSpeakers").innerHTML = rows(st.top_speakers, (x) => x.seconds, (x) => dur(x.seconds), (x) => partyColor(x));
  $("ministers").innerHTML = rows(st.ministers, (x) => x.count, (x) => `${x.count} ช่วง`);
  $("protestBy").innerHTML = rows(st.protest_by, (x) => x.count, (x) => `${x.count} ครั้ง`, () => "var(--accent)");
  $("protestAgainst").innerHTML = rows(st.protest_against, (x) => x.count, (x) => `${x.count} ครั้ง`, () => "var(--accent)");
}
function renderPhrases() {
  const ph = S.stats.phrases || {};
  const sides = Object.keys(ph).filter((k) => ph[k].length);
  if (!sides.length) { $("phraseTabs").innerHTML = ""; $("phrases").innerHTML = `<p class="hint">ยังไม่มีข้อมูล</p>`; return; }
  if (!sides.includes(S.phraseSide)) S.phraseSide = sides[0];
  $("phraseTabs").innerHTML = sides.map((s) => `<button class="${s === S.phraseSide ? "on" : ""}" data-side="${esc(s)}">${esc(sideName(s))}</button>`).join("");
  const list = ph[S.phraseSide], max = list[0].count || 1;
  $("phrases").innerHTML = list.map((w) => `<span class="chip" style="font-size:${(13 + 9 * w.count / max).toFixed(0)}px">${esc(w.phrase)}<small>${w.count}</small></span>`).join("");
}
$("phraseTabs").addEventListener("click", (e) => { const b = e.target.closest("[data-side]"); if (b) { S.phraseSide = b.dataset.side; renderPhrases(); } });

// ---------- การ์ดและตัวกรอง ----------
function cardHTML(c) {
  const kind = {protest: L("event_kind"), chair: "ประธานในที่ประชุม", host: "พิธีกร", break: "พัก / ไม่มีเนื้อหา"}[c.kind];
  return `<div class="card-top"><span class="card-time">${hm(c.t)}–${hm(c.t_end)}</span>
      <span class="card-speaker">${esc(c.speaker || kind || "ไม่ทราบชื่อผู้พูด")}</span>
      ${c.party ? `<span class="badge"><span class="sw" style="background:${partyColor(c)}"></span>${esc(c.party)}</span>` : ""}
      <span class="badge side" style="background:${SIDE_COLOR[c.side] || SIDE_COLOR.other}">${esc(sideName(c.side))}</span>
      ${c.role ? `<span class="badge">${esc(c.role)}</span>` : ""}
      ${c.confidence === "low" ? `<span class="badge">AI ไม่แน่ใจ</span>` : ""}</div>
    ${c.topic ? `<div class="card-topic">${esc(c.topic)}</div>` : ""}
    ${c.summary ? `<div class="card-sum">${esc(c.summary)}</div>` : ""}
    ${c.ministers && c.ministers.length ? `<div class="card-min">${esc(L("items"))}: ${c.ministers.map(esc).join(" · ")}</div>` : ""}
    <button class="watch" data-seek="${esc(c.video_id)}|${c.off}">▶ ดูช่วงนี้ในวิดีโอ</button>`;
}
function fillSelect(id, values, label) {
  const el = $(id), cur = el.value;
  el.innerHTML = `<option value="">${esc(label)}</option>` + values.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("");
  el.value = values.some(([v]) => v === cur) ? cur : "";
}
function renderFilters() {
  const days = [...new Set(S.cards.map((c) => c.day))].sort();
  fillSelect("fDay", days.map((d, i) => [d, `วันที่ ${i + 1} · ${dayLabel(d)}`]), "ทุกวัน");
  fillSelect("fSide", [...new Set(S.cards.map((c) => c.side))].map((s) => [s, sideName(s)]), "ทุกฝ่าย");
  fillSelect("fSpeaker", [...new Set(S.cards.map((c) => c.speaker).filter(Boolean))].sort((a, b) => a.localeCompare(b, "th")).map((s) => [s, s]), "ผู้พูดทุกคน");
  fillSelect("fParty", [...new Set(S.cards.map((c) => c.party).filter(Boolean))].sort((a, b) => a.localeCompare(b, "th")).map((s) => [s, s]), L("parties_all"));
  $("fMinister").hidden = !L("items_filter");
  if (L("items_filter")) fillSelect("fMinister", [...new Set(S.cards.flatMap((c) => c.ministers || []))].sort((a, b) => a.localeCompare(b, "th")).map((s) => [s, s]), L("items_filter"));
}
function filtered() {
  const q = $("q").value.trim().toLowerCase(), d = $("fDay").value, side = $("fSide").value, sp = $("fSpeaker").value, mi = $("fMinister").value, pa = $("fParty").value;
  return S.cards.filter((c) => (!d || c.day === d) && (!side || c.side === side) && (!sp || c.speaker === sp) &&
    (!mi || (c.ministers || []).includes(mi)) && (!pa || c.party === pa) &&
    (!q || [c.speaker, c.party, c.topic, c.summary, c.role, ...(c.ministers || [])].join(" ").toLowerCase().includes(q)));
}
function renderCards() {
  const list = filtered().slice().reverse(); // ล่าสุดอยู่บน
  $("count").textContent = `พบ ${list.length} การ์ด`;
  $("cards").innerHTML = list.slice(0, S.shown).map((c) => `<article class="card">${cardHTML(c)}</article>`).join("") || `<p class="hint">ไม่พบการ์ดที่ตรงกับตัวกรอง</p>`;
  $("more").hidden = list.length <= S.shown;
}
["q", "fDay", "fSide", "fSpeaker", "fParty", "fMinister"].forEach((id) => $(id).addEventListener("input", () => { S.shown = 60; renderCards(); }));
$("clear").onclick = () => { ["q", "fDay", "fSide", "fSpeaker", "fParty", "fMinister"].forEach((id) => { $(id).value = ""; }); renderCards(); };
$("more").onclick = () => { S.shown += 60; renderCards(); };
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-seek]");
  if (!b) return;
  const [vid, off] = b.dataset.seek.split("|");
  seek(vid, +off);
});

// ---------- โหลดข้อมูล ----------
async function refresh() {
  const [profile, status, videos, cards, stats] = await Promise.all(
    ["profile.json", "status.json", "videos.json", "cards.json", "stats.json"].map((n) => getJSON(n).catch(() => null)));
  S.profile = profile || S.profile; S.status = status || {}; S.videos = videos || {};
  $("timeNote").hidden = !S.status.time_approx;
  S.cards = (cards && cards.cards) || []; S.protests = (cards && cards.protests) || []; S.stats = stats || {};
  renderHeader(); renderTiles(); renderTimelines(); renderStats(); renderPhrases(); renderFilters(); renderCards();
  if (!player && window.YT && YT.Player && defaultVideo()) makePlayer(defaultVideo(), 0);
}
refresh().finally(loadYT);
setInterval(refresh, 60000);
