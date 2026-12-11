"""Archive aggregate evaluation results into versioned results/ and generate publication SVG figures."""

from __future__ import annotations

from datetime import datetime, timezone
import html
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = REPO_ROOT / "runs"
RESULTS_DIR = REPO_ROOT / "results"
FIGURES_DIR = RESULTS_DIR / "figures"

# Validated light-mode palette from dataviz reference palette.md
SURFACE = "#ffffff"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID_COLOR = "#e5e7eb"
AXIS_COLOR = "#cbd5e1"
BLUE = "#257de0"      # Slot 1
ORANGE = "#f47230"    # Slot 2
AQUA = "#00b894"      # Slot 3
MUTED_BAR = "#94a3b8"


def git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def archive_results() -> dict[str, Any]:
    """Copy aggregate comparison JSON/MD (no evaluator gold labels) into versioned results/."""
    suites = [
        ("pilot10-v2", RUNS_DIR / "pilot10", "LongMemEval_S cleaned (pilot-10 dev subset, n=10)", "deepseek-chat (actual: deepseek-flash)", "deepseek-flash (protocol_variant)", "8 items / 8000 chars"),
        ("stress-v1", RUNS_DIR / "stress", "Controlled Cross-Role Update/No-Update Stress Suite (10 pairs = 20 episodes)", "deepseek-chat (actual: deepseek-flash)", "deterministic offline scorer", "2 items / 600 chars"),
        ("rq3-budget-v1", RUNS_DIR / "rq3_budget", "RQ3 Budget Sensitivity on LongMemEval pilot-10 (n=10)", "deepseek-chat (actual: deepseek-flash)", "deepseek-flash (protocol_variant)", "2/2k, 4/4k, 8/8k"),
    ]
    registry_entries = []
    loaded: dict[str, Any] = {}
    commit = git_head()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for eval_id, src_dir, dataset, model, judge, budget in suites:
        dst_dir = RESULTS_DIR / eval_id
        dst_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("comparison.json", "comparison.md"):
            src = src_dir / fname
            if not src.is_file():
                raise FileNotFoundError(f"Missing expected artifact: {src}")
            shutil.copy2(src, dst_dir / fname)
        loaded[eval_id] = json.loads((dst_dir / "comparison.json").read_text(encoding="utf-8"))
        registry_entries.append({
            "eval_id": eval_id,
            "archived_date": now,
            "git_commit": commit,
            "dataset": dataset,
            "answer_model": model,
            "judge": judge,
            "budget": budget,
            "summary_json": f"results/{eval_id}/comparison.json",
            "summary_md": f"results/{eval_id}/comparison.md",
            "status": "archived",
        })

    registry = {
        "schema_version": 1,
        "updated_at": now,
        "entries": registry_entries,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "eval-registry.json").write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return loaded


def _svg_wrap(width: int, height: int, body: list[str]) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img">\n'
        f'<style>text{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;}}</style>\n'
        f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def plot_fig1_pilot10(pilot10_data: dict[str, Any]) -> Path:
    """Horizontal bar chart: LongMemEval pilot-10 accuracy across baselines, EviRecall v3+Jev, and ablations."""
    order = [
        ("evirecall-v3-jev", "EviRecall v3 + Jev", BLUE),
        ("evirecall-v3", "EviRecall v3 (DeepSearch)", AQUA),
        ("evirecall-full", "EviRecall v2 (base)", "#6aabf1"),
        ("bm25", "BM25 (SQLite FTS5)", MUTED_BAR),
        ("evirecall-no-validity", "Ablation: -validity", ORANGE),
        ("tiered-summary", "Tiered Summary", MUTED_BAR),
        ("evirecall-no-recovery", "Ablation: -recovery", ORANGE),
        ("recent-history", "Recent History", MUTED_BAR),
    ]
    by_cond = {c["condition"]: c for c in pilot10_data["conditions"]}
    order = [item for item in order if item[0] in by_cond]

    w, h = 720, 440
    left, right, top, bottom = 195, 650, 74, 378
    chart_w = right - left
    bar_h = 24
    gap = 14
    body: list[str] = [
        f'<text x="24" y="32" font-size="16" font-weight="600" fill="{TEXT_PRIMARY}">LongMemEval pilot-10: Overall Accuracy by Memory Condition</text>',
        f'<text x="24" y="52" font-size="12" fill="{TEXT_SECONDARY}">Fixed DeepSeek answer model; budget = 8 items / 8,000 chars (n = 10 dev questions)</text>',
    ]

    # Vertical gridlines 0% .. 100%
    for pct in (0, 20, 40, 60, 80, 100):
        x = left + chart_w * (pct / 100.0)
        stroke = AXIS_COLOR if pct == 0 else GRID_COLOR
        body.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{bottom}" stroke="{stroke}" stroke-width="1"/>')
        body.append(f'<text x="{x:.1f}" y="{bottom + 18}" text-anchor="middle" font-size="11" fill="{TEXT_SECONDARY}">{pct}%</text>')

    for idx, (key, label, color) in enumerate(order):
        rec = by_cond[key]
        acc = (rec["accuracy"] or 0.0) * 100.0
        y = top + idx * (bar_h + gap)
        bw = max(2.0, chart_w * (acc / 100.0)) if acc > 0 else 0.0
        body.append(f'<text x="{left - 12}" y="{y + bar_h/2 + 4:.1f}" text-anchor="end" font-size="12" fill="{TEXT_PRIMARY}">{html.escape(label)}</text>')
        if bw > 0:
            # 4px rounded right data-end, anchored flat to left baseline
            r = min(4.0, bw / 2.0)
            path = (
                f"M {left:.1f} {y:.1f} L {left + bw - r:.1f} {y:.1f} "
                f"Q {left + bw:.1f} {y:.1f} {left + bw:.1f} {y + r:.1f} "
                f"L {left + bw:.1f} {y + bar_h - r:.1f} "
                f"Q {left + bw:.1f} {y + bar_h:.1f} {left + bw - r:.1f} {y + bar_h:.1f} "
                f"L {left:.1f} {y + bar_h:.1f} Z"
            )
            body.append(f'<path d="{path}" fill="{color}"/>')
        cost_str = f"${rec['exec_cost_usd']:.4f}" if rec["exec_cost_usd"] is not None else "n/a"
        lbl_x = left + bw + 8
        body.append(
            f'<text x="{lbl_x:.1f}" y="{y + bar_h/2 + 4:.1f}" font-size="12" font-weight="500" fill="{TEXT_PRIMARY}">'
            f'{acc:.0f}% ({rec["correct"]}/{rec["planned"]}) · {cost_str}</text>'
        )

    body.append(
        f'<text x="24" y="{h - 14}" font-size="11" fill="{TEXT_SECONDARY}">'
        'Caveat: n = 10 pilot subset; judge = deepseek-flash (protocol variant). EviRecall v1 over-invalidation reference: 10% (1/10).</text>'
    )
    out = FIGURES_DIR / "fig1_pilot10_ablation.svg"
    out.write_text(_svg_wrap(w, h, body), encoding="utf-8")
    return out


def plot_fig2_cross_role(stress_data: list[dict[str, Any]]) -> Path:
    """Grouped vertical bar chart: Update Recovery Rate vs Stale-Use Rate on controlled cross-role suite."""
    order = [
        ("stress-recent-history", "Recent\nHistory"),
        ("stress-bm25", "BM25"),
        ("stress-tiered-summary", "Tiered\nSummary"),
        ("stress-evirecall-no-validity", "EviRecall\n-validity"),
        ("stress-evirecall-no-recovery", "EviRecall\n-recovery"),
        ("stress-evirecall-full", "EviRecall\nFull"),
    ]
    by_cond = {r["condition"]: r for r in stress_data}

    w, h = 720, 380
    left, right, top, bottom = 58, 690, 96, 296
    chart_w = right - left
    chart_h = bottom - top
    group_w = chart_w / len(order)
    bar_w = 24
    bar_gap = 4

    body: list[str] = [
        f'<text x="24" y="30" font-size="16" font-weight="600" fill="{TEXT_PRIMARY}">Controlled Cross-Role Stress Suite: Recovery vs Stale-Use Rate</text>',
        f'<text x="24" y="49" font-size="12" fill="{TEXT_SECONDARY}">10 update scenarios with post-update Planner &amp; Executor stale repetition (budget = 2 items / 600 chars)</text>',
        # Legend row (>= 2 series)
        f'<rect x="24" y="64" width="12" height="12" rx="2" fill="{BLUE}"/>',
        f'<text x="42" y="74" font-size="12" fill="{TEXT_PRIMARY}">Update Recovery Rate (higher is better)</text>',
        f'<rect x="295" y="64" width="12" height="12" rx="2" fill="{ORANGE}"/>',
        f'<text x="313" y="74" font-size="12" fill="{TEXT_PRIMARY}">Stale-Use Rate (lower is better)</text>',
    ]

    for pct in (0, 20, 40, 60, 80, 100):
        y = bottom - chart_h * (pct / 100.0)
        stroke = AXIS_COLOR if pct == 0 else GRID_COLOR
        body.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{stroke}" stroke-width="1"/>')
        body.append(f'<text x="{left - 10}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{TEXT_SECONDARY}">{pct}%</text>')

    for idx, (key, label) in enumerate(order):
        rec = by_cond[key]
        rec_pct = rec["recovery_rate"] * 100.0
        stale_pct = rec["stale_use_rate"] * 100.0
        cx = left + group_w * (idx + 0.5)
        x1 = cx - bar_w - bar_gap / 2.0
        x2 = cx + bar_gap / 2.0

        for bx, val, col in ((x1, rec_pct, BLUE), (x2, stale_pct, ORANGE)):
            bh = chart_h * (val / 100.0)
            by = bottom - bh
            if bh > 0:
                r = min(4.0, bh / 2.0)
                path = (
                    f"M {bx:.1f} {bottom:.1f} L {bx:.1f} {by + r:.1f} "
                    f"Q {bx:.1f} {by:.1f} {bx + r:.1f} {by:.1f} "
                    f"L {bx + bar_w - r:.1f} {by:.1f} "
                    f"Q {bx + bar_w:.1f} {by:.1f} {bx + bar_w:.1f} {by + r:.1f} "
                    f"L {bx + bar_w:.1f} {bottom:.1f} Z"
                )
                body.append(f'<path d="{path}" fill="{col}"/>')
            body.append(
                f'<text x="{bx + bar_w/2:.1f}" y="{max(top - 4, by - 5):.1f}" text-anchor="middle" '
                f'font-size="10.5" font-weight="500" fill="{TEXT_PRIMARY}">{val:.0f}%</text>'
            )

        for li, part in enumerate(label.split("\n")):
            body.append(
                f'<text x="{cx:.1f}" y="{bottom + 18 + li*14}" text-anchor="middle" font-size="11.5" fill="{TEXT_PRIMARY}">{html.escape(part)}</text>'
            )

    body.append(
        f'<text x="24" y="{h - 14}" font-size="11" fill="{TEXT_SECONDARY}">'
        'Custom controlled stress suite (distinct from official LongMemEval/STALE). All 6 conditions scored 10/10 (100%) on matched No-Update controls.</text>'
    )
    out = FIGURES_DIR / "fig2_cross_role_stress.svg"
    out.write_text(_svg_wrap(w, h, body), encoding="utf-8")
    return out


def plot_fig3_rq3_budget(rq3_data: list[dict[str, Any]]) -> Path:
    """Line chart: Accuracy vs Retrieval Budget for BM25 vs EviRecall on pilot-10 (single y-axis)."""
    budgets = [2, 4, 8]
    budget_labels = {2: "2 items / 2k chars", 4: "4 items / 4k chars", 8: "8 items / 8k chars"}
    series_spec = [
        ("evirecall-full", "EviRecall (Full v2)", BLUE),
        ("bm25", "BM25 (FTS5)", ORANGE),
    ]
    lookup = {(r["method"], r["max_items"]): r for r in rq3_data}

    w, h = 720, 360
    left, right, top, bottom = 62, 600, 92, 286
    chart_w = right - left
    chart_h = bottom - top
    x_pos = {2: left + 50, 4: left + chart_w * 0.5, 8: right - 40}

    body: list[str] = [
        f'<text x="24" y="30" font-size="16" font-weight="600" fill="{TEXT_PRIMARY}">RQ3: Accuracy Across Retrieval Budgets (LongMemEval pilot-10)</text>',
        f'<text x="24" y="49" font-size="12" fill="{TEXT_SECONDARY}">BM25 vs EviRecall under identical DeepSeek answer model (n = 10); cost noted per point</text>',
        f'<line x1="24" y1="69" x2="44" y2="69" stroke="{BLUE}" stroke-width="2.5"/>',
        f'<circle cx="34" cy="69" r="4" fill="{BLUE}" stroke="{SURFACE}" stroke-width="1.5"/>',
        f'<text x="52" y="73" font-size="12" fill="{TEXT_PRIMARY}">EviRecall (Full v2)</text>',
        f'<line x1="190" y1="69" x2="210" y2="69" stroke="{ORANGE}" stroke-width="2.5"/>',
        f'<circle cx="200" cy="69" r="4" fill="{ORANGE}" stroke="{SURFACE}" stroke-width="1.5"/>',
        f'<text x="218" y="73" font-size="12" fill="{TEXT_PRIMARY}">BM25 (SQLite FTS5)</text>',
    ]

    for pct in (0, 20, 40, 60, 80, 100):
        y = bottom - chart_h * (pct / 100.0)
        stroke = AXIS_COLOR if pct == 0 else GRID_COLOR
        body.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{stroke}" stroke-width="1"/>')
        body.append(f'<text x="{left - 10}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{TEXT_SECONDARY}">{pct}%</text>')

    for b in budgets:
        x = x_pos[b]
        body.append(f'<text x="{x:.1f}" y="{bottom + 20}" text-anchor="middle" font-size="11.5" fill="{TEXT_PRIMARY}">{budget_labels[b]}</text>')

    for method, label, color in series_spec:
        pts = []
        for b in budgets:
            rec = lookup[(method, b)]
            x = x_pos[b]
            y = bottom - chart_h * rec["accuracy"]
            pts.append((x, y, rec))
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)
        body.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{poly}"/>')
        for x, y, rec in pts:
            body.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{color}" stroke="{SURFACE}" stroke-width="2"/>')
            # Offset overlapping 40% labels cleanly above/below
            dy = -12 if method == "evirecall-full" else 20
            if rec["max_items"] == 4 and method == "bm25":
                dy = -12
            elif rec["max_items"] == 4 and method == "evirecall-full":
                dy = 20
            body.append(
                f'<text x="{x:.1f}" y="{y + dy:.1f}" text-anchor="middle" font-size="11" fill="{TEXT_PRIMARY}">'
                f'{rec["accuracy"]*100:.0f}% (${rec["exec_cost_usd"]:.4f})</text>'
            )
        end_x, end_y, _ = pts[-1]
        body.append(
            f'<text x="{end_x + 12:.1f}" y="{end_y + 4:.1f}" font-size="11.5" font-weight="600" fill="{TEXT_PRIMARY}">{html.escape(label)}</text>'
        )

    body.append(
        f'<text x="24" y="{h - 14}" font-size="11" fill="{TEXT_SECONDARY}">'
        'Caveat: n = 10 pilot subset; single y-axis shows accuracy, parenthetical figures show total 10-question execution cost (USD).</text>'
    )
    out = FIGURES_DIR / "fig3_rq3_budget_curve.svg"
    out.write_text(_svg_wrap(w, h, body), encoding="utf-8")
    return out


def main() -> None:
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    loaded = archive_results()
    f1 = plot_fig1_pilot10(loaded["pilot10-v2"])
    f2 = plot_fig2_cross_role(loaded["stress-v1"])
    f3 = plot_fig3_rq3_budget(loaded["rq3-budget-v1"])
    print("Archived results into:", RESULTS_DIR)
    print("Generated figures:", f1.name, f2.name, f3.name)


if __name__ == "__main__":
    main()
