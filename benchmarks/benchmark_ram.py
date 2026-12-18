#!/usr/bin/env python3
"""
Reproducible RAM & Engine Process Resource Management Benchmark for chess-mvp.

Measures separately for Python, each Stockfish/Node.js engine process, and the
total process tree:
- Working Set (MB)
- Private Bytes (MB)
- Active engine process count
- CPU time (seconds)
- Engine readiness time (ms)
- Cold 20/40/60/80-ply analysis times & average/peak RAM
- Warm repeat 80-ply analysis time & RAM
- Engine switch transient peak RAM
- Clean shutdown (0 leftover processes)
"""

import argparse
import io
import json
import os
import statistics
import subprocess
import sys
import threading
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


def sample_process_tree(root_pid: int) -> dict:
    """Queries Win32_Process for exact WorkingSetSize & PrivatePageCount (Private Bytes)."""
    ps = (
        "$procs = Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, WorkingSetSize, PrivatePageCount, KernelModeTime, UserModeTime; "
        "$byP = @{}; foreach ($p in $procs) { $pp = [int]$p.ParentProcessId; if (-not $byP.ContainsKey($pp)) { $byP[$pp] = @() }; $byP[$pp] += $p }; "
        f"$seen = New-Object 'System.Collections.Generic.HashSet[int]'; $q = New-Object 'System.Collections.Generic.Queue[int]'; $q.Enqueue({root_pid}); $seen.Add({root_pid}) | Out-Null; "
        "$pyWs = [int64]0; $pyPriv = [int64]0; $engWs = [int64]0; $engPriv = [int64]0; $engCount = 0; $cpuSec = 0.0; $children = @(); "
        "while ($q.Count -gt 0) { $cur = $q.Dequeue(); $p = $procs | Where-Object { $_.ProcessId -eq $cur } | Select-Object -First 1; "
        "if ($p) { $ws = [int64]$p.WorkingSetSize; $pr = [int64]$p.PrivatePageCount; $cpuSec += ([double]$p.KernelModeTime + [double]$p.UserModeTime) / 1e7; "
        f"if ($cur -eq {root_pid}) {{ $pyWs = $ws; $pyPriv = $pr }} "
        "elseif ($p.Name -match 'stockfish|node') { $engWs += $ws; $engPriv += $pr; $engCount++; $children += [PSCustomObject]@{ name=$p.Name; pid=$p.ProcessId; ws_mb=[math]::Round($ws/1MB,2); priv_mb=[math]::Round($pr/1MB,2) } } }; "
        "if ($byP.ContainsKey($cur)) { foreach ($ch in $byP[$cur]) { if ($seen.Add([int]$ch.ProcessId)) { $q.Enqueue([int]$ch.ProcessId) } } } }; "
        "[PSCustomObject]@{ python_ws_mb=[math]::Round($pyWs/1MB,2); python_priv_mb=[math]::Round($pyPriv/1MB,2); "
        "engines_ws_mb=[math]::Round($engWs/1MB,2); engines_priv_mb=[math]::Round($engPriv/1MB,2); "
        "tree_ws_mb=[math]::Round(($pyWs+$engWs)/1MB,2); tree_priv_mb=[math]::Round(($pyPriv+$engPriv)/1MB,2); "
        "engine_proc_count=$engCount; cpu_sec=[math]::Round($cpuSec,3); children=$children } | ConvertTo-Json -Depth 3 -Compress"
    )
    out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], text=True).strip()
    return json.loads(out)


class TreeSampler:
    def __init__(self, pid: int, interval: float = 0.5):
        self.pid = pid
        self.interval = interval
        self.samples = []
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self.samples = []
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.samples.append(sample_process_tree(self.pid))
            except Exception:
                pass
            self._stop.wait(self.interval)

    def stop(self) -> dict:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        if not self.samples:
            self.samples.append(sample_process_tree(self.pid))
        ws_vals = [s["tree_ws_mb"] for s in self.samples]
        priv_vals = [s["tree_priv_mb"] for s in self.samples]
        return {
            "samples": len(self.samples),
            "avg_tree_ws_mb": round(statistics.mean(ws_vals), 2),
            "peak_tree_ws_mb": max(ws_vals),
            "avg_tree_priv_mb": round(statistics.mean(priv_vals), 2),
            "peak_tree_priv_mb": max(priv_vals),
            "peak_python_ws_mb": max(s["python_ws_mb"] for s in self.samples),
            "peak_python_priv_mb": max(s["python_priv_mb"] for s in self.samples),
            "peak_engines_ws_mb": max(s["engines_ws_mb"] for s in self.samples),
            "peak_engines_priv_mb": max(s["engines_priv_mb"] for s in self.samples),
            "max_engine_proc_count": max(s["engine_proc_count"] for s in self.samples),
        }


def disconnect_all():
    if hasattr(app, "disconnect_engines"):
        app.disconnect_engines()
    else:
        for e in list(app.ANALYSIS_ENGINES):
            app.quit_engine(e)
        if app.LIVE_ENGINE:
            app.quit_engine(app.LIVE_ENGINE)
        app.ANALYSIS_ENGINES = []
        app.ANALYSIS_ENGINE = None
        app.ANALYSIS_ENGINE_LOCKS = []
        app.LIVE_ENGINE = None
        app.ACTIVE_ENGINE_ID = None


def bench_engine(engine_id: str, pid: int) -> dict:
    # 1. Connect & measure readiness
    t0 = time.perf_counter()
    app.connect(engine_id)
    ready_ms = round((time.perf_counter() - t0) * 1000, 2)
    idle_mem = sample_process_tree(pid)
    print(
        f"[{engine_id}] ready={ready_ms}ms | idle procs={idle_mem['engine_proc_count']} | "
        f"py={idle_mem['python_ws_mb']}/{idle_mem['python_priv_mb']}MB | "
        f"eng={idle_mem['engines_ws_mb']}/{idle_mem['engines_priv_mb']}MB | "
        f"tree={idle_mem['tree_ws_mb']}/{idle_mem['tree_priv_mb']}MB (WS/Priv)",
        flush=True,
    )

    # 2. Single position analysis
    t0 = time.perf_counter()
    app.analyse(chess.Board(), multipv=1)
    single_ms = round((time.perf_counter() - t0) * 1000, 2)
    single_mem = sample_process_tree(pid)

    # 3. Cold 20/40/60/80 ply full-game analyses
    games = {}
    sampler = TreeSampler(pid, interval=0.6)
    for plies in (20, 40, 60, 80):
        pgn_slice = pgn_prefix(PGN_80, plies)
        with app.CACHE_LOCK:
            app.CACHE.clear()
        cpu_before = sample_process_tree(pid)["cpu_sec"]
        sampler.start()
        t0 = time.perf_counter()
        out = app.analyse_full_game(pgn_slice)
        cold_ms = round((time.perf_counter() - t0) * 1000, 2)
        mem_stats = sampler.stop()
        cpu_after = sample_process_tree(pid)["cpu_sec"]

        warm_ms = None
        if plies == 80:
            t0 = time.perf_counter()
            app.analyse_full_game(pgn_slice)
            warm_ms = round((time.perf_counter() - t0) * 1000, 2)

        cstats = app.cache_stats() if callable(getattr(app, "cache_stats", None)) else {}
        games[f"{plies}_ply"] = {
            "cold_ms": cold_ms,
            "warm_ms": warm_ms,
            "engine_calls": out.get("profile", {}).get("engineCalls", 0),
            "cpu_sec": round(cpu_after - cpu_before, 3),
            "memory": mem_stats,
            "cache_bytes": cstats.get("estimated_bytes", 0),
            "cache_entries": cstats.get("entries", 0),
        }
        print(
            f"  [{engine_id}][{plies} ply] cold={cold_ms}ms | warm={warm_ms}ms | "
            f"avg_tree={mem_stats['avg_tree_ws_mb']}/{mem_stats['avg_tree_priv_mb']}MB | "
            f"peak_tree={mem_stats['peak_tree_ws_mb']}/{mem_stats['peak_tree_priv_mb']}MB | "
            f"procs={mem_stats['max_engine_proc_count']}",
            flush=True,
        )

    after_shutdown = None
    return {
        "engine_id": engine_id,
        "ready_ms": ready_ms,
        "idle": idle_mem,
        "single_pos": {"ms": single_ms, "memory": single_mem},
        "games": games,
        "after_shutdown": after_shutdown,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    pid = os.getpid()
    py_only = sample_process_tree(pid)
    print(
        f"[python-only] ws={py_only['python_ws_mb']}MB priv={py_only['python_priv_mb']}MB procs={py_only['engine_proc_count']}",
        flush=True,
    )

    results = {"python_only": py_only, "engines": {}, "switch_peak": None, "final_after_shutdown": None}

    try:
        results["engines"]["stockfish-19"] = bench_engine("stockfish-19", pid)

        # Measure transient peak during engine switch (stockfish-19 -> stockfish-19-lite)
        sampler = TreeSampler(pid, interval=0.3)
        sampler.start()
        t0 = time.perf_counter()
        app.connect("stockfish-19-lite")
        switch_ms = round((time.perf_counter() - t0) * 1000, 2)
        results["switch_peak"] = {"to": "stockfish-19-lite", "switch_ms": switch_ms, **sampler.stop()}
        print(
            f"[switch -> lite] {switch_ms}ms | peak_tree={results['switch_peak']['peak_tree_ws_mb']}/{results['switch_peak']['peak_tree_priv_mb']}MB | "
            f"max_procs={results['switch_peak']['max_engine_proc_count']}",
            flush=True,
        )

        results["engines"]["stockfish-19-lite"] = bench_engine("stockfish-19-lite", pid)
    finally:
        disconnect_all()
        time.sleep(0.5)
        results["final_after_shutdown"] = sample_process_tree(pid)
        print(
            f"[after-shutdown] procs={results['final_after_shutdown']['engine_proc_count']} | "
            f"py={results['final_after_shutdown']['python_ws_mb']}/{results['final_after_shutdown']['python_priv_mb']}MB",
            flush=True,
        )

    out_path = Path(args.output)
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved {out_path}", flush=True)


if __name__ == "__main__":
    main()
