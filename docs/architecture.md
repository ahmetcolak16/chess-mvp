# System Architecture

## Overview
`chess-mvp` is a single-host local web application composed of:
- **`app.py` (Backend):** Python `ThreadingHTTPServer` bound to `127.0.0.1:8765`, UCI engine pool orchestration via `python-chess`, ECO opening lookup, move classification, and bounded thread-safe caching.
- **`index.html` & `board-interactions.js` (Frontend):** Zero-dependency Vanilla JavaScript, HTML, and CSS handling board rendering, drag/click interactions, right-click annotations, audio playback, SSE streaming, and bounded client-side LRU caches.
- **Engine Layer (`engines/`):** Official **Stockfish 19** (native) and **Stockfish 19 Lite** (Node.js WASM), installed via `install-engines.ps1` with SHA-256 verification.

## Component & Data Flow

```mermaid
flowchart TD
    User["User (Browser)"] --> BI["board-interactions.js (Drag, Click, Annotations)"]
    BI --> UI["index.html (State, 256-Entry LRU Caches, AbortController)"]
    UI -->|"POST /api/position, /api/analyse, /api/classify"| HTTP["Handler (app.py)"]
    UI -->|"SSE POST /api/live, /api/game/stream"| HTTP
    HTTP --> VAL["Host/Origin/Sec-Fetch-Site & 2 MB JSON Validation"]
    VAL --> ECO["load_book_moves() (data/eco/book_index.json -> TSV fallback)"]
    VAL --> CACHE["BoundedLRUCache (4,096 entries / 32 MB)"]
    VAL --> LIVE["LIVE_ENGINE (1 dedicated UCI process)"]
    VAL --> POOL["ANALYSIS_ENGINES (Lazy 3-worker UCI pool, 60s idle release)"]
```

## Request Lifecycle & Concurrency
1. **Interactive Navigation:** Visual board state updates immediately. Heavy engine calls (`/api/live`, `/api/analyse`, `/api/classify`) use a 45 ms client debounce (bypassed on cache hit) and `AbortController` cancellation.
2. **Monotonic Request IDs:** `advance_request('live', req_id)` and `advance_request('game', req_id)` cancel superseded searches and prevent stale responses from overwriting newer UI state.
3. **Engine Pool Lifecycle:** `connect(engine_id)` closes old engines first, clears `CACHE`, and spawns only `LIVE_ENGINE`. `_ensure_analysis_pool()` lazily spawns 1 worker for single-move analysis or up to `ANALYSIS_WORKERS=3` for full-game analysis. After `CHESS_ANALYSIS_POOL_IDLE_SEC=60` seconds of inactivity, idle analysis workers shut down automatically while `LIVE_ENGINE` stays warm.
