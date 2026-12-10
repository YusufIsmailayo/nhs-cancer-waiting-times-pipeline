"""
ci_refresh.py — my monthly routine (batch -> eval -> regenerate failures -> eval again),
run unattended by GitHub Actions instead of by me typing it into a notebook cell.

This is a thin wrapper. It calls nothing but my own existing functions, in the same order
cwt_eval.py's docstring already documents as my routine:

    batch -> eval -> regenerate failures -> eval again -> deploy.

cwt_eval.py's own eval message says to keep re-running eval "until it reports 0" — that's a
loop, not a single retry. The first version of this script only gave it one regeneration
attempt before giving up, which is stricter than my actual manual routine: Haiku is an
independent roll each time it narrates, so one retry doesn't guarantee the same trust lands
clean. I now allow a few regenerate -> eval cycles before I refuse to commit.

If it still finds problems after MAX_ATTEMPTS, I refuse to let CI commit anything. A failed
workflow run is a safe outcome; a bad answer reaching the public app is not.

Two modes, chosen by the REFRESH_MODE environment variable:

    full  regenerate every answer from scratch, then eval. This is what a new month of Gold
          data needs, and what the push trigger always uses. About 280 API calls.
    fix   (the default for a manual run) eval the answers already committed and regenerate
          only the ones that fail. This is all a prompt or eval change needs: when I banned
          "performing well", 14 answers failed, and a full rebuild spent ~280 calls to fix them.

Fix mode only works when the committed answers match the Gold table: same data month and
exactly the same trusts. If they don't (new data, a trust that appeared or disappeared), it
switches to full on its own, so a fix run can never ship answers for an old month.

A prompt change the eval can't check (a new style rule, say) won't reach answers that still
pass the eval in fix mode. For that, run full.

Needs ANTHROPIC_API_KEY in the environment (cwt_batch -> cwt_narrate reads it).
Run from the notebooks/ directory: REFRESH_MODE=fix python ci_refresh.py

Yusuf Ismail | NHS Data Engineering Portfolio | Project 4
"""
from __future__ import annotations

import json
import os
import sys

import cwt_batch
import cwt_eval
import cwt_query as q
import cwt_utils as cwt

# One regeneration cycle is often enough, but not always — Haiku can land on the same
# problem twice in a row. I cap the retries rather than loop forever.
MAX_ATTEMPTS = 4

ANSWERS = cwt.GOLD_DIR / "answers_62d.json"
df = q.load_gold_table(cwt.GOLD_DIR / "gold_62d_trust_month.parquet")
expected = {c for c in df["org_code"].unique() if c != "Total"}
data_month = df["period_month"].max()

mode = (os.environ.get("REFRESH_MODE") or "full").strip().lower()
if mode not in ("full", "fix"):
    print(f"Unknown REFRESH_MODE {mode!r} — expected 'full' or 'fix'. Nothing will be committed.")
    sys.exit(1)

if mode == "fix":
    # Fix mode trusts the committed answers as its starting point, so I check they were built
    # from this exact Gold table first. Anything else means the data moved on: rebuild it all.
    try:
        with open(ANSWERS) as fh:
            current = json.load(fh)
        reason = None
        if current.get("data_month") != data_month:
            reason = (f"answers are for {current.get('data_month')}, "
                      f"Gold data runs to {data_month}")
        elif set(current.get("trusts", {})) != expected:
            reason = "answers don't cover exactly the trusts in the Gold table"
    except (OSError, ValueError) as e:
        reason = f"couldn't read the committed answers ({e})"
    if reason:
        print(f"Fix mode needs answers that match the Gold data, but {reason}. "
              f"Switching to a full rebuild.\n")
        mode = "full"

print(f"Mode: {mode}\n")

if mode == "full":
    print("=== Step 1: batch-generating all answers ===")
    out = cwt_batch.generate_all()

    # generate_all() skips a trust when its API call fails (an outage, an expired key, an empty
    # credit balance) and carries on, and my eval only checks the trusts that made it into the
    # file. So a partly failed batch could pass eval and quietly drop trusts from the live app.
    # I check the answers file covers every trust in the Gold table before anything else runs.
    missing = sorted(expected - set(out["trusts"]))
    if missing:
        print(f"\n{len(missing)} of {len(expected)} trust(s) have no answer after the batch "
              f"(see the SKIPPED lines above): {missing}")
        print("I'm stopping here. Nothing will be committed.")
        sys.exit(1)
else:
    print("=== Step 1: skipped — fix mode keeps the committed answers and only redoes failures ===")

print("\n=== Step 2: eval pass 1 ===")
failures = cwt_eval.run_eval()

attempt = 1
while failures and attempt < MAX_ATTEMPTS:
    attempt += 1
    codes = sorted(failures)
    print(f"\n=== Step 3: regenerating {len(codes)} failing trust(s) (attempt {attempt}) ===")
    cwt_batch.regenerate(failures)

    print(f"\n=== Step 4: eval pass {attempt} ===")
    failures = cwt_eval.run_eval()

if failures:
    print(f"\n{len(failures)} trust(s) still failing after {attempt} attempts — I'm stopping "
          f"here. Nothing will be committed.")
    sys.exit(1)

print(f"\nAll answers clean after {attempt} attempt(s) — ready to commit.")
