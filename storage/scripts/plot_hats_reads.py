"""Plot genesis/hats-reads S3 results (Perlmutter -> sdfdatas3) with a POSIX comparison.

Usage: uv run --with matplotlib python storage/scripts/plot_hats_reads.py [results_dir] [out_dir]
POSIX reference: lincc-frameworks/notebooks_lf lsdb_sdf_stress_benchmarks/04_lsdb_read_path (README, recorded
results on sdfiana033, warm cache, same catalog and 4 columns).
"""
import glob, json, os, statistics, sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
RES = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "results")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "..", "scenarios", "genesis", "hats-reads", "figures")

# 192 partitions, wall seconds over POSIX on S3DF (04_lsdb_read_path README).
POSIX_192 = {"lsdb": 4.0, "pyarrow": 2.7}

READERS = ["lsdb", "npd_direct", "pa_arrow_native", "pa_arrow_ranges"]
LABEL = {"lsdb": "lsdb", "npd_direct": "nested-pandas", "pa_arrow_native": "pyarrow native S3",
         "pa_arrow_ranges": "pyarrow + fsspec ranges"}
COLOR = dict(zip(READERS, ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]))
INK, MUTED = "#0b0b0b", "#52514e"

plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                     "ytick.color": MUTED, "axes.grid": True, "grid.color": "#e5e4e0",
                     "grid.linewidth": 0.8, "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb"})

recs = [json.load(open(f)) for f in sorted(glob.glob(f"{RES}/*.json"))]
hats = [r for r in recs if r.get("scenario") == "genesis/hats-reads" and r["primary"]["unit"] == "Gbps"]


def variant(r):
    n = r["name"]
    return "ceiling" if n.startswith("hats.ceiling") else r["params"].get("variant")


def med(vals):
    return statistics.median(vals), min(vals), max(vals)


os.makedirs(OUT, exist_ok=True)

# 1. thread sweep, 64 partitions, GPU node
sweep = defaultdict(list)
for r in hats:
    if r["tags"]["client"] != "nersc-perlmutter-gpu":
        continue
    v = variant(r)
    if v in READERS and r["params"].get("partitions") == 64 or v == "ceiling":
        sweep[(v, r["params"]["threads"])].append(r["primary"]["value"])

fig, ax = plt.subplots(figsize=(8, 4.8))
for v in READERS + ["ceiling"]:
    ts = sorted(t for (vv, t) in sweep if vv == v)
    m = [med(sweep[(v, t)]) for t in ts]
    style = dict(color=MUTED, ls="--", lw=2) if v == "ceiling" else dict(color=COLOR[v], lw=2)
    ax.plot(ts, [x[0] for x in m], marker="o", ms=7, label="raw ranged GET (no decode)" if v == "ceiling" else LABEL[v], **style)
    ax.fill_between(ts, [x[1] for x in m], [x[2] for x in m], color=style["color"], alpha=0.12, lw=0)
ax.set_xscale("log", base=2)
ax.set_xticks([1, 4, 8, 16, 32], ["1", "4", "8", "16", "32"])
ax.set_xlabel("client threads")
ax.set_ylabel("Gbps (compressed column bytes / wall time)")
ax.set_ylim(0)
ax.set_title("HATS Gaia DR3, 64 partitions, 4 columns: Perlmutter GPU node -> SLAC S3\nmedian of repeats, band = min-max",
             loc="left", fontsize=11, color=INK)
ax.legend(frameon=False, fontsize=9)
fig.tight_layout()
fig.savefig(f"{OUT}/1_s3_threads_sweep.png", dpi=160)

# 2. partition count: 16 (CPU node, t4), 64 (GPU node, t8), 192 (GPU node, t8)
pick = {16: ("nersc-perlmutter", 4), 64: ("nersc-perlmutter-gpu", 8), 192: ("nersc-perlmutter-gpu", 8)}
parts = defaultdict(list)
for r in hats:
    v, p = variant(r), r["params"].get("partitions")
    if v in READERS and p in pick and (r["tags"]["client"], r["params"].get("threads")) == pick[p]:
        parts[(v, p)].append(r["primary"]["value"])

fig, ax = plt.subplots(figsize=(8, 4.8))
w = 0.2
for i, v in enumerate(READERS):
    for j, p in enumerate(pick):
        if (v, p) not in parts:
            continue
        m, lo, hi = med(parts[(v, p)])
        x = j + (i - 1.5) * (w + 0.02)
        ax.bar(x, m, w, color=COLOR[v], label=LABEL[v] if j == 0 or (v, 16) not in parts and j == 1 else None)
        ax.errorbar(x, m, yerr=[[m - lo], [hi - m]], color=INK, lw=1, capsize=3)
        ax.text(x, m + 0.1, f"{m:.1f}", ha="center", va="bottom", fontsize=8, color=MUTED)
ax.set_xticks(range(len(pick)), ["16 partitions\n(CPU node, 4 thr)\n~0.6 GB",
                                  "64 partitions\n(GPU node, 8 thr)\n~2.0 GB",
                                  "192 partitions\n(GPU node, 8 thr)\n~5.9 GB"])
ax.set_ylabel("Gbps")
ax.set_title("Throughput vs number of HATS partitions read over S3 (Perlmutter -> SLAC)",
             loc="left", fontsize=11, color=INK)
ax.legend(frameon=False, fontsize=9)
fig.tight_layout()
fig.savefig(f"{OUT}/2_s3_partitions.png", dpi=160)

# 3. where the time goes: raw object GET vs HATS readers (best thread count, 64 partitions)
warp = defaultdict(list)
for r in recs:
    if r["name"].startswith("read.gaia-objects.c"):
        warp[int(r["name"].rsplit(".c", 1)[1])].append(r["primary"]["value"])
best = {v: max(med(sweep[(v, t)])[0] for (vv, t) in sweep if vv == v) for v in READERS + ["ceiling"]}

labels = [f"raw S3 GET, {c} conc." for c in sorted(warp)] + ["ranged GET (no decode)"] + [LABEL[v] for v in READERS]
s3 = [med(warp[c])[0] for c in sorted(warp)] + [best["ceiling"]] + [best[v] for v in READERS]
colors = [MUTED] * (len(warp) + 1) + [COLOR[v] for v in READERS]

fig, ax = plt.subplots(figsize=(8, 5))
y = list(range(len(labels)))[::-1]
h = 0.7
ax.barh([k for k in y], s3, h, color=colors, label="S3 (Perlmutter -> SLAC)")
for k, val in zip(y, s3):
    ax.text(val + 0.5, k, f"{val:.1f}", va="center", fontsize=8, color=MUTED)
ax.set_yticks(y, labels, fontsize=9)
ax.set_xlabel("Gbps (best thread count)")
ax.set_title("The network path is not the limit: whole-object GETs reach ~45-50 Gbps,\n"
             "HATS column reads top out at 3-7 Gbps on the client", loc="left", fontsize=11, color=INK)
ax.grid(axis="y", visible=False)
fig.tight_layout()
fig.savefig(f"{OUT}/3_s3_vs_raw.png", dpi=160)

for v in READERS + ["ceiling"]:
    print(f"{v:16s} best {best[v]:.2f} Gbps")
for c in sorted(warp):
    print(f"warp c{c:<4d} median {med(warp[c])[0]:.1f} Gbps")

# 4. one view: POSIX on S3DF vs S3 gateway from Perlmutter vs raw GETs, 192 partitions, Gbps
need_192 = next(r["metrics"]["need_mb"] for r in hats if r["params"].get("partitions") == 192 and "need_mb" in r["metrics"])
gb = lambda s: need_192 * 8 / s / 1e3
s3g = {v: med([r["primary"]["value"] for r in hats if r["params"].get("partitions") == 192 and variant(r) == v])[0]
       for v in ("lsdb", "npd_direct", "pa_arrow_native")}
PATH = {"posix": ("POSIX on S3DF (sdfiana033, warm cache)", "#1baf7a"),
        "s3": ("S3 gateway from Perlmutter, HATS readers", "#2a78d6"),
        "raw": ("S3 gateway from Perlmutter, whole-object GETs", MUTED)}
rows = [("lsdb", gb(POSIX_192["lsdb"]), "posix"), ("pyarrow", gb(POSIX_192["pyarrow"]), "posix"),
        ("lsdb", s3g["lsdb"], "s3"), ("nested-pandas", s3g["npd_direct"], "s3"),
        ("pyarrow, native S3 client", s3g["pa_arrow_native"], "s3"),
        ("whole objects, 64 streams (warp)", med(warp[64])[0], "raw")]
fig, ax = plt.subplots(figsize=(8, 4.4))
y = list(range(len(rows)))[::-1]
seen = set()
for k, (lab, val, path) in zip(y, rows):
    name, col = PATH[path]
    ax.barh(k, val, 0.68, color=col, label=None if path in seen else name)
    seen.add(path)
    ax.text(val + 0.6, k, f"{val:.1f}", va="center", fontsize=9, color=INK)
ax.set_yticks(y, [r[0] for r in rows], fontsize=9)
ax.set_xlabel("Gbps (4-column bytes / wall time; warp row: whole-object bytes)")
ax.grid(axis="y", visible=False)
ax.set_title(f"Gaia DR3, 192 partitions, 4 columns (~{need_192 / 1e3:.1f} GB)", loc="left", fontsize=11, color=INK)
ax.legend(frameon=False, fontsize=8.5, loc="upper right")
fig.tight_layout()
fig.savefig(f"{OUT}/4_posix_s3_raw_192.png", dpi=160)
for lab, val, path in rows:
    print(f"fig5 {path:5s} {lab:28s} {val:.1f} Gbps")
print("wrote", OUT)
