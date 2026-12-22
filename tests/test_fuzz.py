"""Damage valid code at random and measure what PyFix does (fixed seed, frozen corpus).

Policy being enforced (docs/phase2/REPORT.md):
  * what PyFix presents as CONFIDENT is never wrong        -> wrong == 0 on every kind
  * it must not buy that by refusing everything            -> recall floors
  * the UNCERTAIN tier must keep a measured precision      -> >= 75 %
  * nothing crashes, nothing oscillates
"""

import pytest

import fuzzlab

N = 80
# kind: minimum number of exact restorations out of N (measured: see docs/phase2/measure_5_final.txt)
FLOORS = {"drop_closer": 40, "drop_opener": 30, "wrong_closer": 38, "extra_closer": 25,
          "drop_colon": N, "dedent": 40, "drop_comma": 45}


@pytest.fixture(scope="module")
def corpus():
    pool = fuzzlab.corpus_frozen()
    assert len(pool) >= 250
    return pool


@pytest.mark.parametrize("kind", sorted(FLOORS))
def test_confident_tier_is_never_wrong(corpus, kind):
    records = fuzzlab.evaluate(kind, corpus, N, seed=11)
    assert len(records) == N
    wrong = [r for r in records if r["outcome"] == "wrong"]
    assert not wrong, [(r["steps"], r["damaged"][:160]) for r in wrong[:2]]
    restored = sum(1 for r in records if r["outcome"] == "restored")
    assert restored >= FLOORS[kind], f"{kind}: only {restored}/{N} restored (floor {FLOORS[kind]})"
    if kind == "drop_colon":
        assert restored == N


@pytest.mark.parametrize("kind", ["drop_closer", "drop_opener"])
def test_uncertain_tier_keeps_its_measured_precision(corpus, kind):
    records = fuzzlab.evaluate(kind, corpus, 120, seed=5)
    used = [r for r in records if r["uncertain_used"]]
    if len(used) < 8:
        pytest.skip("too few uncertain proposals in this sample to judge")
    right = sum(1 for r in used if r["outcome_u"] == "restored")
    assert right / len(used) >= 0.75, f"{right}/{len(used)}"


def test_no_determinable_repair_is_refused_in_bulk(corpus):
    records = fuzzlab.evaluate("drop_closer", corpus, N, seed=3)
    missed = [r for r in records if fuzzlab.label(r).startswith("MISSED")]
    assert len(missed) <= 2, len(missed)
