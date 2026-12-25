"""Reconstruct report Table 2 from the published aggregate transition counts. No private logs."""

import argparse
import json
from pathlib import Path

WP2 = Path(__file__).resolve().parents[1]


def total(cells, dims, stage, marker=None):
    rows = [
        counts
        for d in dims
        for k, counts in cells[d][stage].items()
        if marker is None or k == marker
    ]
    if not rows or any(
        len(row) != 4 or any(type(n) is not int or n < 0 for n in row) for row in rows
    ):
        raise ValueError("Missing or malformed score cells")
    wrong, gains, losses, correct = (sum(group) for group in zip(*rows))
    return (
        wrong + gains + losses + correct,
        losses + correct,
        gains + correct,
        losses,
        gains,
        gains - losses,
    )


def render(archive):
    lines = []
    for group, dims, label in (
        ("SR_PR", ("SR", "PR"), "SR/PR switch to matching only the old fact"),
        ("PA", ("PA",), "PA gains a match to the update"),
    ):
        for key in (None, "10"):
            subset = "all" if key is None else "marker_disappears"
            for stage, tag in (("final", "final"), ("first", "confirmed_first")):
                cells = total(archive["cells"], dims, stage, key)
                expected = archive["focus"][group][tag][subset]
                if cells != tuple(
                    expected[k]
                    for k in ("n", "off_correct", "on_correct", "losses", "wins", "net")
                ):
                    raise ValueError(f"Cell mismatch for {group} {stage} {key}")
            title = label if key is None else r"\quad Of these, marker disappears"
            lines.append(
                " & ".join([title, *map(str, cells[:-1]), f"${cells[-1]:+d}$"]) + r" \\"
            )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", type=Path, help="Check the LaTeX report supplied at this path"
    )
    args = parser.parse_args()
    text = render(
        json.loads((WP2 / "results/run_audit.json").read_text(encoding="utf-8"))
    )
    if args.check and text not in args.check.read_text(encoding="utf-8"):
        raise SystemExit("Table 2 differs from the WP2 cross-tabulation")
    print(text)
