// Race engineer: one driver's race as a log, with the broadcast team radio as recordings.

import { $, esc, el, lapTime, params, context, shell, load, inkOn, responsive, COMPOUND, compoundName } from "./lib.js";
import { lin, INK, label } from "./charts.js";

const ctx = await context();
shell("engineer.html", ctx);
const E = ctx.info.engineer ? await load(`${ctx.dir}/engineer.json`) : null;
if (!E) {
  document.querySelector("main").innerHTML = `<div class="wrap"><p class="quiet" style="margin-top:60px">The engineer's log has not been built for this weekend.</p></div>`;
  throw new Error("no engineer data");
}
const want = (params.get("d") || "").toUpperCase();
const D = E.drivers.find((d) => d.code === want) ?? E.drivers[0];
const ev = E.event, round = ctx.round !== ctx.season.latest ? `&r=${ctx.round}` : "";
const TYRE = { SOFT: "softs", MEDIUM: "mediums", HARD: "hards", INTERMEDIATE: "intermediates", WET: "wets" };

// ---------- header ----------
document.title = `${D.code} · ${ev.name} ${ev.year} · Race engineer · F1 AI`;
$("hero").style.setProperty("--team", D.color);
$("hero").style.setProperty("--on-team", inkOn(D.color));
$("eyebrow").innerHTML = ["Race engineer", `Round ${ev.round}`, `${ev.name} ${ev.year}`].map((s) => `<span>${esc(s)}</span>`).join("");
const [first, ...rest] = D.name.split(" ");
$("title").innerHTML = `${esc(first)}<br><em>${esc(rest.join(" "))}</em>`;
$("who").innerHTML = `<span class="winner__tag t-label">${esc(D.team)}${D.number ? ` · No. ${D.number}` : ""}</span>
  <span class="winner__code t-display">${esc(D.code)}</span>
  <span class="winner__name">${D.pos ? `P${D.grid ?? "–"} to P${D.pos}` : `P${D.grid ?? "–"} to ${esc(D.status || "not classified")}`}</span>
  <span class="winner__meta">${D.pos && D.grid ? (D.grid === D.pos ? "finished where they started" : `${Math.abs(D.grid - D.pos)} place${Math.abs(D.grid - D.pos) === 1 ? "" : "s"} ${D.grid > D.pos ? "gained" : "lost"}`) : ""}</span>`;
$("facts").innerHTML = [
  ["Pit stops", `${D.stops}`, D.stints.map((s) => compoundName(s.compound)).join(" → ")],
  ["Radio broadcast", `${D.radio}`, D.radio ? "messages you can play below" : "none from this car"],
  ["Best lap", D.best_lap ? lapTime(D.best_lap.time) : "–", D.best_lap ? `on lap ${D.best_lap.lap}` : ""],
  ["Points", `${D.points ?? 0}`, `${ev.laps} laps at ${ev.circuit}`],
].map(([k, v, n]) => `<div class="fact"><dt class="t-label">${esc(k)}</dt><dd><div class="v t-num">${esc(v)}</div><div class="n">${esc(n)}</div></dd></div>`).join("");

// ---------- driver picker ----------
$("drivers").innerHTML = E.drivers.map((d) =>
  `<a class="chip${d.code === D.code ? " is-on" : ""}" href="engineer.html?d=${d.code}${round}" style="--team:${d.color}" title="${esc(d.name)} · ${esc(d.team)}">
    <i class="${d.second ? "is-second" : ""}"></i>${d.code}${d.radio ? `<sup>${d.radio}</sup>` : ""}</a>`).join("");
const withRadio = E.drivers.filter((d) => d.radio);
$("radioNote").textContent = withRadio.length
  ? `The small numbers count the radio messages broadcast from each car (${withRadio.length} of ${E.drivers.length} cars in this race). The timing feed carries those as recordings and has nothing from the other cars. The words shown with each one come from speech recognition run by this project, not from the teams or the broadcaster.`
  : "No team radio was broadcast in the timing feed for this race, so the log shows strategy, passes and notices only.";

// ---------- the log ----------
const KIND = {
  start: ["Lights out", "all"], pit: ["Pit stop", "strategy"], flag: ["Safety car", "strategy"], pass: ["Overtake", "track"],
  lost: ["Lost a place", "track"], control: ["Race control", "control"], radio: ["Team radio", "radio"], finish: ["Chequered flag", "all"],
};
const where = (e) => {
  const bits = [];
  if (e.pos) bits.push(`P${e.pos}`);
  if (e.tyre) bits.push(`${TYRE[e.tyre] ?? e.tyre.toLowerCase()}${e.age ? `, ${e.age} lap${e.age === 1 ? "" : "s"} old` : ""}`);
  if (e.ahead && e.gap != null) bits.push(`${e.gap.toFixed(1)} s behind ${e.ahead}`);
  else if (e.pos === 1) bits.push("leading");
  return bits.join(" · ");
};
let lastLap = null;
$("log").innerHTML = D.events.map((e, i) => {
  const [name, group] = KIND[e.kind], lapText = e.kind === "start" ? "Grid" : e.kind === "finish" ? "Flag" : e.after ? "After" : `Lap ${e.lap}`;
  const showLap = lapText !== lastLap;
  lastLap = lapText;
  const ctxLine = e.kind === "start" || e.kind === "finish" ? "" : where(e);
  return `<li class="log__item is-${e.kind}" id="ev-${i}" data-group="${group}">
    <span class="log__lap t-num">${showLap ? lapText : ""}</span>
    <div class="log__card">
      <header><em>${name}</em><b>${esc(e.kind === "radio" ? (e.after ? "After the flag" : e.text ? "" : "Message to or from the car") : e.title)}</b></header>
      ${e.detail ? `<p>${esc(e.detail)}</p>` : ""}
      ${e.kind !== "radio" || e.text == null ? "" : e.text
        ? `<blockquote>${esc(e.text)}</blockquote><small>Automatic transcript. It can be wrong and does not say who is speaking: check it against the recording.</small>`
        : `<small>The speech model could not make this message out. Listen to the recording.</small>`}
      ${e.url ? `<audio controls preload="none" src="${esc(e.url)}"></audio>` : ""}
      ${ctxLine ? `<footer>${esc(ctxLine)}</footer>` : ""}
    </div></li>`;
}).join("");

const groups = [["all", "Everything"], ["radio", `Radio (${D.radio})`], ["strategy", "Strategy"], ["track", "On track"], ["control", "Race control"]]
  .filter(([g]) => g === "all" || D.events.some((e) => KIND[e.kind][1] === g));
$("filters").innerHTML = groups.map(([g, text], i) => `<button type="button" data-group="${g}" aria-pressed="${i === 0}">${text}</button>`).join("");
$("filters").addEventListener("click", (evt) => {
  const b = evt.target.closest("button");
  if (!b) return;
  $("filters").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  document.querySelectorAll(".log__item").forEach((li) => { li.hidden = b.dataset.group !== "all" && li.dataset.group !== b.dataset.group; });
});

// one recording at a time; "play all" runs through them in race order
const clips = [...document.querySelectorAll(".log audio")];
let chain = false;
clips.forEach((a, i) => {
  a.addEventListener("play", () => { clips.forEach((o) => { if (o !== a) o.pause(); }); a.closest(".log__item").classList.add("is-playing"); });
  a.addEventListener("pause", () => a.closest(".log__item").classList.remove("is-playing"));
  a.addEventListener("ended", () => {
    const next = clips[i + 1];
    if (chain && next) { next.closest(".log__item").scrollIntoView({ block: "center", behavior: "smooth" }); next.play().catch(() => {}); } else chain = false;
  });
});
if (clips.length > 1) {
  $("playAll").hidden = false;
  $("playAll").addEventListener("click", () => {
    chain = true;
    clips.forEach((o) => { o.pause(); o.currentTime = 0; });
    clips[0].closest(".log__item").scrollIntoView({ block: "center", behavior: "smooth" });
    clips[0].play().catch(() => {});
  });
}

// ---------- position through the race ----------
const MARK = { pit: ["#ffd23c", "Pit stop"], radio: ["#a26bff", "Radio"], control: ["#ff4d5a", "Race control"] };
$("legend").innerHTML = Object.entries(MARK).filter(([k]) => D.events.some((e) => e.kind === k))
  .map(([, [c, name]]) => `<span class="sw"><i style="background:${c}"></i>${name}</span>`).join("");
const go = (i) => {
  const node = $(`ev-${i}`);
  if (node.hidden) $("filters").querySelector("button").click();
  node.scrollIntoView({ block: "center", behavior: "smooth" });
  node.classList.add("is-flash");
  setTimeout(() => node.classList.remove("is-flash"), 1600);
};
responsive($("racetrace"), (W) => {
  const host = $("racetrace");
  host.innerHTML = "";
  const H = 330, m = { t: 14, r: 16, b: 58, l: 36 }, cars = E.drivers.length, laps = E.laps;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "chart", role: "img", "aria-label": `${D.name}'s position on every lap, with pit stops and radio messages marked` }, host);
  const x = lin(0, laps, m.l, W - m.r), y = lin(1, cars, m.t, H - m.b);
  for (const p of [1, 5, 10, 15, 20].filter((v) => v <= cars)) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(p), y2: y(p), stroke: INK.hair, opacity: 0.6 }, svg);
    label(svg, `P${p}`, { x: m.l - 8, y: y(p) + 4, "text-anchor": "end" });
  }
  for (const f of E.neutral) {
    el("rect", { x: x(f.from - 1), y: m.t, width: x(f.to) - x(f.from - 1), height: H - m.t - m.b, fill: "#ffd23c", opacity: 0.12 }, svg);
    label(svg, f.kind === "RED" ? "RED" : f.kind, { x: (x(f.from - 1) + x(f.to)) / 2, y: m.t + 12, "text-anchor": "middle" });
  }
  let d = "", pen = false;
  D.places.forEach((p, n) => { if (p == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(n).toFixed(1)} ${y(p).toFixed(1)}`; pen = true; });
  el("path", { d, fill: "none", stroke: "#f6f3ea", "stroke-width": 2.5, "stroke-linejoin": "round" }, svg);
  // stints along the bottom, on the same lap axis
  for (const s of D.stints) {
    const x0 = x(s.from - 1) + 1, w = Math.max(2, x(s.to) - x0 - 1);
    el("rect", { x: x0, y: H - m.b + 12, width: w, height: 14, fill: COMPOUND[s.compound] || COMPOUND.UNKNOWN }, svg);
    if (w > 24) label(svg, s.compound[0], { x: x0 + w / 2, y: H - m.b + 23, "text-anchor": "middle", class: "ax ax--on" });
  }
  for (let n = 10; n <= laps; n += 10) label(svg, n, { x: x(n), y: H - 12, "text-anchor": "middle" });
  label(svg, "LAP", { x: m.l, y: H - 12, class: "ax ax--cap" });
  D.events.forEach((e, i) => {
    if (!MARK[e.kind]) return;
    const n = Math.min(laps, Math.max(0, e.lap - (e.kind === "pit" ? 0 : 0.5))), p = D.places[Math.min(laps, Math.round(n))] ?? D.places.findLast((v) => v != null) ?? cars;
    const g = el("g", { transform: `translate(${x(n).toFixed(1)} ${y(p).toFixed(1)})`, style: "cursor:pointer", tabindex: 0, role: "button",
      "aria-label": `${MARK[e.kind][1]}, lap ${e.lap}` }, svg);
    if (e.kind === "pit") el("rect", { x: -6, y: -6, width: 12, height: 12, fill: MARK.pit[0], stroke: "#16161a", "stroke-width": 2, transform: "rotate(45)" }, g);
    else el("circle", { r: e.kind === "radio" ? 6 : 4.5, fill: MARK[e.kind][0], stroke: "#16161a", "stroke-width": 2 }, g);
    g.addEventListener("click", () => go(i));
    g.addEventListener("keydown", (k) => { if (k.key === "Enter" || k.key === " ") { k.preventDefault(); go(i); } });
  });
});
