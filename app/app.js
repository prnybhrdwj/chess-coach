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

// ---------- dates ----------
const pad2 = (n) => String(n).padStart(2, "0");
const dayKey = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const addDays = (key, n) => { const d = parseDate(key); d.setDate(d.getDate() + n); return dayKey(d); };
const gameDay = (p) => (p.game && p.game.ts ? dayKey(new Date(p.game.ts * 1000)) : null);
const gameAge = (p, date = today()) => (p.src === "own" && gameDay(p) ? daysBetween(gameDay(p), date) : null);
const hashStr = (str) => { let h = 2166136261; for (let i = 0; i < str.length; i++) h = Math.imul(h ^ str.charCodeAt(i), 16777619); return h >>> 0; };

// Attempt modes: "train" (the daily set), "extra" (more practice), "game" (Practise from Games),
// "review" (looking back at last night's games). Old answers have no mode and count as "train".
const isTrain = (a) => !a.mode || a.mode === "train";
const isPractice = (a) => !a.mode || a.mode === "train" || a.mode === "extra";
const srHist = (id) => (attempts[id] || []).filter((a) => a.mode !== "review");

// ---------- daily selection: never "mastered", spaced repeats ----------
const INTERVALS = [3, 7, 14, 30];   // days until a solved puzzle returns; a miss returns tomorrow
function dueIn(hist) {
  if (!hist || !hist.length) return -1;                        // unseen
  const last = hist[hist.length - 1];
  if (!last.ok) return 1;                                      // missed: tomorrow
  let streak = 0;
  for (let i = hist.length - 1; i >= 0 && hist[i].ok; i--) streak++;
  return INTERVALS[Math.min(streak, INTERVALS.length) - 1];
}
const weightOf = (p) => ((p.src === "lichess" ? stats.weakLichess : stats.weakMotifs) || {})[p.motif] || 0;
// Order a pool: repeats that are due (weakest tactics first), then unseen (weakest first), then the rest.
function ordered(list, date) {
  const key = (p) => {
    const h = srHist(p.id).filter((a) => a.date < date);
    if (!h.length) return [1, -weightOf(p), p.src === "own" ? rank[p.id] ?? 1e9 : hashStr(p.id)];
    const since = daysBetween(h[h.length - 1].date, date), due = dueIn(h);
    if (since >= due) return [0, -weightOf(p) * 10 - (since - due), 0];
    return [2, -since, 0];
  };
  return list.map((p) => [key(p), p]).sort((a, b) => a[0][0] - b[0][0] || a[0][1] - b[0][1] || a[0][2] - b[0][2]).map((x) => x[1]);
}
const inBand = (p) => { const b = stats.level && stats.level.band; return !b || (p.rating >= b[0] && p.rating <= b[1]); };
const isDue = (p, date) => {
  const h = srHist(p.id).filter((a) => a.date < date);
  return h.length > 0 && daysBetween(h[h.length - 1].date, date) >= dueIn(h);
};
const maxRepeats = (n) => Math.round(n * 0.4);   // at most 4 of 10: the rest is always new
function pickDay(n, date = today()) {
  const cool = stats.coolOffDays ?? 7;
  const seen = (p) => srHist(p.id).some((a) => a.date < date);
  // Your own games only once they've had time to fade from memory; Lichess puzzles near your level.
  const own = bank.filter((p) => seen(p) || (gameAge(p, date) ?? 99) >= cool);
  const li = lichess.filter((p) => inBand(p) || seen(p));
  const nLi = Math.min(n, li.length ? stats.lichessPerDay ?? 4 : 0);
  const nOwn = n - nLi, nDef = Math.ceil(nOwn * 0.6);         // defence first: it's what loses games
  const out = [], perMotif = {};
  const take = (list, k, cap = 3) => {
    for (const p of list) {
      if (k <= 0) break;
      if (out.includes(p) || (perMotif[p.motif] || 0) >= cap) continue;
      out.push(p);
      perMotif[p.motif] = (perMotif[p.motif] || 0) + 1;
      k--;
    }
    return k;
  };
  const ownOrd = ordered(own, date), liOrd = ordered(li, date);
  take(ordered([...own, ...li].filter((p) => isDue(p, date)), date), maxRepeats(n));   // repeats first, capped
  const ownNew = ownOrd.filter((p) => !seen(p)), liNew = liOrd.filter((p) => !seen(p));
  const have = (src) => out.filter((p) => (p.src === "lichess") === (src === "lichess")).length;
  const defHave = out.filter((p) => p.src !== "lichess" && p.side === "defence").length;
  take(ownNew.filter((p) => p.side === "defence"), Math.max(0, nDef - defHave));
  take(ownNew.filter((p) => p.side === "attack"), Math.max(0, nOwn - have("own")));
  take(ownNew, Math.max(0, nOwn - have("own")));           // either side if one ran short
  take(liNew, Math.max(0, n - out.length - Math.max(0, nOwn - have("own"))));
  take([...ownNew, ...liNew], n - out.length);
  take([...ownOrd, ...liOrd], n - out.length, 99);      // relax the cap; allow more repeats
  take(ordered(bank, date), n - out.length, 99);                // last resort: recent games
  // Mix them: a Lichess puzzle every third slot.
  const o = out.filter((p) => p.src !== "lichess"), l = out.filter((p) => p.src === "lichess"), mixed = [];
  for (let i = 0; o.length || l.length; i++) mixed.push(((i % 3 === 1 && l.length) || !o.length ? l : o).shift());
  return mixed.map((p) => p.id);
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
const firstTry = (id, date = today()) => { const h = (attempts[id] || []).filter((a) => a.date === date && a.mode !== "review"); return h.length ? h[0].ok : null; };

// Extra practice on one tactic ("Train 5 more"), kept for the day.
function pickExtra(motif, k = 5) {
  const t = today(), dayIds = todaysIds(), alias = (stats.lichessAlias || {})[motif] || motif;
  const cool = stats.coolOffDays ?? 7;
  const fits = (p) => !dayIds.includes(p.id) && firstTry(p.id) === null;
  const own = bank.filter((p) => fits(p) && p.motif === motif && (srHist(p.id).length || (gameAge(p) ?? 99) >= cool));
  const li = lichess.filter((p) => fits(p) && inBand(p) && (p.motif === motif || p.motif === alias));
  const ids = [...ordered(own, t), ...ordered(li, t)].slice(0, k).map((p) => p.id);
  try { localStorage.setItem("coach-extra", JSON.stringify({ date: t, motif, ids })); } catch (e) { /* ignore */ }
  return ids;
}
function extraIds() {
  try { const e = JSON.parse(localStorage.getItem("coach-extra") || "null"); return e && e.date === today() ? e : null; } catch (e) { return null; }
}

// ---------- streak: a day counts when all of the day's training puzzles get a real try ----------
function streakInfo() {
  const goal = stats.puzzlesPerDay || 10, t = today(), by = {};
  for (const [id, list] of Object.entries(attempts)) for (const a of list) {
    if (!isTrain(a) || a.tried === false) continue;
    (by[a.date] = by[a.date] || new Set()).add(id);
  }
  const count = (d) => (by[d] ? by[d].size : 0);
  const days = Object.keys(by).sort(), status = {};
  let current = 0, best = 0, freezes = 0;
  const earn = () => { if (current % 7 === 0) freezes = Math.min(2, freezes + 1); };
  if (days.length) {
    for (let d = days[0]; d < t; d = addDays(d, 1)) {
      if (count(d) >= goal) { current++; status[d] = "done"; earn(); }
      else if (current > 0 && freezes > 0) { freezes--; status[d] = "frozen"; }
      else { current = 0; status[d] = "missed"; }
      best = Math.max(best, current);
    }
  }
  const doneToday = count(t) >= goal;
  if (doneToday) { current++; status[t] = "done"; earn(); best = Math.max(best, current); }
  return { current, best, freezes, goal, todayCount: count(t), doneToday, status, count };
}
function weekStrip(st) {
  const t = parseDate(today()), monday = addDays(today(), -((t.getDay() + 6) % 7));
  return `<div class="week" aria-label="This week">${["M", "T", "W", "T", "F", "S", "S"].map((n, i) => {
    const d = addDays(monday, i), s = st.status[d];
    const cls = s === "done" ? "done" : s === "frozen" ? "frozen" : d === today() ? "today" : d > today() ? "future" : "";
    const label = s === "done" ? "✓" : s === "frozen" ? "❄" : "";
    return `<span><i class="${cls}" aria-label="${d}: ${s || (d === today() ? "today" : d > today() ? "upcoming" : "no streak")}">${label}</i>${n}</span>`;
  }).join("")}</div>`;
}

// ---------- review: walk through the moments from your latest games ----------
function reviewed() { try { return JSON.parse(localStorage.getItem("coach-reviewed") || "{}"); } catch (e) { return {}; } }
function reviewGames() {
  const done = reviewed(), now = Date.now() / 1000;
  return (stats.games || []).filter((g) => g.ts && now - g.ts <= 48 * 3600 && !done[g.url]).sort((a, b) => a.ts - b.ts);
}
// At most REVIEW_MAX moments, so a review stays short: tactics your opponent actually used first,
// then chances you missed, then tactics you allowed that went unpunished. Shown in game order.
const REVIEW_MAX = 8;
function reviewAll(games) {
  const items = [];
  for (const g of games) for (const m of g.moments) if (m.type !== "spot_found" && byId[m.id]) items.push({ g, m, p: byId[m.id] });
  return items;
}
function reviewItems(games) {
  const prio = (it) => (it.m.type === "guard_allowed" && it.m.used ? 2 : it.m.type === "spot_missed" ? 1 : 0);
  return reviewAll(games).sort((a, b) => prio(b) - prio(a) || b.g.ts - a.g.ts).slice(0, REVIEW_MAX)
    .sort((a, b) => a.g.ts - b.g.ts || (a.m.ply || 0) - (b.m.ply || 0));
}
function markReviewed(games) {
  const done = reviewed();
  for (const g of games) done[g.url] = today();
  try { localStorage.setItem("coach-reviewed", JSON.stringify(done)); } catch (e) { /* ignore */ }
}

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
// ctx: "day" (today's set), "extra" (more practice), "game" (from the Games tab), "review" (try a review moment)
const MODE = { day: "train", extra: "extra", game: "game", review: "review" };
const personal = (ctx) => ctx === "game" || ctx === "review";
let P = null;   // current puzzle state
function startPuzzle(id, ctx) {
  const p = byId[id];
  const game = new Chess(p.fen);
  // Training shows every position from the side to move, like any puzzle; review keeps your own side.
  const flip = personal(ctx) ? p.orient === "black" : game.turn() === "b";
  P = { p, game, idx: 0, mistakes: 0, hinted: false, done: false, revealed: false, tried: false, sel: null, msg: "", ctx, flip,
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
  P.tried = true;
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
  const p = P.p;
  saveAttempt({ id: p.id, date: today(), ok, ts: Date.now(), motif: p.motif, side: p.side, src: p.src,
                mode: MODE[P.ctx] || "train", tried: P.tried, age: gameAge(p) });
}
function finish(solved) {
  P.done = true;
  if (solved) record(P.mistakes === 0 && !P.hinted && !P.revealed);
  P.frames = framesFor(P.p, false);
  P.frame = 0;
  renderPuzzle();
}
function reveal() { P.revealed = true; record(false); finish(false); }
// Board frames for the answer: the start, then each move of the line with an arrow.
// In review, the first frame also shows the move you played in the game (red).
function framesFor(p, review) {
  const g = new Chess(p.fen), solver = g.turn();
  const solverCol = p.side === "defence" ? ORANGE : GREEN;
  const start = { fen: g.fen(), last: p.pre ? uciSq(p.pre.uci) : [], arrows: [], cap: p.pre ? `After ${p.pre.san}` : "Start" };
  if (review && p.side === "defence" && p.pre) { start.arrows.push([...uciSq(p.pre.uci), RED]); start.cap = `You played ${p.pre.san}`; }
  else if (p.solution[0]) start.arrows.push([...uciSq(p.solution[0]), solverCol]);
  const frames = [start];
  for (const u of p.solution) {
    const col = g.turn() === solver ? solverCol : GREY;
    let mv;
    try { mv = g.move({ from: u.slice(0, 2), to: u.slice(2, 4), promotion: u[4] }); } catch (e) { break; }
    frames.push({ fen: g.fen(), last: uciSq(u), arrows: [[...uciSq(u), col]], cap: mv.san });
  }
  return frames;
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
function origin(p) {
  if (p.src === "lichess") return `Lichess puzzle, rated ${p.rating}.`;
  const age = gameAge(p);
  if (!p.game || age == null) return "";
  return `From your game vs ${esc(p.game.opp)}, ${age === 0 ? "today" : age === 1 ? "yesterday" : `${age} days ago`}.`;
}
function stepper(frames, i, flip) {
  const fr = frames[i];
  return `<div class="board">${boardSVG(fr.fen, flip, { last: fr.last, arrows: fr.arrows })}</div>
    <div class="steps"><button class="btn" id="fp" aria-label="Previous step" ${i === 0 ? "disabled" : ""}>◀</button>
      <p>${i === 0 ? esc(fr.cap) : `Step ${i} of ${frames.length - 1}: ${esc(fr.cap)}`}</p>
      <button class="btn" id="fn" aria-label="Next step" ${i === frames.length - 1 ? "disabled" : ""}>▶</button></div>`;
}
function renderPuzzle() {
  const p = P.p, flip = P.flip, ctx = P.ctx;
  const dayIds = ctx === "day" ? todaysIds() : ctx === "extra" && extraIds() ? extraIds().ids : null;
  const pos = dayIds && dayIds.includes(p.id) ? dayIds.indexOf(p.id) + 1 : null;
  const back = ctx === "game" ? ["games", "Games"] : ctx === "review" ? ["review", "Review"] : ctx === "extra" && daySummaryReady() ? ["summary", "Summary"] : ["today", "Today"];
  const label = ctx === "day" ? "Train" : ctx === "extra" ? "More practice" : ctx === "review" ? "Review" : p.side === "defence" ? "Defence" : "Attack";
  const head = `<a class="back" href="#${back[0]}">‹ ${back[1]}</a>
    <p class="small" style="font-weight:600">${pos ? `${pos} of ${dayIds.length} · ` : ""}${label}</p>`;
  if (!P.done) {
    const g = P.game, side = solverColor() === "w" ? "White" : "Black";
    const opts = { last: P.last, sel: P.sel, dots: P.sel ? legalDots(P.sel) : [], check: kingInCheck(g) };
    const prompt = personal(ctx) ? p.prompt : p.trainPrompt || p.prompt;
    const how = personal(ctx) && p.side === "defence" && p.src === "own" ? `You're ${side} for this one.` : `${side} to move.`;
    $("#view").innerHTML = `<div class="row">${head}</div>
      <h2 style="font-size:26px;margin-top:6px">${esc(prompt)}</h2><p class="small mute" style="margin-top:6px">${how} Tap a piece, then its square.</p>
      ${P.hinted ? `<p class="small" style="margin-top:6px">Hint: <b>${esc(p.motif)}</b></p>` : ""}
      <div class="board" id="board">${boardSVG(g.fen(), flip, opts)}</div>
      <p class="msg">${P.msg}</p>
      <div class="two" style="margin-top:8px"><button class="btn" id="hint" ${P.hinted ? "disabled" : ""}>Hint</button><button class="btn" id="show">Show answer</button></div>
      ${ctx === "day" && !P.tried ? `<p class="tiny mute" style="margin-top:8px">Make a move before showing the answer, so this puzzle counts toward your streak.</p>` : ""}`;
    $("#board").addEventListener("click", onBoardTap);
    $("#hint").onclick = () => { P.hinted = true; renderPuzzle(); };
    $("#show").onclick = reveal;
    return;
  }
  const ok = firstTry(p.id) === true && P.mistakes === 0 && !P.revealed && !P.hinted;
  const next = ctx === "day" ? nextInDay() : ctx === "extra" ? nextInExtra() : null;
  const after = ctx === "day" && !next ? `<a class="btn pri" href="#summary">See today's summary</a>`
    : next ? `<button class="btn pri" id="next">Next puzzle</button>`
    : ctx === "review" ? `<a class="btn pri" href="#review">Back to review</a>`
    : ctx === "extra" ? `<a class="btn pri" href="#summary">Back to summary</a>`
    : `<a class="btn pri" href="#${back[0]}">Done</a>`;
  $("#view").innerHTML = `<div class="row">${head}</div>
    <p style="margin-top:6px"><span class="chip ${ok ? "ok" : "ko"}">${ok ? "Found it" : P.revealed ? "Answer shown" : "Solved, with help"}</span>
      <span class="small mute">&nbsp;${p.side === "defence" ? "Defence" : "Attack"} skill: ${esc(p.motif)}</span></p>
    <h1 style="font-size:34px">${esc(p.motif)}</h1>
    ${stepper(P.frames, P.frame, flip)}
    <p style="margin-top:12px">${esc(p.explain)}</p>
    ${p.tip ? `<p class="small mute" style="margin-top:8px">${esc(p.tip)}</p>` : ""}
    ${personal(ctx) ? "" : `<p class="small mute" style="margin-top:8px">${origin(p)}</p>`}
    <div class="two" style="margin-top:16px">
      ${p.game && p.game.url ? `<a class="btn" href="${esc(p.game.url)}" target="_blank" rel="noopener">${p.src === "lichess" ? "Open on Lichess" : "Open game"}</a>` : "<span></span>"}
      ${after}
    </div>`;
  $("#fp").onclick = () => { P.frame--; renderPuzzle(); };
  $("#fn").onclick = () => { P.frame++; renderPuzzle(); };
  if (next) $("#next").onclick = () => startPuzzle(next, ctx);
}
function nextInDay() { return todaysIds().find((id) => firstTry(id) === null && id !== P.p.id) || null; }
function nextInExtra() { const e = extraIds(); return e ? e.ids.find((id) => firstTry(id) === null && id !== P.p.id) || null : null; }
const daySummaryReady = () => todaysIds().every((id) => firstTry(id) !== null);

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
// first answer per puzzle per day, oldest first
function firstTries(filter) {
  const out = [];
  for (const [id, list] of Object.entries(attempts)) {
    const dates = new Set();
    for (const a of list) {
      if (!filter(a) || dates.has(a.date)) continue;
      dates.add(a.date);
      out.push({ ...a, id });
    }
  }
  return out.sort((a, b) => (a.ts || 0) - (b.ts || 0));
}
// Skill score: first-try rate over your last 25 practice tries of a tactic (optionally only before a date).
function skillScore(motif, before) {
  const list = firstTries(isPractice).filter((a) => a.motif === motif && (!before || a.date < before)).slice(-25);
  return { n: list.length, rate: list.length ? list.filter((a) => a.ok).length / list.length : null };
}
const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;
function streakLine(st) {
  if (st.doneToday) {
    if (st.current === 1 && st.best > 1) return `🔥 Day 1 of a new streak. Your best is ${st.best}.`;
    return `🔥 ${plural(st.current, "day")} in a row${[7, 30, 100, 365].includes(st.current) ? ". Milestone!" : "."}`;
  }
  return "";
}
function renderToday() {
  const ids = todaysIds(), st = streakInfo(), w = stats.weeks[0] || {}, pw = stats.weeks[1] || {};
  const states = ids.map((id) => firstTry(id));
  const done = states.filter((s) => s !== null).length, found = states.filter((s) => s).length;
  const nextId = ids.find((id, i) => states[i] === null);
  const d = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const rg = reviewGames(), items = reviewItems(rg);
  const nLi = ids.filter((id) => byId[id].src === "lichess").length;
  const focus = [...new Set(ids.map((id) => byId[id].motif))].sort((a, b) => weightOf(byId[ids.find((i) => byId[i].motif === b)]) - weightOf(byId[ids.find((i) => byId[i].motif === a)])).slice(0, 2);
  const train = nextId
    ? `<section class="card"><div class="row"><h2>Train</h2><span class="small mute">${done} of ${ids.length}</span></div>
        <p class="small mute" style="margin-top:4px">Focus: ${focus.map(esc).join(", ")}. ${ids.length - nLi} from your games (a week or more old)${nLi ? `, ${nLi} from Lichess` : ""}.</p>
        <div class="prog" aria-label="${done} of ${ids.length} done">${states.map((s) => `<i class="${s === true ? "ok" : s === false ? "ko" : ""}"></i>`).join("")}</div>
        <button class="btn pri" id="go" style="margin-top:14px">${done ? `Continue: puzzle ${done + 1}` : "Start"}</button>
        <p class="tiny mute" style="margin-top:8px">${st.doneToday ? streakLine(st) : `Finish all ${ids.length} to ${st.current ? `make it ${st.current + 1} days in a row` : "start a streak"}.`}</p></section>`
    : `<section class="card"><div class="row"><h2>Done for today</h2><span class="small mute">${found} of ${ids.length} first try</span></div>
        <div class="prog">${states.map((s) => `<i class="${s ? "ok" : "ko"}"></i>`).join("")}</div>
        <p class="small" style="margin-top:10px">${streakLine(st) || `${st.todayCount} of ${st.goal} counted toward your streak (answers shown before a try don't count).`}</p>
        <a class="btn pri" href="#summary" style="margin-top:12px">See today's summary</a></section>`;
  const review = rg.length
    ? `<a class="card link" href="#review"><div class="row"><h3>Review your latest games</h3><span class="chev" aria-hidden="true">›</span></div>
        <p class="small mute" style="margin-top:2px">${plural(rg.length, "new game")} · ${items.length ? `${plural(items.length, items.length < reviewAll(rg).length ? "key moment" : "moment")} to look at` : "nothing missed or allowed"}</p></a>`
    : "";
  $("#view").innerHTML = `<p class="small mute">${d}</p>
    <div class="row" style="align-items:center"><h1>Today</h1><span class="streak${st.current ? "" : " zero"}" aria-label="${plural(st.current, "day")} in a row">🔥 ${st.current}</span></div>
    ${weekStrip(st)}
    ${review}${train}
    <section class="box"><h3>What's costing you games</h3><p class="small mute" style="margin:2px 0 10px">Tactics opponents used against you, last 4 weeks</p>
      ${(stats.costly || []).map((c) => `<div class="row" style="padding:3px 0"><span>${esc(c.name)}</span><b>${c.count}</b></div>`).join("") || '<p class="mute">Nothing yet.</p>'}</section>
    <div class="grid3">
      <div class="tile"><p class="tiny mute">Spot rate</p><p class="big">${pct(w.spot)}</p>${delta(w.spot, pw.spot, false, pct)}</div>
      <div class="tile"><p class="tiny mute">Allowed / game</p><p class="big">${w.allowedPerGame ?? "–"}</p>${delta(w.allowedPerGame, pw.allowedPerGame, true, (x) => x)}</div>
      <div class="tile"><p class="tiny mute">Punished / game</p><p class="big">${w.punishedPerGame ?? "–"}</p>${delta(w.punishedPerGame, pw.punishedPerGame, true, (x) => x)}</div>
    </div>
    <p class="tiny mute" style="margin-top:8px">This week so far (${w.games || 0} games) vs last week. Games last analysed ${esc(stats.generated.replace("T", " "))}.${server ? "" : " Answers are saved in this browser only."}</p>`;
  if (nextId) $("#go").onclick = () => startPuzzle(nextId, "day");
}

function renderSummary() {
  const ids = todaysIds(), t = today(), st = streakInfo();
  if (!daySummaryReady()) { location.hash = "today"; return; }
  const res = ids.map((id) => ({ id, p: byId[id], ok: firstTry(id) === true }));
  const found = res.filter((r) => r.ok).length;
  const prev = firstTries(isTrain).filter((a) => a.date < t && daysBetween(a.date, t) <= 7);
  const avg = prev.length >= 5 ? prev.filter((a) => a.ok).length / prev.length : null;
  const motifs = [...new Set(res.map((r) => r.p.motif))];
  const rows = motifs.map((m) => {
    const mine = res.filter((r) => r.p.motif === m), before = skillScore(m, t), after = skillScore(m);
    return { m, got: mine.filter((r) => r.ok).length, of: mine.length, before, after };
  }).sort((a, b) => a.got / a.of - b.got / b.of || b.of - a.of);
  const missed = res.filter((r) => !r.ok), missCount = {};
  for (const r of missed) missCount[r.p.motif] = (missCount[r.p.motif] || 0) + 1;
  const worst = Object.entries(missCount).sort((a, b) => b[1] - a[1])[0];
  const lesson = worst ? missed.find((r) => r.p.motif === worst[0]).p : null;
  const r4 = stats.rolling4 || {}, tg = stats.targets || {};
  const rg = reviewGames(), items = reviewItems(rg), ex = extraIds();
  const weakest = Object.keys(stats.weakMotifs || {})[0];
  const exLeft = ex ? ex.ids.filter((id) => firstTry(id) === null) : [];
  const tm = addDays(t, 1);
  const due = [...bank, ...lichess].filter((p) => isDue(p, tm)).length;
  const repeats = Math.min(due, maxRepeats(ids.length));
  const skillRow = (r) => {
    const a = r.after, b = r.before;
    const trend = a.n < 5 ? `<span class="mute">${plural(a.n, "try", "tries")} so far; a score shows from 5</span>`
      : `${pct(a.rate)} over your last ${a.n}${b.n >= 5 && b.rate != null ? ` <span class="${a.rate > b.rate ? "good" : a.rate < b.rate ? "bad" : "mute"}">(${a.rate >= b.rate ? "+" : ""}${Math.round((a.rate - b.rate) * 100)})</span>` : ""}`;
    return `<div class="skill"><span><b>${esc(r.m)}</b><span class="tiny mute" style="display:block">${trend}</span></span><span class="score ${r.got === r.of ? "good" : r.got ? "" : "bad"}">${r.got}/${r.of}</span></div>`;
  };
  $("#view").innerHTML = `<a class="back" href="#today">‹ Today</a>
    <p class="small mute">Today's training</p><h1>${found} of ${ids.length} first try</h1>
    <p style="margin-top:6px">${avg == null ? "Your 7-day average appears after a few days of training." : `Your 7-day average is ${pct(avg)}. ${found / ids.length > avg + 0.05 ? "Better than usual." : found / ids.length < avg - 0.05 ? "A harder day than usual." : "About your usual."}`}</p>
    <p class="small" style="margin-top:8px">${streakLine(st) || `${st.todayCount} of ${st.goal} counted toward your streak. Answers shown before a try don't count.`}</p>
    <section class="box"><h3>Skills you trained</h3><p class="tiny mute" style="margin:2px 0 6px">Today's result, and your first-try rate over your last 25 tries of each tactic</p>
      ${rows.map(skillRow).join("")}</section>
    ${lesson ? `<section class="card"><p class="tiny mute">Take this with you</p><h3 style="margin-top:2px">${esc(lesson.motif)}</h3>
      ${lesson.tip ? `<p style="margin-top:6px">${esc(lesson.tip)}</p>` : ""}
      <button class="btn" id="replay" style="margin-top:12px">Replay the one you missed</button></section>`
      : `<section class="card"><h3>Clean sheet</h3><p style="margin-top:6px">Every puzzle found on the first try.</p></section>`}
    <section class="box"><h3>In your real games</h3>
      <p style="margin-top:6px">You allow <b>${r4.allowedPerGame ?? "–"}</b> tactics per game (last 4 weeks). Target: <b>${tg.allowedPerGame ?? 0.5}</b>.</p>
      <p class="small mute" style="margin-top:4px">You spot <b>${pct(r4.spot)}</b> of your chances. Target: ${pct(tg.spot ?? 0.7)}. Puzzles train the pattern; these numbers show whether it reaches your games.</p></section>
    <h3 style="margin-top:18px">What next</h3>
    <div class="stack">
      ${rg.length ? `<a class="btn" href="#review">Review your latest games${items.length ? ` · ${plural(items.length, "moment")}` : ""}</a>` : ""}
      ${exLeft.length ? `<button class="btn" id="extra">Continue: ${esc(ex.motif)} (${exLeft.length} left)</button>`
        : weakest ? `<button class="btn" id="extra">Train 5 more: ${esc(weakest)}</button>` : ""}
      <a class="btn pri" href="#today">Done for today</a>
    </div>
    <p class="msg small" id="extra-msg"></p>
    <p class="small mute" style="margin-top:6px">Tomorrow: ${repeats ? `${plural(repeats, "repeat")} due, ` : ""}${Math.max(0, ids.length - repeats)} new. Your newest games are analysed overnight.</p>`;
  if (lesson) $("#replay").onclick = () => startPuzzle(lesson.id, "extra");
  const xb = $("#extra");
  if (xb) xb.onclick = () => {
    const list = exLeft.length ? exLeft : pickExtra(weakest);
    if (list.length) startPuzzle(list[0], "extra");
    else $("#extra-msg").textContent = "No more puzzles on that tactic right now. New ones arrive as you play.";
  };
}

let R = null;   // review state
function renderReview() {
  if (!R || R.date !== today()) { const games = reviewGames(); R = { date: today(), games, items: reviewItems(games), i: 0, frame: 0 }; }
  const back = `<a class="back" href="#today">‹ Today</a>`;
  if (!R.games.length) {
    $("#view").innerHTML = `${back}<h1>Nothing new</h1><p style="margin-top:8px">You've looked at your latest games. New games are analysed every night.</p>`;
    return;
  }
  if (R.i >= R.items.length) {
    markReviewed(R.games);
    const foundT = R.games.flatMap((g) => g.moments.filter((m) => m.type === "spot_found").map((m) => `${esc(m.motif)} (${esc(m.move)})`));
    const rest = reviewAll(R.games).length - R.items.length;
    $("#view").innerHTML = `${back}<h1>Review done</h1>
      <p style="margin-top:8px">${plural(R.games.length, "game")}, ${plural(R.items.length, "moment")}.${foundT.length ? ` You also found ${foundT.length === 1 ? "a tactic" : `${foundT.length} tactics`}: ${foundT.slice(0, 6).join(", ")}${foundT.length > 6 ? "…" : ""}.` : ""}</p>
      ${rest > 0 ? `<p class="small" style="margin-top:8px">${plural(rest, "smaller moment")} not shown here ${rest === 1 ? "is" : "are"} in the <a href="#games">Games</a> tab.</p>` : ""}
      <p class="small mute" style="margin-top:8px">These positions come back as training puzzles in a week, once the games have faded from memory.</p>
      <a class="btn pri" href="#today" style="margin-top:16px">Back to Today</a>`;
    R = null;
    return;
  }
  const it = R.items[R.i], frames = framesFor(it.p, true), last = R.i === R.items.length - 1;
  const kind = it.m.type === "guard_allowed" ? `<span class="chip ko">Allowed</span>` : `<span class="chip warn">Missed</span>`;
  $("#view").innerHTML = `<div class="row">${back}<p class="small" style="font-weight:600">Moment ${R.i + 1} of ${R.items.length}</p></div>
    <p style="margin-top:6px">${kind} <span class="small mute">&nbsp;${esc(it.m.move)} · vs ${esc(it.g.opp)}</span></p>
    <h1 style="font-size:34px">${esc(it.p.motif)}</h1>
    ${stepper(frames, Math.min(R.frame, frames.length - 1), it.p.orient === "black")}
    <p style="margin-top:12px">${esc(it.p.explain)}</p>
    ${it.p.tip ? `<p class="small mute" style="margin-top:8px">${esc(it.p.tip)}</p>` : ""}
    <div class="two" style="margin-top:16px"><button class="btn" id="try">Try it yourself</button>
      <button class="btn pri" id="nextm">${last ? "Finish review" : "Next moment"}</button></div>
    <p class="tiny mute" style="margin-top:8px">Review doesn't count toward your streak or skill scores: you remember these games.</p>`;
  $("#fp").onclick = () => { R.frame = Math.max(0, R.frame - 1); renderReview(); };
  $("#fn").onclick = () => { R.frame = Math.min(frames.length - 1, R.frame + 1); renderReview(); };
  $("#try").onclick = () => startPuzzle(it.p.id, "review");
  $("#nextm").onclick = () => { R.i++; R.frame = 0; renderReview(); window.scrollTo(0, 0); };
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
    ${streakSection()}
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
function streakSection() {
  const st = streakInfo(), weeks = 12, t = today();
  const monday = addDays(t, -((parseDate(t).getDay() + 6) % 7)), startD = addDays(monday, -7 * (weeks - 1));
  let cells = "";
  for (let wk = 0; wk < weeks; wk++) for (let dd = 0; dd < 7; dd++) {
    const d = addDays(startD, wk * 7 + dd), s = st.status[d];
    const cls = s === "done" ? "done" : s === "frozen" ? "frozen" : d > t ? "future" : st.count(d) ? "some" : "";
    cells += `<i class="${cls}" style="grid-column:${wk + 1};grid-row:${dd + 1}" title="${d}"></i>`;
  }
  return `<section class="box"><div class="row"><h3>Streak</h3><span class="small mute">${st.freezes ? `❄ ${plural(st.freezes, "freeze")} saved` : "No freezes saved"}</span></div>
    <div class="grid3"><div><p class="tiny mute">Current</p><p class="big">${st.current}</p></div>
      <div><p class="tiny mute">Best</p><p class="big">${st.best}</p></div>
      <div><p class="tiny mute">Today</p><p class="big">${Math.min(st.todayCount, st.goal)}/${st.goal}</p></div></div>
    <div class="heat" aria-label="Training days, last ${weeks} weeks">${cells}</div>
    <p class="tiny mute" style="margin-top:8px">A day counts when all ${st.goal} training puzzles get a real try. Every 7 days in a row earns a freeze (you can hold 2); a freeze covers one missed day.</p></section>`;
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
  document.querySelectorAll("nav.tabs a").forEach((a) => a.classList.toggle("on", h.startsWith(a.dataset.tab) || (h.startsWith("game-") && a.dataset.tab === "games") || ((h === "summary" || h === "review") && a.dataset.tab === "today")));
  if (h === "puzzle" && P) renderPuzzle();
  else if (h === "summary") renderSummary();
  else if (h === "review") renderReview();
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
