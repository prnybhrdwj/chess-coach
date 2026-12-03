// Chess Coach phone app. Data comes from the nightly pipeline (data/*.json).
// Your puzzle answers are saved in this browser. When the app is served by serve.py on your
// own computer they're also saved there. On static hosting (GitHub Pages) they stay on the
// phone; Tracker > Your progress has backup and restore.
import { Chess } from "./vendor/chess.js";

const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const NAMES = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };
const GREEN = "#2f9e44", ORANGE = "#e8590c", GREY = "#868e96", RED = "#e03131";
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const daysBetween = (a, b) => Math.round((Date.UTC(...b.split("-").map((x, i) => +x - (i === 1))) - Date.UTC(...a.split("-").map((x, i) => +x - (i === 1)))) / 86400000);
const parseDate = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d || 1); };
const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");

let stats = null, bank = [], lichess = [], byId = {}, rank = {}, attempts = {}, server = false;

// ---------- storage ----------
async function loadAttempts() {
  if (!location.hostname.endsWith("github.io")) try {
    const r = await fetch("api/attempts", { cache: "no-store" });
    if (r.ok) { server = true; return await r.json(); }
  } catch (e) { /* no server: static hosting */ }
  try { return JSON.parse(localStorage.getItem("coach-attempts") || "{}"); } catch (e) { return {}; }
}
async function saveAttempt(rec) {
  (attempts[rec.id] = attempts[rec.id] || []).push(rec);
  try { localStorage.setItem("coach-attempts", JSON.stringify(attempts)); } catch (e) { /* private mode */ }
  if (server) {
    try { await fetch("api/attempt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(rec) }); }
    catch (e) { /* kept locally */ }
  }
}
function persist() {
  try { localStorage.setItem("coach-attempts", JSON.stringify(attempts)); } catch (e) { /* private mode */ }
}

// ---------- backup and restore (progress lives on the phone when there's no server) ----------
async function backupProgress() {
  const body = JSON.stringify({ app: "chess-coach", version: 1, exported: new Date().toISOString(), attempts }, null, 1);
  const name = `chess-coach-progress-${today()}.json`;
  const file = new File([body], name, { type: "application/json" });
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file], title: "Chess Coach progress" }); return; }
    catch (e) { if (e.name === "AbortError") return; }
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(file);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}
function mergeAttempts(incoming) {
  let added = 0;
  for (const [id, list] of Object.entries(incoming || {})) {
    if (!Array.isArray(list)) continue;
    const mine = (attempts[id] = attempts[id] || []);
    const seen = new Set(mine.map((a) => `${a.date}|${a.ts}|${a.ok}`));
    for (const a of list) {
      if (!a || typeof a.date !== "string" || typeof a.ok !== "boolean") continue;
      const key = `${a.date}|${a.ts}|${a.ok}`;
      if (seen.has(key)) continue;
      seen.add(key);
      mine.push({ ...a, id });
      added++;
      if (server) fetch("api/attempt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...a, id }) }).catch(() => {});
    }
    mine.sort((x, y) => (x.ts || 0) - (y.ts || 0));
  }
  persist();
  return added;
}
function restoreProgress(input) {
  const f = input.files && input.files[0];
  if (!f) return;
  f.text().then((t) => {
    let d;
    try { d = JSON.parse(t); } catch (e) { d = null; }
    const msg = $("#backup-msg");
    input.value = "";
    if (!d || d.app !== "chess-coach" || !d.attempts || typeof d.attempts !== "object") { msg.textContent = "That file isn't a Chess Coach backup."; return; }
    const n = mergeAttempts(d.attempts);
    msg.textContent = n ? `Restored ${n} puzzle ${n === 1 ? "answer" : "answers"}.` : "Nothing new in that backup.";
  });
}

// ---------- daily selection: never "mastered", spaced repeats ----------
const INTERVALS = [1, 3, 7, 14, 30];
function dueIn(hist) {
  if (!hist || !hist.length) return -1;                        // unseen
  const last = hist[hist.length - 1];
  if (!last.ok) return 1;                                      // missed: tomorrow
  let streak = 0;
  for (let i = hist.length - 1; i >= 0 && hist[i].ok; i--) streak++;
  return INTERVALS[Math.min(streak, INTERVALS.length) - 1];
}
function pickDay(n, date = today()) {
  const prior = (id) => (attempts[id] || []).filter((a) => a.date < date);
  const weight = stats.weakMotifs || {};
  const score = (p) => {
    const h = prior(p.id);
    if (!h.length) return [0, rank[p.id] ?? 1e9];              // unseen, newest games first
    const since = daysBetween(h[h.length - 1].date, date), due = dueIn(h);
    if (since >= due) return [1, -(weight[p.motif] || 0) * 10 - (since - due)];
    return [2, -since];                                        // not due yet: least recently seen
  };
  const order = (list) => list.map((p) => [score(p), p]).sort((a, b) => a[0][0] - b[0][0] || a[0][1] - b[0][1]).map((x) => x[1]);
  const def = order(bank.filter((p) => p.side === "defence"));
  let att = order(bank.filter((p) => p.side === "attack"));
  if (stats.level && stats.level.harder && lichess.length) {   // good numbers: add harder puzzles from Lichess
    const [lo, hi] = stats.level.band;
    const fresh = lichess.filter((p) => p.rating >= lo && p.rating <= hi && !prior(p.id).length);
    fresh.sort((a, b) => (weight[b.motif] || 0) - (weight[a.motif] || 0));
    att = [...fresh.slice(0, Math.ceil(n / 3)), ...att];
  }
  const out = [], nDef = Math.ceil(n * 0.6);                    // defence first: it's what loses games
  while (out.length < n && (def.length || att.length)) {
    const wantDef = out.filter((p) => p.side === "defence").length < nDef;
    const src = (wantDef && def.length) || !att.length ? def : att;
    out.push(src.shift());
  }
  return out.map((p) => p.id);
}
function todaysIds() {
  const key = "coach-day";
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved && saved.date === today() && saved.ids.every((id) => byId[id])) return saved.ids;
  } catch (e) { /* ignore */ }
  const ids = pickDay(stats.puzzlesPerDay || 10);
  try { localStorage.setItem(key, JSON.stringify({ date: today(), ids })); } catch (e) { /* ignore */ }
  return ids;
}
const firstTry = (id, date = today()) => { const h = (attempts[id] || []).filter((a) => a.date === date); return h.length ? h[0].ok : null; };

// ---------- board ----------
function sqXY(name, flip) {
  const f = name.charCodeAt(0) - 97, r = +name[1] - 1;
  return flip ? [(7 - f) * 45, r * 45] : [f * 45, (7 - r) * 45];
}
function boardSVG(fen, flip, opts = {}) {
  const rows = fen.split(" ")[0].split("/");
  let s = '<svg viewBox="0 0 360 360" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Chess board">';
  for (let r = 0; r < 8; r++) for (let f = 0; f < 8; f++) {
    const name = String.fromCharCode(97 + f) + (r + 1), [x, y] = sqXY(name, flip);
    s += `<rect data-sq="${name}" x="${x}" y="${y}" width="45" height="45" style="fill:${(f + r) % 2 ? "var(--lt)" : "var(--dk)"}"/>`;
  }
  for (const n of opts.last || []) { const [x, y] = sqXY(n, flip); s += `<rect x="${x}" y="${y}" width="45" height="45" fill="rgba(255,214,10,.42)" pointer-events="none"/>`; }
  if (opts.sel) { const [x, y] = sqXY(opts.sel, flip); s += `<rect x="${x}" y="${y}" width="45" height="45" fill="rgba(20,85,200,.35)" pointer-events="none"/>`; }
  if (opts.check) { const [x, y] = sqXY(opts.check, flip); s += `<circle cx="${x + 22.5}" cy="${y + 22.5}" r="21" fill="rgba(224,49,49,.45)" pointer-events="none"/>`; }
  for (let i = 0; i < 8; i++) {
    const file = String.fromCharCode(97 + (flip ? 7 - i : i)), rank = flip ? i + 1 : 8 - i;
    s += `<text x="${i * 45 + 41}" y="357" font-size="8" text-anchor="end" style="fill:${i % 2 ? "var(--dk)" : "var(--lt)"}" font-family="sans-serif" pointer-events="none">${file}</text>`;
    s += `<text x="2" y="${i * 45 + 10}" font-size="8" style="fill:${i % 2 ? "var(--lt)" : "var(--dk)"}" font-family="sans-serif" pointer-events="none">${rank}</text>`;
  }
  rows.forEach((row, ri) => {
    let fi = 0;
    for (const ch of row) {
      if (/[1-8]/.test(ch)) { fi += +ch; continue; }
      const low = ch.toLowerCase();
      const name = String.fromCharCode(97 + fi) + (8 - ri), [x, y] = sqXY(name, flip);
      s += `<use href="#${ch === low ? "black" : "white"}-${NAMES[low]}" transform="translate(${x},${y})" pointer-events="none"/>`;
      fi++;
    }
  });
  for (const d of opts.dots || []) { const [x, y] = sqXY(d, flip); s += `<circle cx="${x + 22.5}" cy="${y + 22.5}" r="7" fill="rgba(20,85,200,.45)" pointer-events="none"/>`; }
  for (const [a, b, col] of opts.arrows || []) {
    const [x1, y1] = sqXY(a, flip).map((v) => v + 22.5), [x2, y2] = sqXY(b, flip).map((v) => v + 22.5);
    const dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1, ux = dx / L, uy = dy / L, H = 17;
    const tx = x2 - ux * 6, ty = y2 - uy * 6, bx = tx - ux * H, by = ty - uy * H;
    s += `<g opacity=".85" pointer-events="none"><line x1="${x1}" y1="${y1}" x2="${bx}" y2="${by}" stroke="${col}" stroke-width="8" stroke-linecap="round"/><polygon points="${tx},${ty} ${bx - uy * 10},${by + ux * 10} ${bx + uy * 10},${by - ux * 10}" fill="${col}"/></g>`;
  }
  return s + "</svg>";
}
const uciSq = (u) => [u.slice(0, 2), u.slice(2, 4)];
function kingInCheck(game) {
  if (!game.inCheck()) return null;
  const turn = game.turn();
  for (const row of game.board()) for (const c of row) if (c && c.type === "k" && c.color === turn) return c.square;
  return null;
}

// ---------- puzzle ----------
let P = null;   // current puzzle state
function startPuzzle(id, ctx) {
  const p = byId[id];
  const game = new Chess(p.fen);
  P = { p, game, idx: 0, mistakes: 0, hinted: false, done: false, revealed: false, sel: null, msg: "", ctx,
        last: p.pre ? uciSq(p.pre.uci) : [], frame: 0, frames: null, recorded: false };
  if (location.hash !== "#puzzle") location.hash = "puzzle";   // route() renders it
  else { renderPuzzle(); window.scrollTo(0, 0); }
}
function solverColor() { return new Chess(P.p.fen).turn(); }
function expectedMove() { return P.p.solution[P.idx]; }
function tryMove(from, to) {
  const g = P.game;
  const piece = g.get(from);
  let promo;
  if (piece && piece.type === "p" && (to[1] === "8" || to[1] === "1")) {
    const exp = expectedMove() || "";
    promo = exp.slice(0, 4) === from + to && exp.length === 5 ? exp[4] : "q";
  }
  let mv;
  try { mv = g.move({ from, to, promotion: promo }); } catch (e) { mv = null; }
  if (!mv) return;
  const uci = from + to + (promo || "");
  const exp = expectedMove();
  const ok = uci === exp || (P.idx === 0 && (P.p.accept || []).includes(uci)) || (P.p.mateAny && g.isCheckmate());
  if (!ok) {
    g.undo();
    P.mistakes++;
    P.msg = `<span class="bad">Not the move. Try again, or show the answer.</span>`;
    P.sel = null;
    record(false);
    renderPuzzle();
    return;
  }
  P.last = [from, to];
  P.idx++;
  P.sel = null;
  if (P.idx >= P.p.solution.length || g.isGameOver()) return finish(true);
  P.msg = `<span class="good">Good. Keep going.</span>`;
  renderPuzzle();
  setTimeout(() => {
    const reply = expectedMove();
    if (!reply) return finish(true);
    try { P.game.move({ from: reply.slice(0, 2), to: reply.slice(2, 4), promotion: reply[4] }); } catch (e) { return finish(true); }
    P.last = uciSq(reply);
    P.idx++;
    if (P.idx >= P.p.solution.length) return finish(true);
    P.msg = "Your move.";
    renderPuzzle();
  }, 450);
}
function record(ok) {
  if (P.recorded) return;
  P.recorded = true;
  saveAttempt({ id: P.p.id, date: today(), ok, ts: Date.now(), motif: P.p.motif, side: P.p.side });
}
function finish(solved) {
  P.done = true;
  if (solved) record(P.mistakes === 0 && !P.hinted && !P.revealed);
  buildFrames();
  P.frame = 0;
  renderPuzzle();
}
function reveal() { P.revealed = true; record(false); finish(false); }
function buildFrames() {
  const p = P.p, g = new Chess(p.fen), solver = g.turn();
  const solverCol = p.side === "defence" ? ORANGE : GREEN;
  const frames = [{ fen: g.fen(), last: p.pre ? uciSq(p.pre.uci) : [], arrows: [], cap: p.pre ? `After ${p.pre.san}` : "Start" }];
  if (p.solution[0]) frames[0].arrows.push([...uciSq(p.solution[0]), solverCol]);
  for (const u of p.solution) {
    const col = g.turn() === solver ? solverCol : GREY;
    let mv;
    try { mv = g.move({ from: u.slice(0, 2), to: u.slice(2, 4), promotion: u[4] }); } catch (e) { break; }
    frames.push({ fen: g.fen(), last: uciSq(u), arrows: [[...uciSq(u), col]], cap: mv.san });
  }
  P.frames = frames;
}
function legalDots(sq) {
  try { return P.game.moves({ square: sq, verbose: true }).map((m) => m.to); } catch (e) { return []; }
}
function onBoardTap(e) {
  if (!P || P.done) return;
  const t = e.target.closest("[data-sq]");
  if (!t) return;
  const sq = t.dataset.sq, g = P.game, piece = g.get(sq);
  if (P.sel && legalDots(P.sel).includes(sq)) return tryMove(P.sel, sq);
  P.sel = piece && piece.color === g.turn() && g.turn() === solverColor() ? sq : null;
  renderPuzzle();
}
function renderPuzzle() {
  const p = P.p, flip = p.orient === "black", dayIds = P.ctx === "day" ? todaysIds() : null;
  const pos = dayIds ? dayIds.indexOf(p.id) + 1 : null;
  const back = P.ctx === "game" ? "games" : "today";
  const head = `<a class="back" href="#${back}">‹ ${back === "games" ? "Games" : "Today"}</a>
    <p class="small" style="font-weight:600">${pos ? `${pos} of ${dayIds.length} · ` : ""}${p.side === "defence" ? "Defence" : "Attack"}${p.src === "lichess" ? " · Lichess " + p.rating : ""}</p>`;
  if (!P.done) {
    const g = P.game;
    const opts = { last: P.last, sel: P.sel, dots: P.sel ? legalDots(P.sel) : [], check: kingInCheck(g) };
    const youAre = p.side === "defence" && p.src === "own" ? `<p class="small mute" style="margin-top:6px">You're ${solverColor() === "w" ? "White" : "Black"} for this one. Tap a piece, then its square.</p>`
      : `<p class="small mute" style="margin-top:6px">${solverColor() === "w" ? "White" : "Black"} to move. Tap a piece, then its square.</p>`;
    $("#view").innerHTML = `<div class="row">${head}</div>
      <h2 style="font-size:26px;margin-top:6px">${esc(p.prompt)}</h2>${youAre}
      ${P.hinted ? `<p class="small" style="margin-top:6px">Hint: <b>${esc(p.motif)}</b></p>` : ""}
      <div class="board" id="board">${boardSVG(g.fen(), flip, opts)}</div>
      <p class="msg">${P.msg}</p>
      <div class="two" style="margin-top:8px"><button class="btn" id="hint" ${P.hinted ? "disabled" : ""}>Hint</button><button class="btn" id="show">Show answer</button></div>`;
    $("#board").addEventListener("click", onBoardTap);
    $("#hint").onclick = () => { P.hinted = true; renderPuzzle(); };
    $("#show").onclick = reveal;
    return;
  }
  const fr = P.frames[P.frame], ok = firstTry(p.id) === true && P.mistakes === 0 && !P.revealed && !P.hinted;
  const next = nextInDay();
  $("#view").innerHTML = `<div class="row">${head}</div>
    <p style="margin-top:6px"><span class="chip ${ok ? "ok" : "ko"}">${ok ? "Found it" : P.revealed ? "Answer shown" : "Solved, with help"}</span>
      <span class="small mute">&nbsp;${p.side === "defence" ? "Defence" : "Attack"} skill: ${esc(p.motif)}</span></p>
    <h1 style="font-size:34px">${esc(p.motif)}</h1>
    <div class="board">${boardSVG(fr.fen, flip, { last: fr.last, arrows: fr.arrows })}</div>
    <div class="steps"><button class="btn" id="fp" aria-label="Previous step" ${P.frame === 0 ? "disabled" : ""}>◀</button>
      <p>${P.frame === 0 ? esc(fr.cap) : `Step ${P.frame} of ${P.frames.length - 1}: ${esc(fr.cap)}`}</p>
      <button class="btn" id="fn" aria-label="Next step" ${P.frame === P.frames.length - 1 ? "disabled" : ""}>▶</button></div>
    <p style="margin-top:12px">${esc(p.explain)}</p>
    ${p.tip ? `<p class="small mute" style="margin-top:8px">${esc(p.tip)}</p>` : ""}
    <div class="two" style="margin-top:16px">
      ${p.game && p.game.url ? `<a class="btn" href="${esc(p.game.url)}" target="_blank" rel="noopener">Open game</a>` : "<span></span>"}
      ${next ? `<button class="btn pri" id="next">Next puzzle</button>` : `<a class="btn pri" href="#today">Done</a>`}
    </div>`;
  $("#fp").onclick = () => { P.frame--; renderPuzzle(); };
  $("#fn").onclick = () => { P.frame++; renderPuzzle(); };
  if (next) $("#next").onclick = () => startPuzzle(next, "day");
}
function nextInDay() {
  if (P.ctx !== "day") return null;
  return todaysIds().find((id) => firstTry(id) === null && id !== P.p.id) || null;
}

// ---------- screens ----------
function weekLabel(w) {
  const s = parseDate(w.start), e = parseDate(w.end), m = (d) => d.toLocaleDateString("en-GB", { month: "short" });
  return s.getMonth() === e.getMonth() ? `${s.getDate()}–${e.getDate()} ${m(e)}` : `${s.getDate()} ${m(s)}–${e.getDate()} ${m(e)}`;
}
function delta(cur, prev, lowerBetter, fmt) {
  if (cur == null || prev == null) return "";
  const better = lowerBetter ? cur < prev : cur > prev, same = cur === prev;
  return `<p class="tiny ${same ? "mute" : better ? "good" : "bad"}">${same ? "same as" : better ? "better than" : "worse than"} ${fmt(prev)}</p>`;
}
function renderToday() {
  const ids = todaysIds(), w = stats.weeks[0] || {}, pw = stats.weeks[1] || {};
  const states = ids.map((id) => firstTry(id));
  const done = states.filter((s) => s !== null).length;
  const nextId = ids.find((id, i) => states[i] === null);
  const d = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const nDef = ids.filter((id) => byId[id].side === "defence").length;
  $("#view").innerHTML = `<p class="small mute">${d}</p><h1>Today's ${ids.length}</h1>
    <p style="margin-top:8px">${nDef} defence, ${ids.length - nDef} attack. From positions in your own games${stats.level && stats.level.harder ? ", plus harder Lichess puzzles" : ""}.</p>
    <div class="prog" aria-label="${done} of ${ids.length} done">${states.map((s) => `<i class="${s === true ? "ok" : s === false ? "ko" : ""}"></i>`).join("")}</div>
    <div style="margin-top:18px">${nextId ? `<button class="btn pri" id="go">${done ? `Continue: puzzle ${done + 1}` : "Start puzzle 1"}</button>`
      : `<p style="font-weight:600">All ${ids.length} done: ${states.filter((s) => s).length} found first try.</p><button class="btn" id="more" style="margin-top:10px">Practise more</button>`}</div>
    <section class="card"><h2>What's costing you games</h2><p class="small mute" style="margin:2px 0 10px">Tactics opponents used against you, last 4 weeks</p>
      ${(stats.costly || []).map((c) => `<div class="row" style="padding:3px 0"><span>${esc(c.name)}</span><b>${c.count}</b></div>`).join("") || '<p class="mute">Nothing yet.</p>'}</section>
    <div class="grid3">
      <div class="tile"><p class="tiny mute">Spot rate</p><p class="big">${pct(w.spot)}</p>${delta(w.spot, pw.spot, false, pct)}</div>
      <div class="tile"><p class="tiny mute">Allowed / game</p><p class="big">${w.allowedPerGame ?? "–"}</p>${delta(w.allowedPerGame, pw.allowedPerGame, true, (x) => x)}</div>
      <div class="tile"><p class="tiny mute">Punished / game</p><p class="big">${w.punishedPerGame ?? "–"}</p>${delta(w.punishedPerGame, pw.punishedPerGame, true, (x) => x)}</div>
    </div>
    <p class="tiny mute" style="margin-top:8px">This week so far (${w.games || 0} games) vs last week. Games last analysed ${esc(stats.generated.replace("T", " "))}.${server ? "" : " Answers are saved in this browser only."}</p>`;
  if (nextId) $("#go").onclick = () => startPuzzle(nextId, "day");
  else $("#more").onclick = () => {
    const extra = pickDay(5, "9999-12-31").filter((id) => !ids.includes(id));
    if (extra.length) startPuzzle(extra[0], "extra");
  };
}
function renderTracker() {
  const g = stats.goal, r4 = stats.rolling4, weeks = stats.weeks.slice(0, 8), months = stats.months;
  const toGo = g.current != null ? g.rating - g.current : null;
  const daysLeft = daysBetween(today(), g.date);
  const maxA = 1.5;                                             // fixed scale; tiny weeks can't squash the rest
  const puzzleWeek = Object.values(attempts).flat().filter((a) => daysBetween(a.date, today()) < 7);
  const firstTries = {};
  for (const a of puzzleWeek) if (!(a.id + a.date in firstTries)) firstTries[a.id + a.date] = a.ok;
  const ft = Object.values(firstTries);
  $("#view").innerHTML = `<h1>Tracker</h1>
    <section class="card"><div class="row"><h2>Goal: ${g.rating} by ${parseDate(g.date).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}</h2><span class="small mute">${daysLeft} days left</span></div>
      <p style="margin-top:8px">Now <b>${g.current ?? "–"}</b>${toGo != null ? `, ${toGo} to go` : ""}. Last 4 weeks: ${g.pacePerWeek != null ? `${g.pacePerWeek > 0 ? "+" : ""}${g.pacePerWeek} a week` : "–"}.</p>
      ${g.projected != null ? `<p class="small mute" style="margin-top:4px">At that pace: about ${g.projected} by the goal date (a straight line, not a prediction).</p>` : ""}</section>
    <section class="box"><h3>Last 4 weeks</h3><div class="grid3">
      <div><p class="tiny mute">Spot rate</p><p class="big">${pct(r4.spot)}</p><p class="tiny mute">${r4.found} of ${r4.chances}</p></div>
      <div><p class="tiny mute">Allowed / game</p><p class="big">${r4.allowedPerGame ?? "–"}</p></div>
      <div><p class="tiny mute">Punished / game</p><p class="big">${r4.punishedPerGame ?? "–"}</p></div></div>
      <p class="tiny mute" style="margin-top:8px">${r4.games} games. Puzzles this week: ${ft.filter(Boolean).length} of ${ft.length} found first try.</p></section>
    <section class="box"><h3>Monthly</h3><div style="overflow-x:auto"><table><thead><tr><th>Month</th><th>Games</th><th>Spot</th><th>Allowed /g</th><th>Used /g</th></tr></thead><tbody>
      ${months.map((m) => `<tr><td>${parseDate(m.month).toLocaleDateString("en-GB", { month: "short" })}<span class="tiny mute" style="display:block">${m.ratingStart}–${m.ratingEnd}</span></td><td>${m.games}</td><td>${pct(m.spot)}</td><td>${m.allowedPerGame}</td><td>${m.punishedPerGame}</td></tr>`).join("")}
    </tbody></table></div><p class="tiny mute" style="margin-top:6px">Allowed = tactics you gave away; Used = ones your opponent took.</p></section>
    <section class="card"><h3>Tactics allowed per game, by week</h3>
      ${weeks.slice(0, 6).reverse().map((w) => `<div class="bar"><span class="mute">${weekLabel(w)}${w.games < 5 ? ` <span class="tiny">(${w.games}g)</span>` : ""}</span><span><b style="width:${Math.min(100, Math.round(100 * (w.allowedPerGame || 0) / maxA))}%"></b></span><span style="text-align:right;font-weight:600">${w.allowedPerGame}</span></div>`).join("")}
      <p class="tiny mute" style="margin-top:8px">Lower is better. Scale tops out at 1.5.</p></section>
    ${weeks.map((w) => `<section class="box"><div class="row"><h3>${weekLabel(w)}</h3><span class="small mute">${w.W}W ${w.D}D ${w.L}L</span></div>
      <p class="small mute">${w.games} games · rating ${w.ratingStart} → ${w.ratingEnd}</p>
      <div class="grid3"><div><p class="tiny mute">Spot rate</p><p class="big">${pct(w.spot)}</p><p class="tiny mute">${w.found} of ${w.chances}</p></div>
        <div><p class="tiny mute">Allowed / game</p><p class="big">${w.allowedPerGame}</p></div>
        <div><p class="tiny mute">Punished / game</p><p class="big">${w.punishedPerGame}</p></div></div>
      <p class="small" style="margin:10px 0 4px;font-weight:600">Top 3 tactics you allowed</p>
      ${w.top.map((t) => `<div class="row small" style="padding:2px 0"><span>${esc(t.name)}</span><span><b>${t.count}</b> <span class="mute">(${t.punished} punished)</span></span></div>`).join("") || '<p class="small mute">None.</p>'}
      ${w.stalemates ? `<p class="small bad" style="margin-top:6px">${w.stalemates} won ${w.stalemates > 1 ? "games" : "game"} drawn by stalemate.</p>` : ""}</section>`).join("")}
    <section class="box"><h3>Your progress</h3>
      <p class="small mute">${Object.values(attempts).flat().length} puzzle answers, saved ${server ? "on your computer and this phone" : "on this phone only"}.${server ? "" : " Back up now and then, so a new phone or cleared browser data doesn't wipe your history."}</p>
      <div class="grid2" style="margin-top:10px"><button class="btn" id="backup">Back up</button><label class="btn" for="restore">Restore</label></div>
      <input type="file" id="restore" accept="application/json,.json" hidden>
      <p class="small" id="backup-msg" style="margin-top:8px" aria-live="polite"></p></section>`;
  $("#backup").onclick = backupProgress;
  $("#restore").onchange = (e) => restoreProgress(e.target);
}
function renderGames() {
  $("#view").innerHTML = `<h1>Games</h1><p class="mute" style="margin-top:6px">Every rated rapid game, newest first. Tap one to see its moments.</p>
    <div class="list" style="margin-top:12px"><div class="tiny mute" style="display:grid;grid-template-columns:28px minmax(0,1fr) 54px 70px;gap:8px;padding-bottom:6px;border-bottom:1px solid var(--line)"><span></span><span>Game</span><span style="text-align:right">Spot</span><span style="text-align:right">Allowed</span></div>
    ${stats.games.map((g, i) => `<a href="#game-${i}"><span class="res ${g.res}">${g.res}</span>
      <span><span class="ell" style="font-weight:600">vs ${esc(g.opp)}</span><span class="tiny mute">${esc(g.when)} · ${g.color} · ${g.oppRating ?? ""}</span></span>
      <span style="text-align:right;font-weight:600">${g.chances ? `${g.found}/${g.chances}` : "–"}</span>
      <span style="text-align:right"><b>${g.allowed}</b>${g.allowed ? `<span class="tiny mute" style="display:block">${g.punished} used</span>` : ""}</span></a>`).join("")}</div>
    <p class="tiny mute" style="margin-top:10px">Spot = tactics found out of chances (– when there were none). Allowed = tactics you handed your opponent, and how many they used.</p>`;
}
function renderGame(i) {
  const g = stats.games[i];
  if (!g) return renderGames();
  const label = { spot_missed: "Missed tactic", spot_found: "Found tactic", guard_allowed: "Allowed tactic" };
  $("#view").innerHTML = `<a class="back" href="#games">‹ Games</a><h1 style="font-size:32px">vs ${esc(g.opp)}</h1>
    <p class="mute">${esc(g.when)} · ${g.res === "W" ? "Won" : g.res === "L" ? "Lost" : "Drawn"} as ${g.color} · Spot ${g.chances ? `${g.found}/${g.chances}` : "–"} · Allowed ${g.allowed}</p>
    <p style="margin-top:8px"><a href="${esc(g.url)}" target="_blank" rel="noopener">Open on Chess.com</a></p>
    <div style="margin-top:10px">${g.moments.length ? g.moments.map((m) => `<div class="moment"><div><p style="font-weight:600">${esc(m.move)} · ${esc(m.motif)}</p><p class="small mute">${label[m.type]}</p></div>
      ${byId[m.id] ? `<button class="btn" data-id="${esc(m.id)}">Practise</button>` : ""}</div>`).join("") : '<p class="mute">No tactical moments in this game.</p>'}</div>`;
  $("#view").querySelectorAll("[data-id]").forEach((b) => (b.onclick = () => startPuzzle(b.dataset.id, "game")));
}

function route() {
  const h = location.hash.slice(1) || "today";
  document.querySelectorAll("nav.tabs a").forEach((a) => a.classList.toggle("on", h.startsWith(a.dataset.tab) || (h.startsWith("game-") && a.dataset.tab === "games")));
  if (h === "puzzle" && P) renderPuzzle();
  else if (h === "tracker") renderTracker();
  else if (h === "games") renderGames();
  else if (h.startsWith("game-")) renderGame(+h.slice(5));
  else renderToday();
  window.scrollTo(0, 0);
}

(async () => {
  try {
    const [s, b] = await Promise.all([fetch("data/stats.json", { cache: "no-store" }), fetch("data/bank.json", { cache: "no-store" })]);
    stats = await s.json();
    bank = await b.json();
    try { lichess = await (await fetch("data/lichess.json", { cache: "no-store" })).json(); } catch (e) { lichess = []; }
  } catch (e) {
    $("#view").innerHTML = `<h1>No data yet</h1><p style="margin-top:8px">Run <code>bash run.sh</code> (or the nightly GitHub workflow) first.</p>`;
    return;
  }
  for (const p of [...bank, ...lichess]) byId[p.id] = p;
  bank.forEach((p, i) => (rank[p.id] = i));
  attempts = await loadAttempts();
  window.addEventListener("hashchange", route);
  route();
})();
