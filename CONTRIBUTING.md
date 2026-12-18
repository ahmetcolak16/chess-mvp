# Contributing to chess-mvp

Thank you for your interest in contributing to **chess-mvp**!

## Development Setup (Windows PowerShell)

Requires Python `>=3.11` (CI uses Python `3.14`) and Node.js `22` for Stockfish 19 Lite and Playwright regressions.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pip install coverage==7.18.0
.\install-engines.ps1
```

`requirements.txt` contains runtime dependencies only (`chess==1.11.2`). `requirements-dev.txt` adds `pytest==9.2.0`, `Pillow==13.0.0`, and `numpy==2.4.4`. `coverage==7.18.0` matches the CI coverage step.

## Running Tests Before Submitting Changes

1. **Python test suite (required):**
   ```powershell
   python -m pytest -q
   ```
   All 242 tests (and 174 subtests) must pass with zero failures. To also generate line and branch coverage matching [`.github/workflows/ci.yml`](.github/workflows/ci.yml):
   ```powershell
   python -m coverage run --branch --source=app,scripts -m pytest -q
   python -m coverage report --show-missing
   ```

2. **Playwright browser regression suites (recommended for UI/API changes):**
   Start `python app.py` in one terminal and run the 6 suites in `tests/playwright/` with pinned `@playwright/cli@0.1.27` and Chromium (see [docs/testing.md](docs/testing.md)).

3. **CI status:**
   The GitHub Actions workflow in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) mirrors these checks on `windows-latest` (`python-tests` and `engines-and-playwright` jobs). It has not yet been executed on GitHub.

## Guidelines
- **Preserve Licensing Integrity:** Do not commit third-party assets without verifiable compatible licenses and entries in `ASSET_PROVENANCE.md` and `THIRD_PARTY_NOTICES.md`.
- **Never Commit Engine Binaries:** Keep Stockfish executables, JS, and WASM files out of Git; users download them via `install-engines.ps1`.
- **Keep Classification Rules Transparent:** Any change to move classification thresholds or multi-stage verification must include unit tests and quality regression evidence.
- **Security First:** Preserve loopback-only binding, `Host`/`Origin` validation, `2 MB` body limits, and avatar URL allowlisting.
- **License Agreement:** By contributing code to this repository, you agree that your contributions will be licensed under `GPL-3.0-or-later` (and first-party assets/generators under `MIT`, per [LICENSE_SCOPE.md](LICENSE_SCOPE.md)).
