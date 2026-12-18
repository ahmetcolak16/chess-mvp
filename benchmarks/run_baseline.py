#!/usr/bin/env python3
"""
Reproducible Performance & Quality Baseline Harness for chess-mvp.

Measures backend startup, engine readiness, single-position analysis,
single-move classification, 20/40/60/80-ply full-game analysis (cold vs warm),
Stockfish call counts, cache hit rate, process-tree RAM/CPU, cProfile top-20
functions, tracemalloc memory consumers, and classification quality reference.

Does NOT modify any application code, engine parameters, or accuracy logic.
"""

import cProfile
import csv
import io
import json
import math
import os
import pstats
import statistics
import subprocess
import sys
import threading
import time
import tracemalloc
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chess
import chess.pgn
import app

OUT_DIR = ROOT / "benchmarks"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(s[int(k)], 3)
    return round(s[f] + (s[c] - s[f]) * (k - f), 3)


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


def pgn_prefix(pgn_text: str, plies: int) -> str:
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    board = game.board()
    out = chess.pgn.Game()
    node = out
    for idx, mv in enumerate(game.mainline_moves()):
        if idx >= plies:
            break
        node = node.add_variation(mv)
        board.push(mv)
    exporter = chess.pgn.StringExporter(headers=False, variations=False, comments=False)
    return out.accept(exporter)


def get_process_tree_stats(root_pid: int) -> dict:
    """Queries Windows Win32_Process for exact WorkingSetSize (RAM) of root + descendants."""
    ps_cmd = (
        f"$procs = Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, WorkingSetSize, KernelModeTime, UserModeTime; "
        f"$byParent = @{{}}; foreach ($p in $procs) {{ $pp = [int]$p.ParentProcessId; if (-not $byParent.ContainsKey($pp)) {{ $byParent[$pp] = @() }}; $byParent[$pp] += $p }}; "
        f"$seen = New-Object 'System.Collections.Generic.HashSet[int]'; "
        f"$q = New-Object 'System.Collections.Generic.Queue[int]'; $q.Enqueue({root_pid}); $seen.Add({root_pid}) | Out-Null; "
        f"while ($q.Count -gt 0) {{ $cur = $q.Dequeue(); if ($byParent.ContainsKey($cur)) {{ foreach ($ch in $byParent[$cur]) {{ if ($seen.Add([int]$ch.ProcessId)) {{ $q.Enqueue([int]$ch.ProcessId) }} }} }} }}; "
        f"$tree = $procs | Where-Object {{ $seen.Contains([int]$_.ProcessId) }}; "
        f"$tree | ConvertTo-Json -Compress"
    )
    raw = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps_cmd], text=True, timeout=15).strip()
    if not raw:
        return {"python_rss_mb": 0.0, "engine_rss_mb": 0.0, "total_rss_mb": 0.0, "engine_proc_count": 0, "cpu_time_sec": 0.0}
    items = json.loads(raw)
    if isinstance(items, dict):
        items = [items]
    py_rss = 0
    eng_rss = 0
    eng_count = 0
    cpu_100ns = 0
    for it in items:
        pid = int(it["ProcessId"])
        ws = int(it.get("WorkingSetSize") or 0)
        cpu_100ns += int(it.get("KernelModeTime") or 0) + int(it.get("UserModeTime") or 0)
        if pid == root_pid:
            py_rss += ws
        else:
            name = (it.get("Name") or "").lower()
            if "stockfish" in name or "node" in name:
                eng_rss += ws
                eng_count += 1
    return {
        "python_rss_mb": round(py_rss / (1024 * 1024), 2),
        "engine_rss_mb": round(eng_rss / (1024 * 1024), 2),
        "total_rss_mb": round((py_rss + eng_rss) / (1024 * 1024), 2),
        "engine_proc_count": eng_count,
        "cpu_time_sec": cpu_100ns / 1e7,
    }


def measure_cold_app_startup(reps: int = 3) -> dict:
    import_times, book_times, total_times = [], [], []
    code = (
        "import time, sys; "
        f"sys.path.insert(0, {str(ROOT)!r}); "
        "t0 = time.perf_counter(); import app; t1 = time.perf_counter(); "
        "book = app.load_book_moves(); t2 = time.perf_counter(); "
        "import json; print(json.dumps({'import_ms': (t1-t0)*1000, 'book_ms': (t2-t1)*1000, 'total_ms': (t2-t0)*1000, 'book_positions': len(book)}))"
    )
    book_positions = 0
    for _ in range(reps):
        out = subprocess.check_output([sys.executable, "-c", code], text=True, timeout=30)
        d = json.loads(out.strip().splitlines()[-1])
        import_times.append(d["import_ms"])
        book_times.append(d["book_ms"])
        total_times.append(d["total_ms"])
        book_positions = d["book_positions"]
    return {
        "import": summarize(import_times),
        "load_book_moves": summarize(book_times),
        "total_cold_startup": summarize(total_times),
        "book_positions_indexed": book_positions,
    }


class EngineCallCounter:
    """Non-invasive wrapper around active SimpleEngine.analyse to count exact Stockfish calls."""
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0
        self._originals = []

    def attach(self):
        self.detach()
        engines = list(app.ANALYSIS_ENGINES)
        if app.LIVE_ENGINE and app.LIVE_ENGINE not in engines:
            engines.append(app.LIVE_ENGINE)
        for eng in engines:
            orig = eng.analyse
            self._originals.append((eng, orig))
            def make_wrapped(orig_fn):
                def wrapped(*args, **kwargs):
                    with self.lock:
                        self.calls += 1
                    return orig_fn(*args, **kwargs)
                return wrapped
            eng.analyse = make_wrapped(orig)

    def reset(self):
        with self.lock:
            self.calls = 0

    def detach(self):
        for eng, orig in self._originals:
            try:
                eng.analyse = orig
            except Exception:
                pass
        self._originals.clear()


def benchmark_engine(engine_id: str, brilliant_pgn: str) -> dict:
    print(f"\n========== BENCHMARKING ENGINE: {engine_id} ==========")
    res = {"engine_id": engine_id}

    # 1. Engine ready time (cold connect, then warm reconnect)
    connect_times = []
    for i in range(2):
        t0 = time.perf_counter()
        info = app.connect(engine_id)
        dt = (time.perf_counter() - t0) * 1000.0
        connect_times.append(round(dt, 3))
        if i == 0:
            res["connect_info"] = info
    res["engine_ready_ms"] = {
        "cold_ms": connect_times[0],
        "warm_reconnect_ms": connect_times[1],
    }

    # Measure idle RAM and idle CPU over 1.5s
    pid = os.getpid()
    st_idle0 = get_process_tree_stats(pid)
    t_idle0 = time.perf_counter()
    time.sleep(1.5)
    t_idle1 = time.perf_counter()
    st_idle1 = get_process_tree_stats(pid)
    idle_cpu_pct = round(((st_idle1["cpu_time_sec"] - st_idle0["cpu_time_sec"]) / (t_idle1 - t_idle0)) * 100.0 / (os.cpu_count() or 1), 2)
    res["idle_resources"] = {
        "python_rss_mb": st_idle1["python_rss_mb"],
        "engine_rss_mb": st_idle1["engine_rss_mb"],
        "total_rss_mb": st_idle1["total_rss_mb"],
        "engine_proc_count": st_idle1["engine_proc_count"],
        "idle_cpu_pct_of_system": idle_cpu_pct,
    }
    print(f"  Ready: cold={connect_times[0]:.1f}ms | RAM: total={st_idle1['total_rss_mb']}MB (py={st_idle1['python_rss_mb']}MB, eng={st_idle1['engine_rss_mb']}MB x{st_idle1['engine_proc_count']})")

    counter = EngineCallCounter()
    counter.attach()

    # 2. Single position analysis (5 diverse positions x 2 cold runs + 10 warm runs)
    test_fens = [
        "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
        "r2q1rk1/1pp1bppp/p1np1n2/4p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - - 0 10",
        "r1b2rk1/2q2ppp/p1p2n2/2b1p3/4P3/1NN5/PPP2PPP/R1BQR1K1 w - - 0 14",
        "6k1/5ppp/4p3/3pP3/3P4/4K3/5PPP/8 w - - 0 40",
    ]
    pos_cold, pos_warm = [], []
    for _ in range(2):
        with app.CACHE_LOCK:
            app.CACHE.clear()
        for fen in test_fens:
            b = chess.Board(fen)
            t0 = time.perf_counter()
            app.analyse(b, multipv=2)
            pos_cold.append((time.perf_counter() - t0) * 1000.0)
    for _ in range(2):
        for fen in test_fens:
            b = chess.Board(fen)
            t0 = time.perf_counter()
            app.analyse(b, multipv=2)
            pos_warm.append((time.perf_counter() - t0) * 1000.0)
    res["single_position_analyse"] = {"cold": summarize(pos_cold), "warm": summarize(pos_warm)}

    # 3. Single move classification (5 moves cold vs warm)
    move_cases = [
        ("r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4", "c2c3"),
        ("r2q1rk1/1pp1bppp/p1np1n2/4p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - - 0 10", "d2d4"),
        ("r1b2rk1/2q2ppp/p1p2n2/2b1p3/4P3/1NN5/PPP2PPP/R1BQR1K1 w - - 0 14", "b3c5"),
        ("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "h5f7"),
        ("6k1/5ppp/4p3/3pP3/3P4/4K3/5PPP/8 w - - 0 40", "e3f4"),
    ]
    cls_cold, cls_warm = [], []
    for fen, uci in move_cases:
        with app.CACHE_LOCK:
            app.CACHE.clear()
        t0 = time.perf_counter()
        app.classify_last_move({"start": fen, "moves": [uci]})
        cls_cold.append((time.perf_counter() - t0) * 1000.0)
        t1 = time.perf_counter()
        app.classify_last_move({"start": fen, "moves": [uci]})
        cls_warm.append((time.perf_counter() - t1) * 1000.0)
    res["single_move_classify"] = {"cold": summarize(cls_cold), "warm": summarize(cls_warm)}

    # 4. Full-game analysis for 20, 40, 60, 80 plies (Cold x2-3 + Warm x2)
    reps_cold = 3 if engine_id == "stockfish-19" else 2
    full_games = {}
    peak_rss_seen = st_idle1["total_rss_mb"]
    active_cpu_samples = []

    for plies in (20, 40, 60, 80):
        pgn_slice = pgn_prefix(brilliant_pgn, plies)
        cold_ms, warm_ms = [], []
        cold_calls, warm_calls = [], []
        cache_entries_after = 0
        last_profile = None

        for r in range(reps_cold):
            with app.CACHE_LOCK:
                app.CACHE.clear()
            counter.reset()
            st0 = get_process_tree_stats(pid)
            t0 = time.perf_counter()
            out = app.analyse_full_game(pgn_slice)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            st1 = get_process_tree_stats(pid)
            cold_ms.append(dt_ms)
            cold_calls.append(counter.calls)
            peak_rss_seen = max(peak_rss_seen, st1["total_rss_mb"])
            cpu_pct = ((st1["cpu_time_sec"] - st0["cpu_time_sec"]) / (dt_ms / 1000.0)) * 100.0 / (os.cpu_count() or 1)
            active_cpu_samples.append(round(cpu_pct, 2))
            with app.CACHE_LOCK:
                cache_entries_after = len(app.CACHE)
            last_profile = out.get("profile")

        # Warm runs (CACHE populated from last cold run)
        for _ in range(2):
            counter.reset()
            t0 = time.perf_counter()
            app.analyse_full_game(pgn_slice)
            warm_ms.append((time.perf_counter() - t0) * 1000.0)
            warm_calls.append(counter.calls)

        mean_cold_calls = statistics.mean(cold_calls)
        mean_warm_calls = statistics.mean(warm_calls)
        cache_hit_ratio = round((1.0 - (mean_warm_calls / mean_cold_calls)) * 100.0, 2) if mean_cold_calls > 0 else 0.0
        speedup = round(statistics.mean(cold_ms) / max(statistics.mean(warm_ms), 0.001), 2)

        full_games[f"{plies}_ply"] = {
            "plies": plies,
            "cold": summarize(cold_ms),
            "warm": summarize(warm_ms),
            "cold_stockfish_calls": round(mean_cold_calls, 1),
            "warm_stockfish_calls_redundant": round(mean_warm_calls, 1),
            "warm_cache_hit_pct": cache_hit_ratio,
            "warm_speedup_x": speedup,
            "cache_entries_after_cold": cache_entries_after,
            "profile_summary": {
                k: last_profile.get(k) for k in ("totalMs", "engineCalls", "cacheHits", "positionsEvaluated", "verifiedPlies")
                if isinstance(last_profile, dict) and k in last_profile
            },
        }
        print(
            f"  {plies:2d}-ply | cold={statistics.mean(cold_ms):7.1f}ms ({mean_cold_calls:.0f} SF calls) "
            f"| warm={statistics.mean(warm_ms):6.1f}ms ({mean_warm_calls:.0f} redundant calls, {cache_hit_ratio:.1f}% cache hit, {speedup:.1f}x faster) "
            f"| CACHE={cache_entries_after}"
        )

    res["full_game"] = full_games
    res["active_resources"] = {
        "peak_total_rss_mb": peak_rss_seen,
        "active_cpu_pct_mean": round(statistics.mean(active_cpu_samples), 2) if active_cpu_samples else None,
        "active_cpu_pct_max": round(max(active_cpu_samples), 2) if active_cpu_samples else None,
    }

    # 5. cProfile on 60-ply cold analysis (Stockfish 19 only)
    if engine_id == "stockfish-19":
        with app.CACHE_LOCK:
            app.CACHE.clear()
        pgn_60 = pgn_prefix(brilliant_pgn, 60)
        pr = cProfile.Profile()
        pr.enable()
        app.analyse_full_game(pgn_60)
        pr.disable()
        stats = pstats.Stats(pr)
        # Extract top 20 by cumulative time & top 15 by self time
        def extract_top(sort_key, limit):
            rows = []
            for func, (cc, nc, tt, ct, callers) in sorted(
                stats.stats.items(),
                key=lambda item: item[1][3 if sort_key == "cumtime" else 2],
                reverse=True,
            )[:limit]:
                fname, line, name = func
                short_f = Path(fname).name if fname else ""
                rows.append({
                    "function": f"{short_f}:{line}({name})",
                    "calls": nc,
                    "tottime_ms": round(tt * 1000.0, 2),
                    "cumtime_ms": round(ct * 1000.0, 2),
                })
            return rows
        res["cprofile_60ply_top20_cumtime"] = extract_top("cumtime", 20)
        res["cprofile_60ply_top15_tottime"] = extract_top("tottime", 15)

    counter.detach()
    return res


def measure_tracemalloc() -> dict:
    tracemalloc.start()
    s0 = tracemalloc.take_snapshot()
    book = app.load_book_moves()
    s1 = tracemalloc.take_snapshot()
    diff_book = s1.compare_to(s0, "filename")
    book_total_mb = sum(d.size_diff for d in diff_book) / (1024 * 1024)
    top_book = [
        {"file": Path(d.traceback[0].filename).name, "size_mb": round(d.size_diff / (1024 * 1024), 3), "count": d.count_diff}
        for d in diff_book[:6]
    ]
    tracemalloc.stop()
    return {
        "book_moves_positions": len(book),
        "book_moves_alloc_mb": round(book_total_mb, 2),
        "top_allocators": top_book,
    }


def build_quality_reference(brilliant_pgn: str, bench73_pgn: str) -> dict:
    print("\n========== BUILDING ANALYSIS QUALITY REFERENCE (stockfish-19) ==========")
    app.connect("stockfish-19")
    with app.CACHE_LOCK:
        app.CACHE.clear()

    games = {
        "benchmark_73_ply": bench73_pgn,
        "brilliant_user_game_80_ply": pgn_prefix(brilliant_pgn, 80),
        "brilliant_user_game_full_153_ply": brilliant_pgn,
    }
    ref = {}
    overall_dist = Counter()
    for name, pgn in games.items():
        out = app.analyse_full_game(pgn)
        labels = out.get("labels", [])
        dist = Counter()
        plies_data = []
        for idx, item in enumerate(labels):
            lbl = item.get("label") if isinstance(item, dict) else item
            dist[lbl or "None"] += 1
            overall_dist[lbl or "None"] += 1
            plies_data.append({
                "ply": idx + 1,
                "label": lbl,
                "loss": item.get("loss") if isinstance(item, dict) else None,
                "opening": item.get("opening") if isinstance(item, dict) else None,
            })
        ref[name] = {
            "total_plies": len(labels),
            "distribution": dict(dist),
            "plies": plies_data,
        }
        print(f"  {name}: {len(labels)} plies | dist={dict(dist)}")

    # Critical tactical fixtures (mate-loss, opening book, scholar's mate check)
    critical = {}
    critical_pgns = {
        "fools_mate_4_ply": "1. f3 e5 2. g4 Qh4#",
        "italian_book_10_ply": "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5",
    }
    for cname, cpgn in critical_pgns.items():
        out = app.analyse_full_game(cpgn)
        critical[cname] = [
            {"ply": i + 1, "label": (x.get("label") if isinstance(x, dict) else x), "loss": (x.get("loss") if isinstance(x, dict) else None)}
            for i, x in enumerate(out.get("labels", []))
        ]
    return {
        "engine_id": "stockfish-19",
        "overall_distribution": dict(overall_dist),
        "games": ref,
        "critical_fixtures": critical,
    }


def main():
    brilliant_pgn = (ROOT / "tests" / "fixtures" / "brilliant_user_game.pgn").read_text(encoding="utf-8")
    bench73_pgn = (ROOT / "tests" / "fixtures" / "benchmark-73-ply.pgn").read_text(encoding="utf-8")

    results = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python_version": sys.version.split()[0],
        "cpu_logical": os.cpu_count(),
        "engine_config": {
            "ANALYSIS_WORKERS": app.ANALYSIS_WORKERS,
            "ANALYSIS_THREADS": app.ANALYSIS_THREADS,
            "ANALYSIS_ENGINE_CONFIG": app.ANALYSIS_ENGINE_CONFIG,
            "LIVE_ENGINE_CONFIG": app.LIVE_ENGINE_CONFIG,
            "LITE_ENGINE_CONFIG": app.LITE_ENGINE_CONFIG,
            "FULL_GAME_ANALYSIS_NODES": app.FULL_GAME_ANALYSIS_NODES,
            "RELIABILITY_EXTRA_NODES": app.RELIABILITY_EXTRA_NODES,
        },
    }

    print("=== 1. COLD APP STARTUP ===")
    results["cold_app_startup"] = measure_cold_app_startup(reps=3)
    print(" ", results["cold_app_startup"]["total_cold_startup"])

    print("=== 2. TRACEMALLOC BOOK_MOVES ===")
    results["tracemalloc_book_moves"] = measure_tracemalloc()
    print(" ", results["tracemalloc_book_moves"])

    # Ensure BOOK_MOVES is loaded for engine benchmarks
    app.BOOK_MOVES = app.load_book_moves()

    try:
        results["engines"] = {}
        for eid in ("stockfish-19", "stockfish-19-lite"):
            if app.engine_available(eid)[0]:
                results["engines"][eid] = benchmark_engine(eid, brilliant_pgn)

        quality_ref = build_quality_reference(brilliant_pgn, bench73_pgn)
    finally:
        for eng in list(app.ANALYSIS_ENGINES) + ([app.LIVE_ENGINE] if app.LIVE_ENGINE else []):
            app.quit_engine(eng)

    (OUT_DIR / "baseline_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "quality_reference.json").write_text(json.dumps(quality_ref, indent=2, ensure_ascii=False), encoding="utf-8")

    # Export flat CSV summary for full-game benchmarks
    with (OUT_DIR / "baseline_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["engine", "plies", "cold_mean_ms", "cold_median_ms", "cold_p95_ms", "cold_max_ms", "warm_mean_ms", "cold_sf_calls", "warm_redundant_calls", "cache_hit_pct", "speedup_x"])
        for eid, edata in results["engines"].items():
            for key, g in edata["full_game"].items():
                w.writerow([
                    eid, g["plies"], g["cold"]["mean_ms"], g["cold"]["median_ms"], g["cold"]["p95_ms"], g["cold"]["max_ms"],
                    g["warm"]["mean_ms"], g["cold_stockfish_calls"], g["warm_stockfish_calls_redundant"],
                    g["warm_cache_hit_pct"], g["warm_speedup_x"],
                ])

    print("\nSaved benchmarks/baseline_results.json, benchmarks/quality_reference.json, benchmarks/baseline_summary.csv")


if __name__ == "__main__":
    main()
