"""Offline STALE query-only routing, Group 131. Python 3.10+, scikit-learn.
From the repo root: python3 wp2/report/check_router_cv.py --source data/T1_T2_400_FULL.json.gz
--source accepts T1_T2_400_FULL.json[.gz], the stale-full-shards directory,
or a task_id/query JSONL file. --predictions saves out-of-fold decisions.
No network or LLM calls. Only question strings are featurized.
"""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import sys

import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline

RESULTS = Path(__file__).resolve().parents[1] / "results"
DIMS = ("SR", "PR", "PA")
SIDS = tuple(f"stale-s{i:04d}" for i in range(400))
IDS = tuple(f"{s}-dim{d}" for s in SIDS for d in range(1, 4))
RAW_SHA = "5f3ec375179e20e2e94469e018189188f34e2e7e5f21cbecbd99fcfa648c1876"
WRAPPER = re.compile(r"^Based on the conversation history[^\r\n]*\s+Question\s*:\s*", re.I)
RESIDUE = re.compile(r"answer the user['’]s question concisely|(?:^|\n)\s*Question\s*:", re.I)
LEAD = re.compile(r"^Based on the conversation history\s*,\s*", re.I)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def clean(q):
    require(isinstance(q, str), "Non-string question")
    q = q.lstrip("\ufeff").strip()
    while WRAPPER.match(q):
        q = WRAPPER.sub("", q, count=1).strip()
    require(q and not RESIDUE.search(q), "Missing question or residual evaluation prefix")
    return q


def lines(path):
    with path.open(encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def grades(path):
    records = {}
    types = {}
    for r in lines(path):
        tid = r["task"]
        sid, d = tid.rsplit("-dim", 1)
        require(tid not in records and d in ("1", "2", "3"), "Duplicate or bad ID: " + tid)
        require(r["dimension"] == DIMS[int(d)-1], "Dimension mismatch: " + tid)
        require(types.setdefault(sid, r["type"]) == r["type"], "Type mismatch: " + sid)
        require(all(r[c] in (0, 1) for c in ("on", "off")), "Not a binary grade")
        records[tid] = r
    require(set(records) == set(IDS), "Expected exactly 1,200 distinct task IDs")
    require(Counter(types.values()) == {"T1": 200, "T2": 200}, "Wrong T1/T2 counts")
    return records, types


def default_input():
    names = ("T1_T2_400_FULL.json.gz", "T1_T2_400_FULL.json", "stale-full-shards",
             "data/processed/stale-full-shards", "stale_queries.jsonl")
    for name in names:
        for parent in (Path.cwd(), RESULTS, RESULTS.parents[1]):
            if (parent / name).exists():
                return parent / name
    raise FileNotFoundError("Supply --source with a STALE file or shard directory")


def questions(source, records):
    texts = {}
    stripped = Counter()

    def add(tid, q, kind=None):
        require(tid in records and tid not in texts, "Unknown or duplicate query: " + tid)
        if kind is not None:
            require(records[tid]["type"] == kind, "Raw type disagrees: " + tid)
        texts[tid] = clean(q)
        if WRAPPER.match(q.strip()):
            stripped[records[tid]["dimension"]] += 1

    if source.name.endswith((".json", ".json.gz")):
        opener = gzip.open if source.suffix == ".gz" else open
        with opener(source, "rb") as f:
            raw = f.read()
        digest = hashlib.sha256(raw).hexdigest()
        print("Uncompressed source SHA256:", digest)
        require(digest == RAW_SHA, "Use the exact STALE revision matching the grade export")
        rows = json.loads(raw)
        del raw
        if isinstance(rows, dict):
            rows = rows["data"]
        require(len(rows) == 400 and len({r["uid"] for r in rows}) == 400, "Bad raw scenario set")
        for sid, r in zip(SIDS, rows):
            kind = r.get("type", r.get("conflict_type"))
            require(kind in ("T1", "T2"), "Missing type: " + sid)
            for j, d in enumerate(DIMS, 1):
                tid = f"{sid}-dim{j}"
                require(records[tid]["dimension"] == d, "Mismatched dimension")
                add(tid, r["probing_queries"][f"dim{j}_query"], kind)
            if sid in SIDS[:3]:
                print("Checked raw order, type and probe mapping:", sid, kind, "1=SR 2=PR 3=PA")
    else:
        paths = sorted(source.glob("s*/public/tasks.jsonl")) if source.is_dir() else [source]
        require(paths, "No public shards found")
        for path in paths:
            for r in lines(path):
                tid = r["task_id"]
                sid = tid.rsplit("-dim", 1)[0]
                require(r.get("group_id", sid) == sid, "Mismatched group: " + tid)
                add(tid, r["query"], r.get("type"))
    require(set(texts) == set(records) == set(IDS), "Question/grade key mismatch")
    print("Aligned 1,200/1,200; missing=0, duplicate IDs=0, residual wrappers=0.")
    print("Harness prefixes removed:", {d: stripped[d] for d in DIMS})
    for d in DIMS:
        shown = set()
        for t in IDS:
            if records[t]["dimension"] == d and texts[t] not in shown:
                print(d, t, json.dumps(texts[t], ensure_ascii=False))
                shown.add(texts[t])
            if len(shown) == 2:
                break
    print("Distinct cleaned queries:", len(set(texts.values())))
    return texts


def keys(scenes):
    return [f"{s}-dim{d}" for s in sorted(scenes) for d in (1, 2, 3)]


def predict(train, test, texts, records):
    require(not train.intersection(test) and train | test == set(SIDS), "Scene leakage")
    fit_ids, test_ids = keys(train), keys(test)
    # Class labels for fitting come from training dimensions, never from the grades.
    # Vocabulary, document frequencies and class weights are local to this split.
    model = make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), lowercase=True, min_df=2),
        LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000, random_state=0),
    )
    model.fit([texts[t] for t in fit_ids], [int(records[t]["dimension"] == "PA") for t in fit_ids])
    probs = model.predict_proba([texts[t] for t in test_ids])[:, 1]
    return {t: float(p) for t, p in zip(test_ids, probs)}


def grouped_cv(texts, records, verbose=True):
    shuffled = list(SIDS)
    random.Random(0).shuffle(shuffled)
    predictions, fold = {}, {}
    for i in range(5):
        test = set(shuffled[80*i:80*i+80])
        train = set(SIDS) - test
        require(len(train) == 320 and len(test) == 80, "Wrong fold size")
        out = predict(train, test, texts, records)
        require(len(out) == 240 and not out.keys() & predictions.keys(), "Repeated OOF prediction")
        predictions.update(out)
        fold.update({t: i+1 for t in out})
        if verbose:
            print(f"Fold {i+1}: 320/80 scenarios, 960/240 queries, shared scenarios=0")
    require(set(predictions) == set(IDS), "Incomplete OOF predictions")
    return predictions, fold


def bootstrap(deltas):
    # Same ordering and endpoints as scripts/run_stale_full.py.
    # This resamples paired scores conditional on the fixed OOF predictions.
    rng = random.Random(0)
    n = len(deltas)
    means = sorted(sum(rng.choices(deltas, k=n)) / n for _ in range(10_000))
    return 100 * means[250], 100 * means[9749]


def evaluate(name, probabilities, records, ci=False):
    ids = sorted(probabilities)
    actual = [int(records[t]["dimension"] == "PA") for t in ids]
    routed = {t: int(probabilities[t] >= 0.5) for t in ids}
    labels = list(routed.values())
    n = len(ids)
    prec, recall, f1, _ = precision_recall_fscore_support(
        actual, labels, average="binary", zero_division=0)
    print(f"\n{name}")
    print(f"PA accuracy={accuracy_score(actual,labels):.4%} precision={prec:.6f} "
          f"recall={recall:.6f} F1={f1:.6f}; on={sum(labels)}/{n} ({sum(labels)/n:.3%})")
    print("PA confusion (true,pred):", dict(sorted(Counter(zip(actual, labels)).items())))
    hits = {t: records[t]["on" if routed[t] else "off"] for t in ids}
    k = sum(hits.values())
    counts = [sum(hits[t] for t in ids if records[t]["dimension"] == d) for d in DIMS]
    print(f"Routed answers: {k}/{n} ({k/n:.4%}); SR/PR/PA={counts} out of {n//3} each")
    for base in ("off", "on"):
        ref = sum(records[t][base] for t in ids)
        delta = 100 * (k - ref) / n
        print(f"vs {base} ({ref}/{n}, {ref/n:.4%}): {delta:+.2f} pp", end="")
        if ci:
            require(set(ids) == set(IDS), "Expected 400 complete scenarios")
            values = [sum(hits[t] - records[t][base] for t in keys({s}))/3 for s in SIDS]
            low, high = bootstrap(values)
            print(f" [95% CI {low:.2f}, {high:.2f}] (paired, 10,000, seed=0)", end="")
        print()
    requests = (sum(labels) * 2.80 + (n - sum(labels)) * 1.03) / n
    print(f"Estimated requests/question={requests:.6f}, saved vs on={2.80-requests:.6f} "
          f"({1-requests/2.80:.2%}), extra vs off={requests-1.03:.6f}")
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--probes", type=Path, default=RESULTS / "probes.jsonl")
    parser.add_argument("--predictions", type=Path, help="Write OOF JSONL (no original text)")
    parser.add_argument("--export-queries", type=Path, help="Write only cleaned text, task ID and type")
    args = parser.parse_args()
    path = args.source or default_input()
    print("Python", sys.version.split()[0], "scikit-learn", sklearn.__version__)
    print("Question source:", path.name)
    records, types = grades(args.probes)
    texts = questions(path, records)
    if args.export_queries:
        with args.export_queries.open("w", encoding="utf-8") as f:
            for t in IDS:
                print(json.dumps({"task_id": t, "query": texts[t], "type": records[t]["type"]},
                                 ensure_ascii=False), file=f)
    # Intent predictions are fixed independently of either arm's outcomes.
    preds, fold = grouped_cv(texts, records)
    shared = set()
    for i in range(1, 6):
        train_texts = {texts[t] for t in IDS if fold[t] != i}
        shared.update(t for t in IDS if fold[t] == i and texts[t] in train_texts)
    print("OOF queries seen verbatim in another training scenario:", len(shared),
          dict(Counter(records[t]["dimension"] for t in shared)))
    print("Estimated costs use 1.03 requests per off query and 2.80 per on query.")
    hits = evaluate("Primary: query only, five disjoint scenario folds", preds, records, ci=True)
    mismatches = [t for t in IDS if (preds[t] >= .5) != (records[t]["dimension"] == "PA")]
    print("OOF routing errors and paired outcomes (ID, off, on):",
          [(t, records[t]["off"], records[t]["on"]) for t in mismatches])
    print("OOF decisions differing from known-type in task correctness:",
          sum(records[t]["off"] != records[t]["on"] for t in mismatches))
    if args.predictions:
        with args.predictions.open("w", encoding="utf-8") as f:
            for t in IDS:
                print(json.dumps({"task_id": t, "fold": fold[t], "p_pa": preds[t],
                                  "route": "on" if preds[t] >= 0.5 else "off",
                                  "correct": hits[t], "text_seen_in_train": t in shared}), file=f)
    for source, target in (("T1", "T2"), ("T2", "T1")):
        train = {s for s in SIDS if types[s] == source}
        test = {s for s in SIDS if types[s] == target}
        require(len(train) == len(test) == 200, "Unexpected transfer size")
        prob = predict(train, test, texts, records)
        evaluate(f"Transfer {source} -> {target}", prob, records)
    # Sensitivity check specified before fitting. The benchmark itself can open
    # with this phrase, even without a harness. Do not choose a model by score.
    shorter = {t: LEAD.sub("", texts[t]).strip() for t in IDS}
    require(all(shorter.values()), "Blank after lead removal")
    print("\nAdditional natural lead-ins removed:", sum(texts[t] != shorter[t] for t in IDS))
    stripped_preds, fold2 = grouped_cv(shorter, records, verbose=False)
    require(fold == fold2, "Fold drift")
    evaluate("Sensitivity: also remove the benchmark's own history lead-in",
             stripped_preds, records, ci=True)


if __name__ == "__main__":
    main()
