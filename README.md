# chess-mvp — Local Stockfish Chess Analysis Platform

[![CI](https://github.com/ahmetcolak16/chess-mvp/actions/workflows/ci.yml/badge.svg)](https://github.com/ahmetcolak16/chess-mvp/actions/workflows/ci.yml)

[Türkçe](README.tr.md) | **English**

**chess-mvp** is a local, browser-based chess analysis platform powered by **Stockfish 19** (native) and **Stockfish 19 Lite** (Node.js WASM). It runs entirely on your machine without cloud queues, accounts, or subscriptions, combining real-time multi-PV engine evaluation, deterministic ECO opening recognition, interactive variation analysis, and a custom multi-stage move classification system including **Brilliant** and **Great** moves.

> **Disclaimer:** `chess-mvp` is an independent open-source project developed by **Ahmet Çolak**. It is not affiliated with, endorsed by, or partnered with Chess.com or Lichess.

![Main Game Analysis](docs/images/move-classification.png)

---

## Quick Installation

### Requirements & Platform Support

- **Verified OS:** Windows 10 / 11 (64-bit). _(Linux and macOS are not yet verified; `install-engines.ps1` is a Windows PowerShell script.)_
- **Python:** Python **3.11+** recommended (tested on Python `3.14.3`; runtime `app.py` + `chess==1.11.2` requires Python `3.8+`, development/test suite `requirements-dev.txt` requires Python `3.11+`).
- **Node.js (optional):** Required only if you want to run **Stockfish 19 Lite** (WASM).
- **Initial Setup Internet Access:** Required once to download runtime Python dependencies and the official Stockfish binaries (~90 MB initial runtime download; development dependencies in `requirements-dev.txt` require additional downloads).

### Step-by-Step Setup (Windows PowerShell)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install runtime dependencies
pip install -r requirements.txt

# 3. Download and SHA-256 verify Stockfish 19 & Stockfish 19 Lite from official GitHub Releases
.\install-engines.ps1

# 4. Start the local server
python app.py
```

Open **`http://127.0.0.1:8765`** in your browser.

To stop the server cleanly (closing all Stockfish worker processes): press `Ctrl+C` in the terminal or run `.\stop-servers.ps1`.

> **Why are Stockfish binaries not committed to this repository?**
> Stockfish binaries are large (~105 MB unpacked) and distributed under GPL-3.0. Keeping them out of Git keeps the source package lightweight (~5 MB) while `install-engines.ps1` fetches the official `sf_19` and `stockfish.js v19.0.0` releases directly over HTTPS and enforces exact byte-length and **SHA-256** verification before extraction or execution.

---

## Features

All features below are verified directly in the production codebase:

- **Dual Engine Support:** Switch live between native **Stockfish 19** (`x86-64`) and **Stockfish 19 Lite** (`stockfish.js v19.0.0` WASM via Node.js).
- **PGN & Custom FEN Analysis:** Load standard PGN games as well as custom starting positions via `[SetUp "1"]` and `[FEN "..."]` PGN headers.
- **Chess.com PGN Metadata Support:** Recognizes Chess.com PGN exports and optionally resolves verified player avatars from `images.chesscomfiles.com`.
- **Real-Time Live Evaluation:** Streaming Server-Sent Events (`/api/live`) update the vertical evaluation bar, numeric score/mate indicator, depth, and principal variation (PV) line in real time.
- **10-Category Move Classification:** Classifies moves into **Brilliant**, **Great**, **Best**, **Excellent**, **Good**, **Book**, **Inaccuracy**, **Mistake**, **Blunder**, and **Miss** with original Premium SVG badges.
- **Deterministic ECO Opening Recognition:** 3,810 Lichess ECO openings (5,478 indexed positions) loaded from a SHA-256-verified precompiled JSON index with automatic TSV fallback.
- **Interactive Board & Variations:** Drag-and-drop and click-to-move interactions, legal move highlights, right-click square/arrow annotations, board flipping, pawn promotion (including underpromotion), and inline variation exploration.
- **Original Audio & Visual Assets:** Synthesized natural wood sound effects (move, capture, castle, check), Lichess Cburnett SVG pieces, Poly Haven CC0 wood board textures, and a clean desktop browser interface.
- **Resource-Aware Local Engine Management:** Lazy analysis worker pool startup, 60-second idle worker auto-shutdown, bounded thread-safe LRU cache, and clean engine switching.

### Mid-Game Analysis View

![Mid-Game Analysis View](docs/images/main-analysis.png)

---

## Technical Architecture

- **Backend:** Python standard library (`ThreadingHTTPServer`) + `python-chess` communicating with Stockfish over UCI.
- **Frontend:** Zero-framework Vanilla JavaScript (`index.html`, `board-interactions.js`), HTML, and CSS — zero npm runtime dependencies and zero external CDNs.
- **Communication:** JSON HTTP POST endpoints (`/api/pgn`, `/api/position`, `/api/analyse`, `/api/classify`, `/api/game`, `/api/connect`, `/api/game/cancel`) + SSE streaming (`/api/live`, `/api/game/stream`).
- **Caching & Pools:** Client-side bounded 256-entry LRU caches with `AbortController` cancellation + server-side thread-safe `BoundedLRUCache` (4,096 entries / 32 MB cap) + lazy 3-worker analysis pool (`Threads=2, Hash=128 MB` on Stockfish 19) with a dedicated live engine.

```mermaid
flowchart LR
    UI["Browser UI (Vanilla JS / HTML / CSS)"] -->|"HTTP POST + SSE (127.0.0.1:8765)"| HTTP["Python ThreadingHTTPServer (app.py)"]
    HTTP -->|"Host/Origin & 2 MB Validation"| API["API & Request Lifecycle"]
    API -->|"SHA-256 Verified Index"| ECO["ECO Opening Index (data/eco/book_index.json)"]
    API -->|"Thread-Safe 4,096 / 32 MB"| CACHE["BoundedLRUCache"]
    API -->|"Dedicated UCI"| LIVE["LIVE_ENGINE (1 process)"]
    API -->|"Lazy 3-Worker Pool (60s idle release)"| POOL["ANALYSIS_ENGINES (UCI)"]
```

See [docs/architecture.md](docs/architecture.md) for full component and data-flow details.

---

## Algorithmic Work: Brilliant & Great Classification

Move classification uses a **project-specific** expected-points logistic model (`ep-logistic-160-v1`) combined with multi-stage Stockfish MultiPV verification and strict per-game node budgets (`GameExtraBudget`):

- **Brilliant:** Combines static exchange evaluation (SEE) sacrifice detection, optional 2-search tactical recovery checks (`RecoveryAnalysis`), and a `500,000`-node common-root MultiPV verification (`brilliant_quality_decision`) ensuring minimal quality loss and sound post-move expected points.
- **Great:** Uses a dual-gate stability model (`opportunity` gain gate OR `criticalMove` gap gate) verified across two MultiPV=3 budgets (`50,000` and `100,000` nodes, or reusing an already-completed `500,000`-node MultiPV=3 search), plus an ordinary-recapture filter.
- **Mate-Loss & Miss:** Dedicated mate-transition evaluation and bounded MultiPV confirmation for newly allowed forced mates.

> These rules are original heuristics designed for `chess-mvp` and are **not** claimed to replicate Chess.com's proprietary classification algorithms. See [docs/classification.md](docs/classification.md) for details.

---

## Performance Summary

Measurements were collected across separate stage-specific benchmarks on **Intel Core i5-12450H (8C/12T), 7.73 GB RAM, Windows 11 64-bit, Python 3.14.3, Node.js v22.22.1** using **Stockfish 19** (`W=3, T=2, Hash=128 MB`) and **Stockfish 19 Lite** (`W=3, Hash=64 MB`). Results will vary on different hardware.

| Optimization Area                                  |                     Before |                     After | Change / Note                                                                   |
| -------------------------------------------------- | -------------------------: | ------------------------: | ------------------------------------------------------------------------------- |
| **ECO Index Loading** (`load_book_moves`)          |                 3,189.6 ms |          **18.8–61.2 ms** | ~52–170× faster (`book_index.json`, 5,478 positions)                            |
| **UI Move Transition (50 cold / 50 warm)**         |             92.1 / 98.5 ms |        **52.9 / 47.8 ms** | -42.5% / -51.5% visual latency; warm analyzed revisit = **0 HTTP POSTs**        |
| **HTTP POSTs per Move (cold / warm rapid)**        |                3.96 / 4.00 |           **1.34 / 0.72** | -66.2% / -82.0%; duplicate `/api/live` = **0**                                  |
| **Warm 80-Ply Re-Analysis (SF19 / Lite)**          |           1,410 / 3,750 ms |        **58.9 / 50.3 ms** | **24× / 75× faster**, **0** Stockfish calls                                     |
| **Cold 80-Ply Engine Calls (SF19 / Lite, 5× avg)** |              223.0 / 222.8 |         **192.2 / 193.4** | -13.8% / -13.2% calls (-9.4% / -7.5% nodes), no regression on critical fixtures |
| **Idle RAM — Stockfish 19 (WS / Private)**         |   1,257 / 829 MB (4 procs) | **426 / 230 MB (1 proc)** | **-66.1% WS / -72.2% Private**; connect `1,820 → 506 ms`                        |
| **Engine Switch Peak (`SF19 → Lite`)**             | 1,657 / 1,160 MB (7 procs) | **188 / 196 MB (1 proc)** | **-88.6% WS / -83.1% Private**                                                  |
| **Active 80-Ply Full-Game Peak (SF19)**            |             1,394 / 850 MB |            1,425 / 854 MB | Intentionally preserved (`W=3, T=2, Hash=128 MB` kept for speed)                |

See [docs/performance.md](docs/performance.md) and [FINAL_PERFORMANCE_VALIDATION.md](FINAL_PERFORMANCE_VALIDATION.md) for full stage tables and methodology.

---

## Testing & Reliability

- **Python Automated Tests:** **242 passed** (`174 subtests passed`, `0 failed`).
- **Python Production Coverage (`app.py`, `Coverage.py 7.18.0`, no exclusions):** **83.75% line coverage**, **74.87% branch coverage** (81.10% combined). `scripts/build_eco_index.py`: 93.0% combined.
- **Playwright Browser Regressions:** **6 suites**, **30 / 30 passed** across 5 consecutive full rounds (0 flakes, 0 JS console errors).

```powershell
# Install dev/test dependencies
pip install -r requirements-dev.txt

# Run all 242 Python tests
python -m pytest -q
```

See [docs/testing.md](docs/testing.md) for Playwright regression commands and subsystem coverage details.

---

## Security & Privacy

- **Loopback-Only Binding:** Binds exclusively to `127.0.0.1:8765` (`SingleInstanceHTTPServer`).
- **Request Validation:** Enforces `Host`, `Origin`, and `Sec-Fetch-Site` checks against DNS rebinding and cross-site POSTs, rejects `Transfer-Encoding` and invalid/negative/conflicting `Content-Length`, caps JSON payloads at `2 MB`, and validates `dict` JSON bodies.
- **Static & Avatar Safety:** Path traversal protection via `.resolve()` containment; strict `https://images.chesscomfiles.com` allowlist for PGN and API avatars; zero `innerHTML` or `eval` usage in frontend JS.
- **Verified Engine Downloads:** `install-engines.ps1` verifies exact byte sizes and SHA-256 hashes for all downloaded Stockfish files.
- **Network Usage Transparency:** Chess analysis runs locally, **but** the project connects to the internet in three explicit cases: (1) one-time engine downloads via `install-engines.ps1` (`github.com` / `raw.githubusercontent.com`), (2) optional Chess.com player avatar lookups when loading Chess.com PGNs (`api.chess.com` / `www.chess.com`), and (3) browser loading of verified Chess.com CDN avatar images (`images.chesscomfiles.com`).

See [docs/security.md](docs/security.md) and [SECURITY.md](SECURITY.md).

---

## Known Limitations

- Multi-threaded Stockfish (`Threads=2`, 3 parallel workers) exhibits natural node-budget search variance on boundary moves.
- Cold analysis time depends on CPU speed and thermal headroom.
- After 60 seconds of idle time, the first full-game analysis incurs a ~1.1–1.8 s one-time respawn delay to restart the 3 analysis workers.
- Active 80-ply Stockfish 19 full-game analysis uses ~1.4 GB Working Set (~850 MB Private Bytes) across 4 processes before returning to ~426 MB WS / ~230 MB Private when idle.
- Windows 10/11 is the only currently verified operating system.

See [docs/known-limitations.md](docs/known-limitations.md) for details and future roadmap items.

---

## Documentation Index

- [Architecture](docs/architecture.md) · [Move Classification](docs/classification.md) · [Performance](docs/performance.md) · [Testing](docs/testing.md) · [Security](docs/security.md) · [Asset Generation](docs/asset-generation.md) · [Known Limitations](docs/known-limitations.md)
- [CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)

---

## License & Credits

- **Application Source Code:** Licensed under **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — Copyright (c) 2026 **Ahmet Çolak**. See [LICENSE](LICENSE) and [LICENSE_SCOPE.md](LICENSE_SCOPE.md).
- **First-Party Assets & Generator Scripts** (Premium SVG move badges, panel icons, synthesized chess audio, `grain.png`, and generator scripts): Licensed under **MIT** — see [LICENSES/MIT.txt](LICENSES/MIT.txt).
- **Third-Party Assets & Engines:**
  - **Cburnett Chess Pieces** (Colin M.L. Burnett via Lichess `lila`): `GPL-2.0-or-later`
  - **Wood Board Textures** (Poly Haven): `CC0-1.0`
  - **ECO Opening Dataset** (Lichess `chess-openings` + derived index): `CC0-1.0`
  - **Stockfish 19 & Stockfish.js v19.0.0** (downloaded separately via `install-engines.ps1`): `GPL-3.0`
  - **python-chess** (`GPL-3.0-or-later`) & dev tools (`pytest`, `Pillow`, `numpy`): see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [ASSET_PROVENANCE.md](ASSET_PROVENANCE.md).
