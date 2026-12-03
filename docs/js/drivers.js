// Drivers page: each team's pair, their season race by race, and the head-to-head.

import { $, esc, context, shell, load, inkOn } from "./lib.js";

const ctx = await context();
shell("drivers.html", ctx);
const D = await load("drivers.json");
if (!D) {
  document.querySelector("main").innerHTML = `<div class="wrap"><p class="quiet" style="margin-top:60px">Driver data has not been built for this snapshot.</p></div>`;
  throw new Error("no driver data");
}
document.title = `${D.year} drivers · F1 AI`;
$("eyebrow").innerHTML = [`${D.year} season`, `${D.rounds.length} races counted`, `${D.teams.length} teams`].map((s) => `<span>${esc(s)}</span>`).join("");
$("legend").innerHTML = [["is-win", "1", "win"], ["is-podium", "3", "podium"], ["is-points", "8", "points"], ["", "14", "no points"], ["is-out", "–", "not classified"]]
  .map(([cls, n, word]) => `<span class="form" style="display:inline-flex"><i class="${cls}">${n}</i> ${word}</span>`).join("") + "<span>One square per race, in order. Select a square to open that race.</span>";

const num = (v, n = 1) => (v == null ? "–" : Number(v).toFixed(n));
const names = Object.fromEntries(D.rounds.map((r) => [r.round, r.name]));

const form = (d) => D.rounds.map((r) => {
  const x = d.results.find((y) => y.round === r.round);
  if (!x) return `<i class="is-out" title="${esc(names[r.round])}: did not take part"></i>`;
  const cls = !x.pos ? "is-out" : x.pos === 1 ? "is-win" : x.pos <= 3 ? "is-podium" : x.points > 0 ? "is-points" : "";
  const what = x.pos ? `P${x.pos} from P${x.grid ?? "–"}, ${x.points} pts` : esc(x.status || "not classified");
  return `<a href="index.html?r=${r.round}" title="${esc(names[r.round])}: ${what}"><i class="${cls}">${x.pos ?? "–"}</i></a>`;
}).join("");

const driver = (d) => `
  <div class="driver">
    <div class="driver__top"><b class="t-display">${esc(d.code)}</b><span>${esc(d.name)}<small>${d.number ? `No. ${d.number} · ` : ""}${d.starts} races</small></span></div>
    <dl class="stats">
      <div><dt>Points</dt><dd>${num(d.points, 0)}</dd></div><div><dt>Wins</dt><dd>${d.wins}</dd></div><div><dt>Podiums</dt><dd>${d.podiums}</dd></div>
      <div><dt>Average grid</dt><dd>${num(d.avg_grid)}</dd></div><div><dt>Average finish</dt><dd>${num(d.avg_finish)}</dd></div>
      <div><dt>Places gained</dt><dd>${d.gained > 0 ? "+" : ""}${num(d.gained, 0)}</dd></div>
    </dl>
    <div class="form">${form(d)}</div>
  </div>`;

const bar = (label, a, b) => {
  const total = a + b || 1;
  return `<div class="h2h__row"><span class="t-label">${label}</span><b>${a}</b><div class="h2h__bar"><i style="width:${(a / total) * 100}%"></i><i style="width:${(b / total) * 100}%"></i></div><b>${b}</b></div>`;
};
const h2h = (t) => {
  const h = t.h2h;
  if (!h) return "";
  const lead = h.pace_gap == null ? "" : h.pace_gap < 0 ? h.a : h.b;
  return `<div class="h2h" aria-label="Head to head: ${esc(h.a)} against ${esc(h.b)}">
    ${bar("Ahead on the grid", h.grid[0], h.grid[1])}
    ${bar("Ahead at the flag", h.race[0], h.race[1])}
    <p class="note" style="margin:0">${h.pace_gap == null ? "No race where both set enough clean laps to compare pace."
      : `Race pace: <b>${esc(lead)}</b> quicker by ${Math.abs(h.pace_gap).toFixed(3)} s a lap (median gap in clean-lap pace over ${h.pace_rounds} races). ${esc(h.a)} is the left side of each bar.`}</p>
  </div>`;
};

$("teams").innerHTML = D.teams.map((t) => {
  const pair = t.h2h ? [t.drivers.find((d) => d.code === t.h2h.a), t.drivers.find((d) => d.code === t.h2h.b)] : t.drivers.slice(0, 2);
  const others = t.drivers.filter((d) => !pair.includes(d));
  return `<article class="team" style="--team:${t.color};--on:${inkOn(t.color)}">
    <header class="team__head"><h3 class="t-display">${esc(t.team)}</h3><b>${num(D.constructors[t.team] ?? t.points, 0)} pts</b></header>
    <div class="team__body">${pair.filter(Boolean).map(driver).join("")}${h2h(t)}
      ${others.length ? `<p class="note" style="grid-column:1/-1;margin:0 0 10px">Also raced: ${others.map((d) => `${esc(d.name)} (${d.starts} race${d.starts === 1 ? "" : "s"}, ${num(d.points, 0)} pts)`).join(", ")}.</p>` : ""}
    </div></article>`;
}).join("");
