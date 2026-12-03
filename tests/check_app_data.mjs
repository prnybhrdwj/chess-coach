// Checks the app's puzzle data: every puzzle must start from a legal position, its whole solution
// line must be playable, and every alternative answer must be a legal move.
// Usage: node tests/check_app_data.mjs [app/data]
import { readFileSync, existsSync } from "node:fs";
import { Chess } from "../app/vendor/chess.js";

const dir = process.argv[2] || "app/data";
const load = (f) => (existsSync(`${dir}/${f}`) ? JSON.parse(readFileSync(`${dir}/${f}`, "utf8")) : []);
const puzzles = [...load("bank.json"), ...load("lichess.json")];
const stats = existsSync(`${dir}/stats.json`) ? JSON.parse(readFileSync(`${dir}/stats.json`, "utf8")) : null;

const play = (g, uci) => g.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] });
const errors = [];
const ids = new Set();
for (const p of puzzles) {
  const where = p.id || "(no id)";
  try {
    if (!p.id || ids.has(p.id)) throw new Error("missing or duplicate id");
    ids.add(p.id);
    if (!Array.isArray(p.solution) || !p.solution.length) throw new Error("empty solution");
    const g = new Chess(p.fen);
    for (const uci of p.solution) play(g, uci);
    for (const uci of p.accept || []) play(new Chess(p.fen), uci);
    if (!["attack", "defence"].includes(p.side)) throw new Error(`bad side "${p.side}"`);
  } catch (e) {
    errors.push(`${where}: ${e.message}`);
  }
}
if (stats && (!stats.goal || !Array.isArray(stats.games))) errors.push("stats.json is missing goal or games");

console.log(`${puzzles.length} puzzles checked, ${errors.length} problems.`);
for (const e of errors.slice(0, 20)) console.log("  " + e);
process.exit(errors.length || !puzzles.length ? 1 : 0);
