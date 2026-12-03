# Measuring the coach

Tools for checking how often the coach is right, using your own labels.

1. `python eval/make_review.py` samples moments from `output/moments.json`. It writes `eval/review.html`, a page you can open on any device.
   - Flagged moments measure **precision**: was it a real tactic, and is the name right?
   - Mistakes the coach skipped measure **recall**: was there a tactic after all?
2. Label each item, then download `labels.json` from the page when you've finished.
3. Run `python eval/score_labels.py labels.json`. It writes `eval/eval_report.md` with precision, motif accuracy and miss rate.
4. Optional: keep your labels as a regression set in `eval/gold_labels.json`. `python eval/gold_check.py` re-checks them after every detector change and must report 0 failures.

Labels and generated pages are git-ignored, because they're about your games.

The maintainer's round-1 results are in the main README: 45 items, precision 97%, motif accuracy 96%, miss rate 13%.
