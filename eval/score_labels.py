#!/usr/bin/env python3
"""Score the coach against your labels from the review page.

Usage: python eval/score_labels.py eval/labels.json [output/moments.json]
labels.json: {"<item id>": {"label": ..., "note": ...}, ...} (download it from the review page when you finish).

Metrics (targets are working assumptions, to revisit):
  precision        flagged moments that are real tactics                       target >= 85%
  motif accuracy   real tactics whose motif name is right                      target >= 80%
  skip miss-rate   skipped mistakes that actually hid a short tactic          target <= 15%
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = {"precision": 0.85, "motif_accuracy": 0.80, "skip_miss_rate": 0.15}


def pct(a, b):
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "n/a"


def main():
    labels = json.loads(Path(sys.argv[1]).read_text())
    items = {i["id"]: i for i in json.loads((ROOT / "eval" / "review_items.json").read_text())}
    moments = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "output" / "moments.json"
    total_others = sum(g.get("other_mistakes", 0) for g in json.loads(moments.read_text())["games"])

    flagged = [(items[k], v) for k, v in labels.items() if k in items and items[k]["question"] == "flagged"]
    skipped = [(items[k], v) for k, v in labels.items() if k in items and items[k]["question"] == "other"]
    c = Counter(v["label"] for _, v in flagged)
    real, judged = c["good"] + c["motif"], c["good"] + c["motif"] + c["not"]
    s = Counter(v["label"] for _, v in skipped)
    sj = s["fine"] + s["miss"]

    out = ["# Coach eval", "",
           f"Labelled: {len(flagged)} flagged moments, {len(skipped)} skipped mistakes "
           f"({c['unsure'] + s['unsure']} marked not sure, left out of the rates).", "",
           "| Metric | Result | Target |", "|---|---|---|",
           f"| Precision (flagged moments that are real tactics) | {pct(real, judged)} | ≥ {TARGETS['precision']:.0%} |",
           f"| Motif accuracy (real tactics with the right name) | {pct(c['good'], real)} | ≥ {TARGETS['motif_accuracy']:.0%} |",
           f"| Skip miss-rate (skipped mistakes hiding a tactic) | {pct(s['miss'], sj)} | ≤ {TARGETS['skip_miss_rate']:.0%} |"]
    if sj:
        out.append(f"\nAt that rate, roughly {round(total_others * s['miss'] / sj)} of the {total_others} skipped "
                   "mistakes in the 100 games would be tactics the coach is missing.")

    by_type, by_motif = defaultdict(Counter), defaultdict(Counter)
    for it, v in flagged:
        by_type[it["type_label"]][v["label"]] += 1
        by_motif[it["motif"]][v["label"]] += 1
    out += ["", "## Precision by moment type", "", "| Type | Real | Not a tactic | Wrong name | Not sure |", "|---|---|---|---|---|"]
    out += [f"| {t} | {x['good'] + x['motif']} | {x['not']} | {x['motif']} | {x['unsure']} |" for t, x in sorted(by_type.items())]
    out += ["", "## By motif", "", "| Motif | Right | Wrong name | Not a tactic |", "|---|---|---|---|"]
    out += [f"| {m} | {x['good']} | {x['motif']} | {x['not']} |" for m, x in sorted(by_motif.items(), key=lambda kv: -sum(kv[1].values()))]

    out += ["", "## Disagreements (what to fix)", ""]
    for it, v in flagged + skipped:
        if v["label"] in ("not", "motif", "miss"):
            out.append(f"- **{it['move_label']} {it['type_label']} / {it['motif'] or '-'}** → {v['label']}"
                       f"{': ' + v['note'] if v.get('note') else ''} ({it['game_url']})")
    report = "\n".join(out) + "\n"
    (ROOT / "eval" / "eval_report.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
