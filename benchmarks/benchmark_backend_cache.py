#!/usr/bin/env python3
"""
Reproducible Backend Cache Benchmark for chess-mvp.

Measures cold vs warm (5x repeat) full-game analysis on 20, 40, 60, and 80 plies
for both Stockfish 19 and Stockfish 19 Lite:
- Cold & warm wall times (mean, median, P95, max)
- Exact Stockfish calls (engineCalls)
- Cache hits, misses, hit ratio, evictions, entries, estimated cache bytes
- Python process RSS and total process-tree RSS (Python + Stockfish children)
"""

import argparse
import io
import json
import math
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chess
import chess.pgn
import app

PGN_80 = (
    "1. Nf3 e6 2. b3 c5 3. Bb2 a6 4. g3 b6 5. Bg2 Bb7 6. O-O Nc6 "
    "7. d4 cxd4 8. Nxd4 Qc7 9. c4 Nf6 10. e4 d6 11. Nc2 Be7 12. Nc3 O-O "
    "13. Qd2 Rac8 14. Rfd1 Nd7 15. Rac1 Qb8 16. Ne3 Rfd8 17. h4 h5 18. Ncd5 Bf8 "
    "19. Nf4 g6 20. Nxh5 gxh5 21. Ng4 Nce5 22. Qg5+ Bg7 23. Nh6+ Kf8 24. f4 Ng6 "
    "25. f5 Bxb2 26. Nxf7 Bxc1 27. Rxc1 exf5 28. exf5 Nge5 29. Nxd8 Bxg2 "
    "30. Ne6+ Ke8 31. Qg8+ Ke7 32. Qg7+ Ke8 33. f6 Nxf6 34. Qxf6 Bh3 "
    "35. Nf4 Kd7 36. Rd1 Bg4 37. Qxe5 Bxd1 38. Qe6+ Kc7 39. Qf7+ Kc6 40. Qd5+ Kc7"
)


def pgn_prefix(pgn_text: str, plies: int) -> str:
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    out = chess.pgn.Game()
    node = out
    for idx, mv in enumerate(game.mainline_moves()):
        if idx >= plies:
            break
        node = node.add_variation(mv)
    exporter = chess.pgn.StringExporter(headers=False, variations=False, comments=False)
    return out.accept(exporter)


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    return round(s[int(k)] if f == c else s[f] + (s[c] - s[f]) * (k - f), 3)


def summarize(values):
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean_ms": round(statistics.mean(values), 3),
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": pct(values, 95),
        "max_ms": round(max(values), 3),
        "min_ms": round(min(values), 3),
    }


def estimate_obj_bytes(obj, _seen=None):
    if _seen is None:
        _seen = set()
    oid = id(obj)
    if oid in _seen:
        return 0
    _seen.add(oid)
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        for k, v in obj.items():
            size += estimate_obj_bytes(k, _seen) + estimate_obj_bytes(v, _seen)
    elif isinstance(obj, (list, tuple, set)):
        for item in obj:
            size += estimate_obj_bytes(item, _seen)
    return size


def get_process_tree_ram_mb(root_pid: int) -> dict:
    ps = (
        "$procs = Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, WorkingSetSize; "
        "$byP = @{}; foreach ($p in $procs) { $pp = [int]$p.ParentProcessId; if (-not $byP.ContainsKey($pp)) { $byP[$pp] = @() }; $byP[$pp] += $p }; "
        f"$seen = New-Object 'System.Collections.Generic.HashSet[int]'; $q = New-Object 'System.Collections.Generic.Queue[int]'; $q.Enqueue({root_pid}); $seen.Add({root_pid}) | Out-Null; "
        "$pyBytes = 0; $totalBytes = 0; "
        "while ($q.Count -gt 0) { $cur = $q.Dequeue(); $p = $procs | Where-Object { $_.ProcessId -eq $cur } | Select-Object -First 1; "
        "if ($p) { $ws = [int64]$p.WorkingSetSize; $totalBytes += $ws; if ($cur -eq "
        f"{root_pid}"
        ") { $pyBytes = $ws } }; "
        "if ($byP.ContainsKey($cur)) { foreach ($ch in $byP[$cur]) { if ($seen.Add([int]$ch.ProcessId)) { $q.Enqueue([int]$ch.ProcessId) } } } }; "
        "[PSCustomObject]@{ python_mb = [math]::Round($pyBytes/1MB, 2); total_tree_mb = [math]::Round($totalBytes/1MB, 2) } | ConvertTo-Json -Compress"
    )
    out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], text=True).strip()
    return json.loads(out)


def read_cache_info():
    if callable(getattr(app, "cache_stats", None)):
        return app.cache_stats()
    with app.CACHE_LOCK:
        entries = len(app.CACHE)
        est_bytes = estimate_obj_bytes(app.CACHE)
    return {
        "entries": entries,
        "estimated_bytes": est_bytes,
        "hits": None,
        "misses": None,
        "evictions": 0,
        "hit_rate": None,
    }


def benchmark_engine(engine_id: str, warm_repeats: int = 5):
    app.connect(engine_id)
    pid = os.getpid()
    engine_res = {"engine_id": engine_id, "games": {}}
    try:
        for plies in (20, 40, 60, 80):
            pgn_slice = pgn_prefix(PGN_80, plies)
            with app.CACHE_LOCK:
                app.CACHE.clear()
            if callable(getattr(app.CACHE, "reset_stats", None)):
                app.CACHE.reset_stats()

            # Cold run
            t0 = time.perf_counter()
            cold_out = app.analyse_full_game(pgn_slice)
            cold_ms = round((time.perf_counter() - t0) * 1000, 3)
            cold_prof = cold_out.get("profile", {})
            cold_cache = read_cache_info()
            cold_ram = get_process_tree_ram_mb(pid)

            # Warm repeat runs
            warm_times = []
            warm_calls = []
            warm_hits = []
            warm_misses = []
            for _ in range(warm_repeats):
                t0 = time.perf_counter()
                w_out = app.analyse_full_game(pgn_slice)
                warm_times.append(round((time.perf_counter() - t0) * 1000, 3))
                wp = w_out.get("profile", {})
                warm_calls.append(wp.get("engineCalls", 0))
                warm_hits.append(wp.get("cacheHits", 0))
                warm_misses.append(wp.get("cacheMisses", 0))

            warm_cache = read_cache_info()
            warm_ram = get_process_tree_ram_mb(pid)

            total_warm_h = sum(warm_hits)
            total_warm_m = sum(warm_misses)
            warm_hit_rate = round(total_warm_h / (total_warm_h + total_warm_m), 4) if (total_warm_h + total_warm_m) > 0 else 1.0

            engine_res["games"][f"{plies}_ply"] = {
                "cold": {
                    "wall_ms": cold_ms,
                    "engine_calls": cold_prof.get("engineCalls", 0),
                    "cache_hits": cold_prof.get("cacheHits", 0),
                    "cache_misses": cold_prof.get("cacheMisses", 0),
                    "cache_info": cold_cache,
                    "ram_mb": cold_ram,
                },
                "warm": {
                    "repeats": warm_repeats,
                    "wall_stats": summarize(warm_times),
                    "wall_runs_ms": warm_times,
                    "engine_calls_per_run": warm_calls,
                    "engine_calls_total": sum(warm_calls),
                    "cache_hits_per_run": warm_hits,
                    "cache_misses_per_run": warm_misses,
                    "warm_hit_rate": warm_hit_rate,
                    "cache_info": warm_cache,
                    "ram_mb": warm_ram,
                },
            }
            print(
                f"[{engine_id}][{plies} ply] cold={cold_ms:.1f}ms ({cold_prof.get('engineCalls')} calls) | "
                f"warm_mean={statistics.mean(warm_times):.2f}ms (calls={warm_calls}) | "
                f"cache={warm_cache['entries']} entries ({warm_cache['estimated_bytes']/1024:.1f} KB) | "
                f"ram_py={warm_ram['python_mb']}MB tree={warm_ram['total_tree_mb']}MB",
                flush=True,
            )
    finally:
        if app.LIVE_ENGINE:
            app.quit_engine(app.LIVE_ENGINE)
        for e in list(app.ANALYSIS_ENGINES):
            app.quit_engine(e)
    return engine_res


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--warm-repeats", type=int, default=5)
    parser.add_argument("--engines", nargs="+", default=["stockfish-19", "stockfish-19-lite"])
    args = parser.parse_args()

    results = {"engines": {}}
    for eid in args.engines:
        results["engines"][eid] = benchmark_engine(eid, warm_repeats=args.warm_repeats)

    out_path = Path(args.output)
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved results to {out_path}", flush=True)


if __name__ == "__main__":
    main()
