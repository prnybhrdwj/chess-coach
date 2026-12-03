#!/usr/bin/env python3
"""Regression check: does the current output still agree with your labels?

Run after every detector change (after diagnose.py). Reads eval/gold_labels.json and output/moments.json.
- labelled real tactic        -> must still be flagged as the same type
- labelled not a tactic       -> must no longer be flagged
- skipped, "it missed one"    -> must now be flagged
- skipped, "right to skip"    -> newly flagged ones are listed for review (not a failure)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
gold = json.loads((ROOT / "eval" / "gold_labels.json").read_text())
items = {i["id"]: i for i in json.loads((ROOT / "eval" / "review_items.json").read_text())}
d = json.loads((ROOT / "output" / "moments.json").read_text())
now = {}
for g in d["games"]:
    gid = g["url"].rstrip("/").rsplit("/", 1)[-1]
    for m in g["moments"]:
        now[f"{gid}-{m['ply']}-{m['type']}"] = m
flagged_at = {k.rsplit("-", 1)[0] for k in now}

fails, review, renamed = [], [], []
for k, v in gold.items():
    verdict = v.get("resolved", v["label"])
    it = items.get(k, {})
    where = f"{it.get('move_label', '?')} {it.get('type_label', '')} ({k})"
    pos = k.rsplit("-", 1)[0]
    if verdict in ("good", "motif"):
        if k not in now:
            fails.append(f"no longer flagged: {where}")
        elif now[k]["motif"] != it.get("motif"):
            renamed.append(f"{where}: {it.get('motif')} -> {now[k]['motif']}"
                           + (" (you said the name was wrong)" if verdict == "motif" else ""))
    elif verdict == "not" and k in now:
        fails.append(f"still flagged but labelled not a tactic: {where}")
    elif verdict == "miss":
        hit = [m for kk, m in now.items() if kk.rsplit("-", 1)[0] == pos]
        if not hit:
            fails.append(f"still missed: {where}")
        else:
            renamed.append(f"{where}: now caught as {hit[0]['type']} / {hit[0]['motif']}")
    elif verdict == "fine" and pos in flagged_at:
        review.append(f"now flagged although you said 'right to skip': {where}")

print(f"Gold set: {len(gold)} labels. Failures: {len(fails)}")
for x in fails:
    print("  FAIL", x)
for x in renamed:
    print("  CHANGED", x)
for x in review:
    print("  REVIEW", x)
sys.exit(1 if fails else 0)
