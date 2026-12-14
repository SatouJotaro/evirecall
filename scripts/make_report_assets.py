"""Build every figure and table of the report and poster from `docs/results/`.

`--diagnose` first recomputes the two diagnostics files from the local `runs/` ledgers (needed only once).
Needs matplotlib, unlike the rest of the repository.

Usage:
    python scripts/make_report_assets.py [--diagnose]
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULTS = REPO_ROOT / "docs" / "results"
FIGURES = REPO_ROOT / "docs" / "figures"
TABLES = REPO_ROOT / "docs" / "report"
DIMS = ("dim1", "dim2", "dim3")
DIM_NAMES = ("State\nresolution", "Premise\nresistance", "Policy\nadaptation")
BLUE, ORANGE, AQUA, GREY = "#257de0", "#f47230", "#00b894", "#b4b4b4"
INK, MUTED = "#191919", "#666666"

# label, LongMemEval condition, STALE condition
ROWS = (
    ("Recent history", "recent-history", "recent-history"),
    ("BM25", "bm25", "bm25"),
    ("BM25, repeated run", "bm25-smurfs", "bm25-smurfs"),
    ("Tiered summary", "tiered-summary", "tiered-summary"),
    ("EviRecall", "evirecall-no-jev", "evirecall"),
    ("EviRecall + Jev gate", "evirecall-full", "evirecall-jev"),
    ("− validity signals", "evirecall-validity-only-off", "evirecall-validity-only-off"),
    ("− raw evidence", "evirecall-no-recovery", "evirecall-no-recovery"),
    ("− DeepSearch", "evirecall-no-deepsearch", None),
)
# label, (LongMemEval pair), (STALE pair)
EFFECTS = (
    ("EviRecall vs. BM25", ("evirecall-no-jev", "bm25"), ("evirecall", "bm25")),
    ("Validity signals", ("evirecall-no-jev", "evirecall-validity-only-off"),
     ("evirecall", "evirecall-validity-only-off")),
    ("Raw evidence", ("evirecall-no-jev", "evirecall-no-recovery"), ("evirecall", "evirecall-no-recovery")),
    ("DeepSearch", ("evirecall-no-jev", "evirecall-no-deepsearch"), None),
    ("Jev gate", ("evirecall-full", "evirecall-no-jev"), ("evirecall-jev", "evirecall")),
)


def load(name: str) -> dict[str, Any]:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def rows_of(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def diagnose() -> None:
    from evirecall.evaluation.errors import _ABSTAIN_RE, analyze_longmemeval_run

    runs = REPO_ROOT / "runs"
    refs = REPO_ROOT / "data/processed/longmemeval-s-split/evaluator/test/references.jsonl"
    lme = {}
    for _, name, _ in ROWS:
        a = analyze_longmemeval_run(runs / "test102-bohrium" / name, runs / "test102-bohrium" / f"{name}-judge", refs)
        finished = [c for c in rows_of(runs / "test102-bohrium" / name / "calls.jsonl")
                    if c["event"] == "call.finished"]
        calls = [c for c in finished if c["status"] == "completed"]
        by_operation: dict[str, dict[str, int]] = defaultdict(lambda: {"requests": 0, "failed": 0, "input_tokens": 0})
        for c in finished:
            row = by_operation[c["operation"]]
            row["requests"] += 1
            row["failed"] += int(c["status"] != "completed")
            row["input_tokens"] += (c["usage"] or {}).get("input_tokens") or 0
        lme[name] = {k: a[k] for k in ("correct", "gold_session_recall_any", "gold_session_recall_all",
                                       "error_buckets", "role_stats")}
        lme[name]["input_tokens"] = sum((c["usage"] or {}).get("input_tokens") or 0 for c in calls)
        lme[name]["by_operation"] = dict(by_operation)
    (RESULTS / "test102-diagnostics.json").write_text(json.dumps(lme, indent=2) + "\n", encoding="utf-8")

    stale: dict[str, Any] = {}
    shards = sorted((runs / "stale400").glob("s[0-9][0-9]"))
    for _, _, name in ROWS:
        if name is None:
            continue
        by: dict[str, dict[str, list[int]]] = {q: defaultdict(lambda: [0, 0]) for q in DIMS}
        declined: Counter[str] = Counter()
        declined_passed: Counter[str] = Counter()
        for shard in shards:
            answers = {r["task_id"]: r for r in rows_of(shard / name / "results.jsonl")}
            for j in rows_of(shard / f"{name}-judge" / "judgments.jsonl"):
                for q in DIMS:
                    hit = j["evidence_recall"][q]
                    found = ("both" if hit["both_hit"] else "new_only" if hit["new_hit"]
                             else "old_only" if hit["old_hit"] else "none")
                    by[q][found][0] += int(j[f"{q}_eval"]["pass"])
                    by[q][found][1] += 1
                    says_so = bool(_ABSTAIN_RE.search(answers[f"{j['scenario_id']}-{q}"]["prediction"] or ""))
                    declined[q] += says_so
                    declined_passed[q] += int(says_so and j[f"{q}_eval"]["pass"])
        stale[name] = {"passed_of_n_by_sessions_found": {q: dict(v) for q, v in by.items()},
                       "says_not_enough_information": dict(declined),
                       "says_not_enough_information_and_passed": dict(declined_passed)}
    (RESULTS / "stale400-diagnostics.json").write_text(json.dumps(stale, indent=2) + "\n", encoding="utf-8")


def effect(data: dict[str, Any], pair: tuple[str, str] | None) -> tuple[float, float, float] | None:
    if pair is None:
        return None
    hit = next(p for p in data["paired"] if (p["condition"], p["reference"]) == pair)
    return 100 * hit["delta"], 100 * hit["delta_ci95"][0], 100 * hit["delta_ci95"][1]


def signed(value: float) -> str:
    return f"{value:+.1f}".replace("-", "−")


def style(ax) -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#cccccc")
    ax.tick_params(length=0, labelcolor=INK)
    ax.set_axisbelow(True)


def fig_accuracy(lme: dict, stale: dict, plt) -> None:
    a = {c["condition"]: (100 * c["accuracy"], *(100 * v for v in c["ci95"])) for c in lme["conditions"]}
    b = {c["condition"]: (100 * c["probe_acc"], *(100 * v for v in c["ci95"])) for c in stale["conditions"]}
    shown = [r for r in ROWS if r[0] != "BM25, repeated run"]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.75), sharey=True, gridspec_kw={"wspace": 0.1})
    for ax, data, col, title, top in ((axes[0], a, 1, "LongMemEval (102 questions)", 100),
                                      (axes[1], b, 2, "STALE (1200 probes, 400 scenarios)", 40)):
        for y, row in enumerate(shown):
            if row[col] is None:
                ax.text(top * 0.015, y, "not run", va="center", color=MUTED, fontsize=7.5)
                continue
            v, lo, hi = data[row[col]]
            ax.barh(y, v, height=0.62, color=BLUE if row[0] == "EviRecall" else GREY)
            ax.plot([lo, hi], [y, y], color=INK, lw=0.9, solid_capstyle="butt")
            ax.text(hi + top * 0.015, y, f"{v:.1f}", va="center", color=INK, fontsize=7.5,
                    fontweight="bold" if row[0] == "EviRecall" else "normal")
        ax.set_xlim(0, top)
        ax.set_title(title, fontsize=8.5, loc="left", color=INK)
        ax.set_xlabel("Accuracy (%), bars show 95% intervals", fontsize=7.5, color=MUTED)
        ax.xaxis.grid(True, color="#ececec", lw=0.7)
        ax.tick_params(labelsize=7.8)
        style(ax)
    axes[0].set_yticks(range(len(shown)), [r[0] for r in shown])
    axes[0].invert_yaxis()
    save(fig, "accuracy", plt)


def fig_effects(lme: dict, stale: dict, plt) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 1.95), sharey=True, sharex=True, gridspec_kw={"wspace": 0.05})
    for ax, data, col, title, color in ((axes[0], lme, 1, "LongMemEval", BLUE), (axes[1], stale, 2, "STALE", ORANGE)):
        for y, row in enumerate(EFFECTS):
            e = effect(data, row[col])
            if e is None:
                ax.text(1.5, y, "not run", va="center", color=MUTED, fontsize=7.5)
                continue
            clear = e[1] > 0 or e[2] < 0
            ax.plot(e[1:], [y, y], color=color, lw=2, solid_capstyle="round")
            ax.plot(e[0], y, "o", ms=6.5, mec=color, mew=1.6, mfc=color if clear else "white")
            ax.text(e[2] + 2, y, signed(e[0]), va="center", fontsize=7.8, color=INK,
                    fontweight="bold" if clear else "normal")
        ax.axvline(0, color="#8a8a8a", lw=0.9)
        ax.set_xlim(-14, 68)
        ax.set_title(title, fontsize=8.5, loc="left", color=INK)
        ax.set_xlabel("Change in accuracy (points)", fontsize=7.5, color=MUTED)
        ax.xaxis.grid(True, color="#ececec", lw=0.7)
        ax.tick_params(labelsize=7.8)
        style(ax)
    axes[0].set_yticks(range(len(EFFECTS)), [r[0] for r in EFFECTS])
    axes[0].set_ylim(len(EFFECTS) - 0.5, -0.5)
    save(fig, "effects", plt)


def fig_stale(stale: dict, diag: dict, plt) -> None:
    by = {c["condition"]: c for c in stale["conditions"]}
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.15), sharey=True, gridspec_kw={"wspace": 0.08, "width_ratios": [1.5, 1]})
    ax, w = axes[0], 0.25
    for k, (name, label, color) in enumerate((("bm25", "BM25", GREY), ("tiered-summary", "Tiered summary", AQUA),
                                              ("evirecall", "EviRecall", BLUE))):
        for i, q in enumerate(DIMS):
            v = 100 * by[name][q]
            ax.bar(i + (k - 1) * w, v, w * 0.92, color=color, label=label if i == 0 else None)
            ax.text(i + (k - 1) * w, v + 1, f"{v:.0f}", ha="center", fontsize=7.2, color=INK)
    ax.set_xticks(range(3), DIM_NAMES)
    ax.set_title("By question type", fontsize=8.5, loc="left", color=INK)
    ax, w = axes[1], 0.34
    for k, (name, label, color) in enumerate((("evirecall-validity-only-off", "Without validity", ORANGE),
                                              ("evirecall", "EviRecall", BLUE))):
        cells = diag[name]["passed_of_n_by_sessions_found"]["dim1"]
        for i, found in enumerate(("both", "old_only")):
            ok, n = cells[found]
            ax.bar(i + (k - 0.5) * w, 100 * ok / n, w * 0.92, color=color, label=label if i == 0 else None)
            ax.text(i + (k - 0.5) * w, 100 * ok / n + 1, f"{100 * ok / n:.0f}", ha="center", fontsize=7.2, color=INK)
    ax.set_xticks(range(2), ["Old and new\nstate retrieved", "Only the old\nstate retrieved"])
    ax.set_title("State resolution, by what was retrieved", fontsize=8.5, loc="left", color=INK)
    for ax in axes:
        ax.set_ylim(0, 58)
        ax.yaxis.grid(True, color="#ececec", lw=0.7)
        ax.tick_params(labelsize=7.6)
        ax.legend(fontsize=7, frameon=False, loc="upper right", ncols=1, handlelength=1, labelspacing=0.25)
        style(ax)
    axes[0].set_ylabel("Accuracy (%)", fontsize=7.5, color=MUTED)
    save(fig, "stale", plt)


def fig_poster(lme: dict, stale: dict, diag: dict, plt) -> None:
    """Half-width versions whose text stays readable on an A1 poster."""
    fig, ax = plt.subplots(figsize=(3.6, 2.55))
    for data, col, label, color, dy in ((lme, 1, "LongMemEval", BLUE, -0.17), (stale, 2, "STALE", ORANGE, 0.17)):
        for y, row in enumerate(EFFECTS):
            e = effect(data, row[col])
            if e is None:
                continue
            clear = e[1] > 0 or e[2] < 0
            ax.plot(e[1:], [y + dy] * 2, color=color, lw=2, solid_capstyle="round", label=label if y == 0 else None)
            ax.plot(e[0], y + dy, "o", ms=5.5, mec=color, mew=1.5, mfc=color if clear else "white")
            ax.text(e[2] + 2, y + dy, signed(e[0]), va="center", fontsize=7.6, color=INK,
                    fontweight="bold" if clear else "normal")
    ax.axvline(0, color="#8a8a8a", lw=0.9)
    ax.set_xlim(-14, 68)
    ax.set_ylim(len(EFFECTS) - 0.5, -0.5)
    ax.set_yticks(range(len(EFFECTS)), [r[0].replace(" vs. ", "\nvs. ") for r in EFFECTS])
    ax.set_xlabel("Change in accuracy (points)", fontsize=7.6, color=MUTED)
    ax.xaxis.grid(True, color="#ececec", lw=0.7)
    ax.tick_params(labelsize=7.8)
    ax.legend(fontsize=7.6, frameon=False, loc="lower right", handlelength=1.2)
    style(ax)
    save(fig, "poster_effects", plt)

    fig, ax = plt.subplots(figsize=(3.6, 1.55))
    w = 0.34
    for k, (name, label, color) in enumerate((("evirecall-validity-only-off", "Without labels", GREY),
                                              ("evirecall", "With labels", ORANGE))):
        cells = diag[name]["passed_of_n_by_sessions_found"]["dim1"]
        for i, found in enumerate(("both", "old_only")):
            ok, n = cells[found]
            ax.barh(i + (k - 0.5) * w, 100 * ok / n, w * 0.9, color=color, label=label if i == 0 else None)
            ax.text(100 * ok / n + 0.8, i + (k - 0.5) * w, f"{100 * ok / n:.0f}%", va="center", fontsize=7.6, color=INK)
    ax.set_yticks(range(2), ["Old and new\nfact found", "Only old\nfact found"])
    ax.invert_yaxis()
    ax.set_xlim(0, 58)
    ax.set_xlabel("Correct on \u201cis this still true?\u201d (%)", fontsize=7.6, color=MUTED)
    ax.xaxis.grid(True, color="#ececec", lw=0.7)
    ax.tick_params(labelsize=7.8)
    ax.legend(fontsize=7.6, frameon=False, loc="lower right", handlelength=1)
    style(ax)
    save(fig, "poster_stale", plt)


def save(fig, name: str, plt) -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / f"{name}.pdf", bbox_inches="tight", pad_inches=0.03, metadata={"CreationDate": None})
    fig.savefig(FIGURES / f"{name}.png", bbox_inches="tight", pad_inches=0.03, dpi=200)
    plt.close(fig)


def tables(lme: dict, stale: dict) -> None:
    a = {c["condition"]: c for c in lme["conditions"]}
    b = {c["condition"]: c for c in stale["conditions"]}
    cell = lambda v, ci: f"{100 * v:.1f} {{\\scriptsize[{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]}}"
    lines = [r"\begin{tabular}{@{}lcrcrrrr@{}}", r"\toprule",
             r" & \multicolumn{2}{c}{LongMemEval} & \multicolumn{5}{c}{STALE} \\",
             r"\cmidrule(lr){2-3}\cmidrule(l){4-8}",
             r"Condition & Accuracy & Req. & Accuracy & SR & PR & PA & Req. \\", r"\midrule"]
    for label, x, y in ROWS:
        if label == "EviRecall" or label.startswith("− val"):
            lines.append(r"\midrule")
        row = a[x]
        out = [label.replace("−", "$-$"), cell(row["accuracy"], row["ci95"]), f"{row['requests'] / row['planned']:.1f}"]
        if y is None:
            out += ["--"] * 5
        else:
            s = b[y]
            out += [cell(s["probe_acc"], s["ci95"]), *(f"{100 * s[q]:.1f}" for q in DIMS),
                    f"{s['requests'] / (3 * s['scenarios']):.1f}"]
        if label == "EviRecall":
            out[0] = r"\textbf{EviRecall}"
        lines.append(" & ".join(out) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (TABLES / "table_main.tex").write_text("% generated by scripts/make_report_assets.py\n" + "\n".join(lines) + "\n",
                                           encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--diagnose", action="store_true")
    if ap.parse_args().diagnose:
        diagnose()
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
                                "pdf.fonttype": 42, "axes.unicode_minus": False})
    import matplotlib.pyplot as plt

    lme, stale = load("test102-bohrium.json"), load("stale400.json")
    fig_accuracy(lme, stale, plt)
    fig_effects(lme, stale, plt)
    fig_stale(stale, load("stale400-diagnostics.json"), plt)
    fig_poster(lme, stale, load("stale400-diagnostics.json"), plt)
    tables(lme, stale)


if __name__ == "__main__":
    main()
