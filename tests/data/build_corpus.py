"""Rebuild tests/data/fuzz_corpus.json (run from the repository root).

The corpus is FROZEN so the regression tests do not change when this project's
own source or the interpreter's standard library does.
"""

import json
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import fuzzlab  # noqa: E402

r = random.Random(2024)
out = {}
for name, pool, n in (("dev", fuzzlab.corpus_dev(), 120), ("heldout", fuzzlab.corpus_heldout(), 120),
                      ("synth", fuzzlab.corpus_synth(300), 90)):
    pool = [u for u in pool if u[1].count("\n") <= 30 and len(u[0]) < 6000]
    out[name] = [{"prelude": p, "body": b} for p, b in r.sample(pool, min(n, len(pool)))]
pathlib.Path(__file__).with_name("fuzz_corpus.json").write_text(json.dumps(out), encoding="utf-8")
print({k: len(v) for k, v in out.items()})
