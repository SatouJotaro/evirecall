"""Standalone English poster panel from paired.json. Optional dependency: Matplotlib."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

HERE = Path(__file__).resolve().parent
d = json.loads((HERE.parent / "results/paired.json").read_text(encoding="utf-8"))
ink = "#122F43"
slate = "#445F70"
teal = "#006E68"
rust = "#AD4424"
rule = "#CFDDE3"
plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "path", "svg.hashsalt": "wp2"})
fig = plt.figure(figsize=(12.7, 6.95), facecolor="white")


def t(x, y, s, size=12, c=ink, w="normal", a="left"):
    fig.text(x, y, s, fontsize=size, color=c, weight=w, ha=a, va="center")


def h(x, z, y):
    fig.add_artist(Line2D([x, z], [y, y], transform=fig.transFigure, color=rule, lw=1.1))


t(0.031, 0.946, "STALE    /    PAIRED RESULTS", 11, teal, "bold")
t(0.969, 0.946, "400 scenarios     ·     1,200 questions     ·     No Jev", 11, slate, a="right")
h(0.031, 0.969, 0.908)
t(0.031, 0.851, "With raw evidence, PA rises while SR and PR fall", 21, ink, "bold")
t(
    0.031,
    0.794,
    "EviRecall minus the summary-only ablation, in percentage points. Lines show 95% paired bootstrap intervals.",
    12,
    slate,
)
t(0.031, 0.718, "QUESTION TYPE", 10, slate, "bold")
t(0.495, 0.718, "CHANGE IN ACCURACY", 10, slate, "bold", "center")
t(0.771, 0.718, "POINTS", 10, slate, "bold", "right")
t(0.966, 0.718, "CORRECT    OFF → ON", 10, slate, "bold", "right")
ax = fig.add_axes([0.291, 0.377, 0.409, 0.309])
ax.set_xlim(-16, 16)
ax.set_ylim(-0.5, 2.5)
ax.set_yticks([])
for s in ax.spines.values():
    s.set_visible(False)
ax.set_xticks(range(-15, 16, 5))
ax.tick_params(axis="x", labelsize=11, colors=slate, length=0, pad=6)
for v in range(-15, 16, 5):
    ax.axvline(v, color="#7F97A3" if v == 0 else rule, lw=1.3 if v == 0 else 0.8, zorder=0)
for y, (dim, title) in zip(
    [2, 1, 0], [("SR", "State resolution"), ("PR", "Premise resistance"), ("PA", "Policy adaptation")]
):
    r = d["by_dimension"][dim]
    c = teal if r["pp"] > 0 else rust
    lo, hi = d["ci95_pp"][dim]
    ax.plot([lo, hi], [y, y], c=c, lw=3, solid_capstyle="round")
    ax.scatter([r["pp"]], [y], s=117, color=c, zorder=3)
    ly = 0.377 + 0.309 * (y + 0.5) / 3
    t(0.031, ly, dim, 14, c, "bold")
    t(0.078, ly, title, 13.2)
    t(0.771, ly, format(r["pp"], "+.2f").replace("-", "−"), 14.6, c, "bold", "right")
    t(0.966, ly, f"{r['off_correct']}  →  {r['on_correct']}", 14, ink, a="right")
h(0.031, 0.969, 0.314)
t(0.031, 0.267, "WHERE THE NET CHANGES OCCURRED", 10, slate, "bold")
for x, title, key, total, c in [
    (
        0.031,
        "SR + PR   /   Only the old statement now matches",
        d["combined_sr_pr"]["focus"],
        sum(d["by_dimension"][i]["net"] for i in ("SR", "PR")),
        rust,
    ),
    (
        0.521,
        "PA   /   Gained the complete update",
        d["by_dimension"]["PA"]["focus"],
        d["by_dimension"]["PA"]["net"],
        teal,
    ),
]:
    t(x, 0.211, title, 12.5, c, "bold")
    t(
        x,
        0.157,
        f"{key['n']} questions      {key['off_correct']} → {key['on_correct']} correct      {abs(key['net'])} of {abs(total)} net "
        + ("gains" if total > 0 else "losses"),
        12.1,
    )
h(0.031, 0.969, 0.112)
t(
    0.031,
    0.077,
    "Exploratory groups use complete reference statements matched in replayed first retrievals. Later search and verification",
    10.6,
    slate,
)
t(
    0.031,
    0.044,
    "also vary between settings. The matches do not establish which evidence the model used.",
    10.6,
    slate,
)
for ext in ("png", "svg"):
    fig.savefig(HERE / ("STALE-poster." + ext), dpi=240, metadata={"Date": None})
plt.close(fig)

# Matplotlib appends spaces to SVG path segments. Keep regenerated output stable for Git.
svg = HERE / "STALE-poster.svg"
lines = svg.read_text(encoding="utf-8").splitlines()
svg.write_text("\n".join(line.rstrip() for line in lines) + "\n", encoding="utf-8")
