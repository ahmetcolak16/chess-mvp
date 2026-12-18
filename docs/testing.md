# Testing & Coverage

## Development & CI Dependencies

| Category | Packages / Tools | Notes |
|---|---|---|
| Runtime (`requirements.txt`) | `chess==1.11.2` | Python `>=3.8` |
| Dev & Test (`requirements-dev.txt`) | `-r requirements.txt`, `pytest==9.2.0`, `Pillow==13.0.0`, `numpy==2.4.4` | Python `>=3.11` required by `Pillow 13.0.0` and `numpy 2.4.4` |
| Coverage (CI / optional local) | `coverage==7.18.0` | Python `>=3.11`; used for line and branch coverage |
| Browser Regressions (CI / optional local) | Node.js `22`, `@playwright/cli@0.1.27`, Chromium | Installed globally or via `npx --yes --package @playwright/cli@0.1.27` |
| Asset Audio Generator (manual only) | FFmpeg (verified with `8.1.1`) | Needed only to re-run `scripts/generate_sounds.py` |

## Running Automated Tests Locally

```powershell
# Install development, test, and optional coverage dependencies
pip install -r requirements-dev.txt
pip install coverage==7.18.0

# 1. Run all 242 Python unit & integration tests (174 subtests)
python -m pytest -q

# Optional: run with line & branch coverage matching CI
python -m coverage run --branch --source=app,scripts -m pytest -q
python -m coverage report --show-missing
python -m coverage json -o coverage.json
```

To run the 6 Playwright browser regression suites against a running local server (`python app.py`):

```powershell
npm install --global @playwright/cli@0.1.27
playwright-cli install-browser chromium

$suites = @(
    "tests/playwright/http-cache-optimization-regression.js",
    "tests/playwright/drag-subsystem-regression.js",
    "tests/playwright/click-selection-regression.js",
    "tests/playwright/board-interactions-regression.js",
    "tests/playwright/engine-scheduling-regression.js",
    "tests/playwright/right-panel-regression.js"
)
playwright-cli -s=chess-reg open http://127.0.0.1:8765
try {
    foreach ($s in $suites) {
        playwright-cli -s=chess-reg reload | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed to reload before $s" }
        playwright-cli -s=chess-reg run-code --filename $s
        if ($LASTEXITCODE -ne 0) { throw "Failed: $s" }
    }
} finally {
    playwright-cli -s=chess-reg close
}
```

## GitHub Actions CI

The workflow is defined in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) and targets **`windows-latest`** only (matching the verified Windows architecture; no unverified Linux or macOS jobs are included).

> **Status:** This workflow has been prepared and validated locally, but has **not yet been executed on GitHub Actions**. Do not add a CI status badge until the final repository URL is published and a real GitHub run completes.

- **Triggers:** `push` to `main`, `pull_request` targeting `main`, and manual `workflow_dispatch`.
- **Concurrency & Security:** `permissions: contents: read`, `persist-credentials: false`, branch-scoped `concurrency` cancellation, zero secrets/PATs required, and all third-party GitHub Actions pinned to verified full commit SHAs (`node24` releases).
- **Job 1 — `python-tests` (timeout: 15 min):** Uses Python `3.14` with pip caching, installs `requirements.txt`, `requirements-dev.txt`, and `coverage==7.18.0`, executes all 242 Python tests (174 subtests) with line and branch coverage (`--branch --source=app,scripts`), fails on any test error, and uploads `python-coverage-report` (`coverage.json`, `coverage-summary.txt`) as a workflow artifact (14-day retention).
- **Job 2 — `engines-and-playwright` (timeout: 25 min):** Uses Python `3.14` and Node.js `22`, restores an internal private runner cache for the downloaded engine files (never committed to Git and never uploaded as artifacts), runs `.\install-engines.ps1` (which always re-verifies exact byte sizes and SHA-256 checksums), logs CPU info, runs a live UCI `analyse(nodes=1000)` smoke check on both `stockfish-19` and `stockfish-19-lite`, installs pinned `@playwright/cli@0.1.27` and Chromium, starts `python app.py` in the background, waits conditionally for `http://127.0.0.1:8765/api/status`, runs all 6 Playwright regression suites without skips or retries, uploads `playwright-failure-logs` (`ci-logs/`) only on failure, and always shuts down the browser, server process tree, and any lingering `stockfish*` processes (`if: always()`).
- Long-running performance benchmarks are intentionally excluded from push/PR CI runs.

## Verified Local Baseline Results
- **Python (`pytest 9.2.0`):** **242 / 242 PASS**, **174 subtests passed**, `0 failed`.
- **Playwright (5 consecutive full rounds):** **30 / 30 PASS** (`6/6` per round, `0` JS console errors, `0` leftover engine processes).

## Python Line & Branch Coverage (`Coverage.py 7.18.0`, No Exclusions)
- **`app.py` (production core):** **83.75% line** (`2,963 / 3,538`), **74.87% branch** (`1,126 / 1,504`), **81.10% combined**.
  - Key subsystems: Budget & Priority (`97.2%`), ECO Index (`95.2%`), Candidate MultiPV & Brilliant/Great (`94.5%`), Classification & Mate Loss (`92.5%`), Single/Live Analysis (`87.5%`), Full-Game Orchestration (`86.9%`), Engine Pool & Lifecycle (`76.4%`), `BoundedLRUCache` (`74.4%`), HTTP Handler (`69.4%`), PGN & Chess.com Avatars (`24.5%`).
- **`scripts/build_eco_index.py`:** **93.0%** combined.
- **Offline asset generators (`scripts/generate_grain.py`, `scripts/generate_sounds.py`):** 0% in runtime pytest (executed manually for asset regeneration).

## JavaScript Browser Coverage (Playwright V8, Reported Separately)
During basic load, navigation, and variation interaction: `board-interactions.js` **52.87%** bytes (**65.2%** functions), `index.html` inline JS **68.03%** bytes (**71.9%** functions).
