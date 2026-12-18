#!/usr/bin/env python3
"""
10-run cold-process benchmark comparing raw TSV parsing vs precompiled JSON ECO index.
Preserves benchmarks/baseline_results.json untouched; writes to
benchmarks/eco_optimization_results.json and benchmarks/eco_optimization_summary.csv.
"""

import csv
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "benchmarks"
RUNS = 10


def pct(values, p):
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f, c = math.floor(k), math.ceil(k)
    return round(s[int(k)], 3) if f == c else round(s[f] + (s[c] - s[f]) * (k - f), 3)


def summarize(values):
    return {
        "count": len(values),
        "mean_ms": round(statistics.mean(values), 3),
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": pct(values, 95),
        "max_ms": round(max(values), 3),
        "min_ms": round(min(values), 3),
    }


def run_cold_mode(mode: str, runs: int = RUNS) -> dict:
    # 1. Clean timing runs WITHOUT tracemalloc overhead
    fn_name = "load_book_moves_from_tsv" if mode == "tsv" else "load_book_moves"
    time_code = (
        "import json, sys, time\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "t0 = time.perf_counter()\n"
        "import app\n"
        "t1 = time.perf_counter()\n"
        f"book = app.{fn_name}()\n"
        "t2 = time.perf_counter()\n"
        "print(json.dumps({'import_ms': (t1-t0)*1000, 'eco_ms': (t2-t1)*1000, 'total_ms': (t2-t0)*1000, 'positions': len(book)}))\n"
    )
    imp, eco, tot = [], [], []
    positions = 0
    for _ in range(runs):
        out = subprocess.check_output([sys.executable, "-c", time_code], text=True, timeout=60)
        d = json.loads(out.strip().splitlines()[-1])
        imp.append(d["import_ms"])
        eco.append(d["eco_ms"])
        tot.append(d["total_ms"])
        positions = d["positions"]

    # 2. Separate memory measurement WITH tracemalloc (2 runs)
    mem_code = (
        "import json, sys, tracemalloc\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "import app\n"
        "tracemalloc.start()\n"
        f"book = app.{fn_name}()\n"
        "cur_b, peak_b = tracemalloc.get_traced_memory()\n"
        "tracemalloc.stop()\n"
        "print(json.dumps({'cur_mb': cur_b/1048576, 'peak_mb': peak_b/1048576}))\n"
    )
    cur_mbs, peak_mbs = [], []
    for _ in range(2):
        out = subprocess.check_output([sys.executable, "-c", mem_code], text=True, timeout=60)
        d = json.loads(out.strip().splitlines()[-1])
        cur_mbs.append(d["cur_mb"])
        peak_mbs.append(d["peak_mb"])

    return {
        "mode": mode,
        "runs": runs,
        "positions": positions,
        "import": summarize(imp),
        "eco_load": summarize(eco),
        "total_startup": summarize(tot),
        "ram_post_load_mb": round(statistics.mean(cur_mbs), 3),
        "ram_peak_load_mb": round(statistics.mean(peak_mbs), 3),
        "raw_eco_ms": [round(x, 3) for x in eco],
        "raw_total_ms": [round(x, 3) for x in tot],
    }


def main():
    print(f"Running {RUNS} cold subprocesses for OLD (TSV)...")
    old_res = run_cold_mode("tsv", RUNS)
    print("  OLD eco_load:", old_res["eco_load"], "| total:", old_res["total_startup"])

    print(f"Running {RUNS} cold subprocesses for NEW (Precompiled JSON Index)...")
    new_res = run_cold_mode("index", RUNS)
    print("  NEW eco_load:", new_res["eco_load"], "| total:", new_res["total_startup"])

    # Measure index first-time build time (3 runs into temp path)
    build_code = (
        "import json, sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
        "import build_eco_index as bi\n"
        "with tempfile.TemporaryDirectory() as d:\n"
        "    r = bi.build_eco_index(out_path=Path(d) / 'book_index.json')\n"
        "    print(json.dumps(r))\n"
    )
    build_times = []
    idx_bytes = 0
    idx_sha = ""
    for _ in range(3):
        out = subprocess.check_output([sys.executable, "-c", build_code], text=True, timeout=60)
        r = json.loads(out.strip().splitlines()[-1])
        build_times.append(r["build_ms"])
        idx_bytes = r["bytes"]
        idx_sha = r["sha256"]

    eco_imp_pct = round((1.0 - new_res["eco_load"]["mean_ms"] / old_res["eco_load"]["mean_ms"]) * 100.0, 2)
    eco_speedup = round(old_res["eco_load"]["mean_ms"] / new_res["eco_load"]["mean_ms"], 1)
    tot_imp_pct = round((1.0 - new_res["total_startup"]["mean_ms"] / old_res["total_startup"]["mean_ms"]) * 100.0, 2)
    tot_speedup = round(old_res["total_startup"]["mean_ms"] / new_res["total_startup"]["mean_ms"], 1)

    report = {
        "runs": RUNS,
        "index_file": "data/eco/book_index.json",
        "index_bytes": idx_bytes,
        "index_sha256": idx_sha,
        "index_first_build": summarize(build_times),
        "old_tsv": old_res,
        "new_index": new_res,
        "comparison": {
            "eco_load_improvement_pct": eco_imp_pct,
            "eco_load_speedup_x": eco_speedup,
            "total_startup_improvement_pct": tot_imp_pct,
            "total_startup_speedup_x": tot_speedup,
        },
    }

    (OUT_DIR / "eco_optimization_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with (OUT_DIR / "eco_optimization_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["mode", "eco_mean_ms", "eco_median_ms", "eco_p95_ms", "eco_max_ms", "total_mean_ms", "total_median_ms", "total_p95_ms", "total_max_ms", "ram_post_mb", "ram_peak_mb"])
        for m in (old_res, new_res):
            w.writerow([
                m["mode"], m["eco_load"]["mean_ms"], m["eco_load"]["median_ms"], m["eco_load"]["p95_ms"], m["eco_load"]["max_ms"],
                m["total_startup"]["mean_ms"], m["total_startup"]["median_ms"], m["total_startup"]["p95_ms"], m["total_startup"]["max_ms"],
                m["ram_post_load_mb"], m["ram_peak_load_mb"],
            ])

    print(f"\nSUMMARY: ECO load {old_res['eco_load']['mean_ms']}ms -> {new_res['eco_load']['mean_ms']}ms ({eco_imp_pct}% faster, {eco_speedup}x)")
    print(f"SUMMARY: Total startup {old_res['total_startup']['mean_ms']}ms -> {new_res['total_startup']['mean_ms']}ms ({tot_imp_pct}% faster, {tot_speedup}x)")
    print(f"RAM post/peak: OLD {old_res['ram_post_load_mb']}/{old_res['ram_peak_load_mb']} MB -> NEW {new_res['ram_post_load_mb']}/{new_res['ram_peak_load_mb']} MB")


if __name__ == "__main__":
    main()
