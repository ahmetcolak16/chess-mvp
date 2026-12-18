# License Scope (`chess-mvp`)

This document defines the exact license applicable to every file category in `chess-mvp`.
All third-party assets and dependencies retain their own upstream licenses without modification.

---

## 1. Original Application Source Code — `GPL-3.0-or-later`

- **Copyright:** `Copyright (c) 2026 Ahmet Çolak`
- **License:** GNU General Public License v3.0 or later (`GPL-3.0-or-later`)
- **Full License Text:** [`LICENSE`](LICENSE) / [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt)
- **Covered Files:**
  - Backend & evaluation scripts: `app.py`, `reliability_eval.py`
  - Frontend (vanilla HTML/CSS/JS): `index.html`, `board-interactions.js`
  - Installer & utility scripts: `install-engines.ps1`, `stop-servers.ps1`, `stop-servers.cmd`
  - Automated tests & fixtures: `tests/**/*.py`, `tests/playwright/*.js`, `tests/fixtures/*`, `example.pgn`
  - Project documentation: `PRODUCT.md`, `RELIABILITY.md`, `GREAT_CLASSIFICATION.md`, `ROZET_SINIFLANDIRMA.md`, `ROZET_FLOWCHART.md`, `RELEASE_CHECKLIST.md`, `engines/README.md`, `engines/catalog.json`, `data/eco/README.md`

> **Why `GPL-3.0-or-later`:** `app.py` directly imports `python-chess` (`chess==1.11.2`, `GPL-3.0-or-later`), and the repository includes Cburnett chess pieces (`GPL-2.0-or-later`, which is compatible with GPLv3 via its "or later" clause). Adopting `GPL-3.0-or-later` ensures full license harmony across the entire application and all bundled assets.
>
> **Authorship Verification Note:** Git history shows a single commit author (`Ahmet Colak <ahmetcolak1655@gmail.com>`), confirming there are no external Git contributors. However, a single Git author alone does **not** legally prove original copyright ownership of every committed file; therefore every active visual, audio, texture, opening, and engine asset has been independently audited against official upstream sources or deterministic generator scripts.

---

## 2. Original First-Party Assets & Asset Generator Scripts — `MIT` (GPLv3+ Compatible)

- **Copyright:** `Copyright (c) 2026 Ahmet Çolak`
- **License:** MIT License (`MIT`), offered to the extent copyright/licensing rights apply (including AI-assisted and procedurally generated assets, subject to applicable law and tool terms of service). Because `MIT` is permissive and GPLv3-compatible, these assets and their standalone generator scripts may be reused independently under `MIT` while also remaining fully compatible when distributed as part of the `GPL-3.0-or-later` repository.
- **Full License Text:** [`LICENSES/MIT.txt`](LICENSES/MIT.txt)
- **Covered Assets:**
  - Move classification badges: `assets/move-icons/{brilliant,great,best,excellent,good,book,inaccuracy,mistake,blunder,miss}.svg` (and source copies in `badge-designs/premium/*.svg`)
  - Panel SVG icons: `assets/panel/{board-rotate,nav-skip,nav-step,tools}.svg`
  - Synthesized chess sound effects: `assets/sounds/chess/{move-self,capture,castle,move-check}.mp3`
  - Procedural background grain texture: `assets/grain.png`
- **Covered Standalone Generator Scripts (MIT):**
  - `scripts/build_eco_index.py` (deterministically compiles `data/eco/book_index.json` from CC0 TSVs)
  - `scripts/generate_grain.py` (generates `assets/grain.png`)
  - `scripts/generate_sounds.py` (generates `assets/sounds/chess/*.mp3`)
  - `badge-designs/generate_badges.py` (generates `badge-designs/premium/*.svg` → `assets/move-icons/*.svg`)
  - Helper preview/doc scripts (dev-only, excluded from minimal runtime): `scripts/sound-preview.html`, `badge-designs/build_preview.py`, `badge-designs/build_docs.py`, `badge-designs/build_premium_preview.py`

---

## 3. Third-Party Bundled Assets (Retain Upstream Licenses)

| Asset Path | Upstream Source | SPDX License | Local License Text |
| --- | --- | --- | --- |
| `pieces/cburnett/*.svg` (12 files) | Lichess (`lichess-org/lila`, Colin M.L. Burnett) | `GPL-2.0-or-later` | [`LICENSES/GPL-2.0.txt`](LICENSES/GPL-2.0.txt) |
| `assets/wood/white-maple.jpg`, `assets/wood/walnut.jpg` | Poly Haven (Jenelle van Heerden) | `CC0-1.0` | [`LICENSES/CC0-1.0.txt`](LICENSES/CC0-1.0.txt) |
| `data/eco/{a,b,c,d,e}.tsv` + derived `data/eco/book_index.json` | Lichess (`lichess-org/chess-openings`) | `CC0-1.0` | [`LICENSES/CC0-1.0.txt`](LICENSES/CC0-1.0.txt) |

---

## 4. External Runtime / Install-Time Dependencies (Not Committed to Git)

| Component | Version | How Obtained | SPDX License | Local License Text |
| --- | --- | --- | --- | --- |
| Stockfish 19 (`engines/stockfish-19/stockfish.exe`) | `sf_19` | Downloaded by `install-engines.ps1` (`.gitignore`) | `GPL-3.0-only` | [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) |
| Stockfish 19 Lite (`engines/stockfish-19-lite/*`) | `v19.0.0` | Downloaded by `install-engines.ps1` (`.gitignore`) | `GPL-3.0-only` | [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) |
| `chess` (`python-chess`) | `1.11.2` | Installed via `requirements.txt` | `GPL-3.0-or-later` | [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) |
| `Pillow` | `13.0.0` | Installed via `requirements-dev.txt` (asset gen only) | `MIT-CMU` | [`LICENSES/Pillow-MIT-CMU.txt`](LICENSES/Pillow-MIT-CMU.txt) |
| `numpy` | `2.4.4` | Installed via `requirements-dev.txt` (asset gen only) | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | Upstream `.dist-info` |
| `pytest` (+ 5 transitive dev deps) | `9.2.0` | Installed via `requirements-dev.txt` (test only) | `MIT` (+ BSD / Apache-2.0) | Upstream `.dist-info` |
| Node.js / Playwright CLI / FFmpeg | `v22.22.1` / `1.63.0` / `8.1.1` | External system tools (not bundled) | `MIT` / `Apache-2.0` / `GPL/LGPL` | External |

---

## 5. Non-Release Workspace Files

The following files currently present in the local working directory are **not** part of the application distribution and are excluded from the planned clean release (see [`RELEASE_CHECKLIST.md`](RELEASE_CHECKLIST.md)):

- Non-release / scratch workspace artifacts: `Akilli_Musteri_Iliskileri_Sunum.pptx` (unrelated file), `result.json` (24.15 MB), `debug.log`, `chess-mvp-sorunlar.txt`, `chess-map.gv`, `chess-map.svg`, `output/`, `.playwright-cli/`, `.playwright-mcp/`, `.tools-venv/`.
