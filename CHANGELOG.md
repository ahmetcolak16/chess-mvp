# Changelog

All notable changes to `chess-mvp` are documented in this file.

## [Unreleased]

### Added
- **Clean Open-Source Licensing & Provenance:** Adopted `GPL-3.0-or-later` for application source code (`LICENSE`, `LICENSE_SCOPE.md`), `MIT` for first-party assets and generator scripts (`LICENSES/MIT.txt`), and full provenance tracking (`ASSET_PROVENANCE.md`, `THIRD_PARTY_NOTICES.md`).
- **Verified Visual & Audio Assets:** Integrated official Lichess Cburnett SVG pieces (`GPL-2.0-or-later`), 10 original Premium SVG move badges (`MIT`), 4 original panel SVG icons (`MIT`), deterministic `grain.png` (`MIT`), Poly Haven CC0 wood textures (`CC0-1.0`), and 4 mathematically synthesized wood chess sounds (`MIT`).
- **SHA-256 Verified Engine Installer:** Hardened `install-engines.ps1` with exact byte-size and SHA-256 verification for official Stockfish 19 (`sf_19`) and Stockfish.js (`v19.0.0`) releases.
- **Precompiled ECO Opening Index:** Added `scripts/build_eco_index.py` and SHA-256-verified `data/eco/book_index.json` with automatic TSV fallback (~52–170× faster opening load).
- **Client & Backend Caching:** Added bounded 256-entry client LRU caches with `AbortController` cancellation and 45 ms rapid-navigation debounce (`index.html`), plus thread-safe `BoundedLRUCache` (4,096 entries / 32 MB) and completed full-game caching (`app.py`).
- **Cold Engine Call Reuse:** Reused already-completed 500k MultiPV=3 snapshots in `great_analysis_snapshot`, skipped degenerate recovery comparisons, and guarded against duplicate MultiPV root moves (~13–14% fewer cold Stockfish calls on 80-ply games).
- **Resource-Aware Engine Pool:** Added lazy analysis worker pool startup, 60-second idle auto-shutdown (`CHESS_ANALYSIS_POOL_IDLE_SEC`), and non-overlapping engine switching (-66% idle Working Set, -72% idle Private Bytes, -88% switch peak).
- **HTTP & Avatar Security Hardening:** Enforced `Host`/`Origin`/`Sec-Fetch-Site` validation, strict `Content-Length` / `Transfer-Encoding` / JSON object validation, and trusted `https://images.chesscomfiles.com` avatar URL allowlisting.
- **Comprehensive Test Suite:** Expanded automated verification to 242 Python tests (174 subtests, 83.75% line / 74.87% branch coverage on `app.py`) and 6 Playwright browser regression suites (30/30 across 5 consecutive rounds).

### Removed
- Removed unverified third-party chess pieces, old PNG move badges, Sounddogs audio files, and `terminal_logo.png` (removing `Pillow` from runtime `requirements.txt`).
- Removed leftover `POST PATH:` debug print in `app.py`.
