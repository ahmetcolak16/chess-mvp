# Known Limitations & Future Improvements

## Current Known Limitations
1. **Natural Multi-Threaded Engine Variance:** Stockfish 19 runs with `Threads=2` across 3 parallel workers with fixed node budgets (`50,000`–`500,000` nodes). Positions near classification boundaries can shift slightly across cold runs due to Lazy SMP thread timing. Warm cached re-analyses are 100% identical.
2. **Hardware-Dependent Analysis Speed:** Cold 80-ply analysis takes ~12–14 s on an Intel i5-12450H with native Stockfish 19 (~26–29 s with Stockfish 19 Lite WASM) and varies with CPU performance and thermal throttling.
3. **Post-Idle Pool Respawn Delay:** After 60 seconds of inactivity, idle analysis workers shut down automatically to reclaim ~600–800 MB RAM. The next full-game analysis incurs a one-time ~1.1–1.8 s respawn latency (`LIVE_ENGINE` stays warm for instant interactive browsing).
4. **Active Full-Game Peak Memory:** During active 80-ply Stockfish 19 full-game analysis, 4 concurrent processes use ~1.4 GB Working Set (~850 MB Private Bytes) due to `Hash=128 MB` × 4 and embedded NNUE networks.
5. **Original Classification Heuristics:** Brilliant, Great, Miss, and Mate-Loss rules are custom to `chess-mvp` and may differ from commercial platforms on subjective tactical moves.
6. **Platform & Viewport Support:** Currently verified on **Windows 10/11 (64-bit)** desktop browsers. `install-engines.ps1` and `stop-servers.ps1` target Windows PowerShell, and mobile/narrow-screen UI layout is not yet fully polished.

## Planned / Deferred Improvements (v1.1+)
- **Mobile UI & Responsive Layout Polish:** Refine small-screen spacing, board-to-panel proportions, and touch ergonomics for mobile viewports.
- **Cross-Platform Engine Installer:** Add a POSIX shell equivalent (`install-engines.sh`) for Linux and macOS with identical SHA-256 verification.
- **HTTP Socket Read Timeout & Sanitized 500 Errors (`F-05`):** Add non-SSE socket timeouts and generic error messages for unexpected internal exceptions.
- **Additional Unit Tests (`F-06`):** Expand mock unit test coverage for Chess.com HTML/API avatar scraping.
- **Code Modularization (`F-09`):** Split large orchestration functions in `app.py` into smaller submodules without altering behavior.
- **Favicon (`F-10`):** Add a clean SVG/ICO favicon to eliminate the browser's default `/favicon.ico` 404 request.
- **Deeper Classification Optimization (Deferred):** Future evaluation of Brilliant/Great search strategies only if verified with zero quality loss.
