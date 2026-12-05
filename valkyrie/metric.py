# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""LTHMB dataset metric: mean of each reward component over trials (null trials count as 0 reward)."""
import argparse
import json

ap = argparse.ArgumentParser()
ap.add_argument("-i", "--input", required=True)
ap.add_argument("-o", "--output", required=True)
a = ap.parse_args()
rows = [json.loads(x) for x in open(a.input) if x.strip()]
sums, counts = {}, {}
for r in rows:
    for k, v in (r or {"reward": 0.0}).items():
        sums[k] = sums.get(k, 0.0) + float(v)
        counts[k] = counts.get(k, 0) + 1
out = {k: sums[k] / counts[k] for k in sums} or {"reward": 0.0}
json.dump(out, open(a.output, "w"))
