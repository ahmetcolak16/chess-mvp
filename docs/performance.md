# Performance Benchmarks & Methodology

## Reference Hardware & Configuration
All benchmarks were executed on:
- **CPU:** Intel Core i5-12450H (8 physical cores / 12 logical threads)
- **RAM / OS:** 7.73 GB RAM · Windows 11 Home 64-bit
- **Runtime:** Python 3.14.3 · Node.js v22.22.1 · `chess==1.11.2`
- **Stockfish 19:** `ANALYSIS_WORKERS=3` (`Threads=2, Hash=128 MB`) + `LIVE_ENGINE=1` (`Threads=2, Hash=128 MB`)
- **Stockfish 19 Lite:** `ANALYSIS_WORKERS=3` (`Hash=64 MB`) + `LIVE_ENGINE=1` (`Hash=64 MB`)

> Measurements were collected across distinct optimization stages and are reported separately per stage rather than merged into a single artificial run. Real-world timings depend on CPU speed and thermal state.

## Stage-by-Stage Measured Gains

| Stage | Metric | Before | After | Script |
|---|---|---:|---:|---|
| **ECO Index** | `load_book_moves()` (5,478 positions) | 3,189.6 ms | 18.8–61.2 ms | `benchmarks/benchmark_eco.py` |
| **HTTP & UI** | 50 cold / 50 warm visual transitions | 92.1 / 98.5 ms | 52.9 / 47.8 ms | `benchmarks/benchmark_ui_http.js` |
| **HTTP & UI** | HTTP POSTs per move (cold / warm rapid / warm analyzed) | 3.96 / 4.00 / 4.00 | 1.34 / 0.72 / **0** | `benchmarks/benchmark_ui_http.js` |
| **Backend Cache** | 80-ply warm repeat (SF19 / Lite, 5× avg) | 1,410 / 3,750 ms | 58.9 / 50.3 ms (**0 calls**) | `benchmarks/benchmark_backend_cache.py` |
| **Cold Call Opt** | 80-ply cold Stockfish calls (SF19 / Lite, 5× avg) | 223.0 / 222.8 | 192.2 / 193.4 (-13.8% / -13.2%) | `benchmarks/run_baseline.py` |
| **RAM & Lifecycle** | Idle RAM — SF19 (Working Set / Private Bytes) | 1,257.4 / 829.1 MB (4p) | **426.1 / 230.3 MB** (1p) | `benchmarks/benchmark_ram.py` |
| **RAM & Lifecycle** | Idle RAM — Lite (Working Set / Private Bytes) | 590.8 / 640.4 MB (4p) | **185.5 / 194.5 MB** (1p) | `benchmarks/benchmark_ram.py` |
| **RAM & Lifecycle** | Engine switch peak `SF19 → Lite` (WS / Private) | 1,657.5 / 1,160.4 MB (7p) | **188.3 / 195.6 MB** (1p) | `benchmarks/benchmark_ram.py` |

## Hash 64 MB vs 128 MB Controlled Experiment
A 5-repeat experiment across 20/40/60/80 plies showed that lowering Stockfish 19 from `128 MB` to `64 MB` saved ~257 MB Private Bytes (`805 → 548 MB`), but caused noticeable 60/80-ply slowdowns under sustained load (`9.7 → 21.7 s` and `12.4 → 41.8 s`). Therefore, `Hash=128 MB` was preserved for Stockfish 19 and `Hash=64 MB` for Stockfish 19 Lite. Full data is in [../FINAL_PERFORMANCE_VALIDATION.md](../FINAL_PERFORMANCE_VALIDATION.md).
