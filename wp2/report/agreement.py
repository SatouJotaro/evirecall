"""Recompute the descriptive A/B model agreement from public counts alone."""

import json
from collections import Counter
from pathlib import Path


def agreement(cells, expected):
    left, right = Counter(), Counter()
    n = matches = both_known = known_matches = both_unknown = 0
    seen = set()
    for a, b, count in cells:
        if type(count) is not int or count < 0 or (a, b) in seen:
            raise ValueError("Expected a unique nonnegative count for each label pair")
        seen.add((a, b))
        left[a] += count
        right[b] += count
        n += count
        if a == b:
            matches += count
        if a == b == "unknown":
            both_unknown += count
        if "unknown" not in (a, b):
            both_known += count
            if a == b:
                known_matches += count
    if n != expected or not n:
        raise ValueError("Unexpected run count")
    # Treat unknown as a nominal category. Keep conditional agreement separate.
    chance = sum(left[v] * right[v] for v in left)
    denominator = n * n - chance
    return {
        "n": n,
        "matches": matches,
        "rate": matches / n,
        "kappa": (matches * n - chance) / denominator if denominator else None,
        "both_unknown": both_unknown,
        "one_unknown": n - both_unknown - both_known,
        "both_known": both_known,
        "known_matches": known_matches,
        "known_rate": known_matches / both_known if both_known else None,
    }


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "results" / "ai_review.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    print(data["scope"])
    for field, cells in data["cells"].items():
        print(field, json.dumps(agreement(cells, data["runs"])))
    for arm, counts in data["by_condition"].items():
        print(arm, json.dumps(counts))
