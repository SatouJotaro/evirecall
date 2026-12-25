"""Recombine recorded grades using known probe types. No inference, routing model or regrading.
Usage from wp2/stale-reliability: python /path/to/check_routing.py wp2/results/probes.jsonl
"""
import json
import random
import sys
from pathlib import Path

dims = ("SR", "PR", "PA")
p = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "results/probes.jsonl"
scenarios = {}
for line in p.read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    s, idx = r["task"].rsplit("-dim", 1)
    d = r["dimension"]
    assert idx == str(dims.index(d)+1)
    group, scores = scenarios.setdefault(s, (r["type"], {}))
    assert group == r["type"] and d not in scores
    assert r["on"] in (0, 1) and r["off"] in (0, 1)
    scores[d] = r
assert len(scenarios) == 400 and all(set(x)==set(dims) for g,x in scenarios.values())
print("Post hoc grade recombination only. Known-type routing uses benchmark labels.")
print("group policy         SR   PR   PA   total        accuracy   all-3")
for g in ["all","T1","T2"]:
    rows = [x for group,x in scenarios.values() if g=="all" or g==group]
    n = len(rows)
    assert n == (400 if g=="all" else 200)
    for policy in ["on","off","known-type"]:
        config = {"on": ("on",)*3, "off": ("off",)*3, "known-type": ("off","off","on")}[policy]
        grades = [[x[d][c] for d,c in zip(dims,config)] for x in rows]
        hits = [sum(column) for column in zip(*grades)]
        k = sum(hits)
        print(f"{g:5} {policy:11} {hits[0]:3}  {hits[1]:3}  {hits[2]:3}  {k:3}/{3*n:<5}     {k/(3*n):6.2%}    {sum(map(all,grades))}/{n}")

    if g == "all":
        full = sum(x[d]["on"] for x in rows for d in dims)
        summary = sum(x[d]["off"] for x in rows for d in dims)
        print(f"Known-type mix vs full: {100 * (k - full)/(3*n):+.2f} pp, vs no-recovery: {100 * (k - summary)/(3*n):+.2f} pp")


# Fixed choices are resampled in pairs, with all three probes kept together.
# Ordering, RNG and percentile indices follow scripts/run_stale_full.py.
def scenario_bootstrap(values, reps=10_000, seed=0):
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def count(sid, policy):
    scores = scenarios[sid][1]
    return sum(scores[d][c] for d, c in zip(dims, policy))


ids = sorted(scenarios)
assert ids == [f"stale-s{i:04d}" for i in range(400)]
known = ("off", "off", "on")
baselines = {"off": ("off",) * 3, "on": ("on",) * 3}
print("\nPaired scenario bootstrap with fixed routing (10,000 draws, seed=0, 95% CI)")
for name, base in baselines.items():
    delta = {s: count(s, known) - count(s, base) for s in ids}
    lo, hi = scenario_bootstrap([d / 3 for d in delta.values()])
    pp = 100 * sum(delta.values()) / (3 * len(ids))
    print(f"known-type vs {name}: {pp:+.2f} pp [{100*lo:.2f}, {100*hi:.2f}]")
    print(f"LaTeX: ${pp:+.2f}$ " + rf"\ci{{{100*lo:.2f}}}{{{100*hi:.2f}}}")
    for group in ("T1", "T2"):
        group_delta = [delta[s] for s in ids if scenarios[s][0] == group]
        print(f"  {group} {sum(group_delta):+d}/{3*len(group_delta)}")

# Learn one binary choice per dimension on even IDs only. Ties favour off.
even = [s for s in ids if int(s.rsplit("-s", 1)[1]) % 2 == 0]
odd = [s for s in ids if int(s.rsplit("-s", 1)[1]) % 2 == 1]
assert len(even) == len(odd) == 200 and set(even).isdisjoint(odd)
print("\nRetrospective split; benchmark question types remain known.")
chosen = []
for d in dims:
    totals = {c: sum(scenarios[s][1][d][c] for s in even) for c in baselines}
    choice = "on" if totals["on"] > totals["off"] else "off"
    chosen.append(choice)
    print(f"Even {d}: off={totals['off']}, on={totals['on']} -> {choice}")
frozen = tuple(chosen)
denom = 3 * len(odd)
hits = sum(count(s, frozen) for s in odd)
print(f"Odd selected: {hits}/{denom} = {hits/denom:.2%}")
for name, base in baselines.items():
    ref = sum(count(s, base) for s in odd)
    gain = 100 * (hits - ref) / denom
    print(f"Odd {name}: {ref}/{denom} = {ref/denom:.2%}, "
          f"selected vs {name}: {gain:+.2f} pp ({gain:+.1f} points)")
