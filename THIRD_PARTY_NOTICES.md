# Third-Party Notices

This project includes third-party assets that are governed by their own respective licenses and are **not** original works of the project owner nor licensed under MIT.

---

## Cburnett Chess Piece Set

- **Files:** `pieces/cburnett/{wK,wQ,wR,wB,wN,wP,bK,bQ,bR,bB,bN,bP}.svg`
- **Author:** Colin M.L. Burnett (`https://en.wikipedia.org/wiki/User:Cburnett`)
- **Source:** Lichess (`https://github.com/lichess-org/lila`, commit `6a5f9bd585fded01bc43d417e006ffdea300c5cf`, path `public/piece/cburnett/`)
- **License:** GNU General Public License, version 2 or later (`GPLv2+`)
- **License Text:** See [`LICENSES/GPL-2.0.txt`](LICENSES/GPL-2.0.txt)

### GPLv2+ Compliance & Project License Notes

1. The Cburnett SVG files are distributed under **GPLv2+** as documented in Lichess's official `COPYING.md`.
2. When redistributing these SVG files, you must retain copyright and license notices, provide a copy of the GPL-2.0 license text (`LICENSES/GPL-2.0.txt`), and make any modifications to the SVG files available under GPLv2+ terms.
3. `chess-mvp` adopts **GPL-3.0-or-later** for its original application source code (see [`LICENSE`](LICENSE) and [`LICENSE_SCOPE.md`](LICENSE_SCOPE.md)), which is directly compatible with the **GPLv2+** ("version 2 or later") terms of the Cburnett piece set.
4. Note: `lila/COPYING.md` does not list a specific copyright year for Colin M.L. Burnett's Cburnett set; therefore no copyright year has been assumed or fabricated here.

---

## Poly Haven Wood Veneer Textures

- **Files:** `assets/wood/white-maple.jpg`, `assets/wood/walnut.jpg`
- **Author:** Jenelle van Heerden (via Poly Haven)
- **Sources:**
  - `https://polyhaven.com/a/white_maple_veneer`
  - `https://polyhaven.com/a/walnut_veneer`
- **License:** CC0 1.0 Universal (`https://polyhaven.com/license`, local copy [`LICENSES/CC0-1.0.txt`](LICENSES/CC0-1.0.txt)) — Public Domain dedication; free to use, modify, and redistribute including commercially.
- **Verification:** Both local files match the official Poly Haven 1K Diffuse JPG files byte-for-byte (SHA-256 recorded in [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md)).

---

## Lichess ECO Chess Opening Dataset

- **Files:** `data/eco/{a,b,c,d,e}.tsv` (3,810 opening lines total: 817 / 772 / 1,250 / 614 / 357) and derived precompiled index `data/eco/book_index.json` (generated deterministically via `scripts/build_eco_index.py`, retaining `CC0-1.0`).
- **Source:** Lichess (`https://github.com/lichess-org/chess-openings`, commit `4b8622759e7ae6f93f011cc6c83a3823401ab45e`, `2026-08-04T02:17:01Z`)
- **License:** Creative Commons Zero v1.0 Universal (`CC0-1.0`) — Public Domain dedication; free for commercial use, modification, and redistribution without attribution requirement.
- **License Text:** See [`LICENSES/CC0-1.0.txt`](LICENSES/CC0-1.0.txt)
- **Verification:** All 5 TSV files match the pinned upstream commit byte-for-byte without modification (SHA-256 recorded in [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md)).

---

## Chess Engines (Downloaded at Install Time)

### Stockfish 19

- **Source:** Official Stockfish (`https://github.com/official-stockfish/Stockfish/releases/tag/sf_19`)
- **Distribution:** Not committed to this Git repository; downloaded directly from the official release by `install-engines.ps1` with SHA-256 verification.
- **License:** GNU General Public License v3.0 (`GPL-3.0`) — see [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) and [`engines/LICENSE-Stockfish.txt`](engines/LICENSE-Stockfish.txt).
- **NNUE Network:** `nn-1a298aa575a0.nnue` is embedded in the official binary under GPLv3; trained on Leela Chess Zero data provided under ODbL 1.0 (`https://opendatacommons.org/licenses/odbl/odbl-10.txt`).
- **Integration Architecture:** Executed strictly as an external subprocess communicating via standard UCI text protocol over `stdin`/`stdout` (no static or dynamic linking, no source modifications).

### Stockfish 19 Lite (`stockfish.js`)

- **Source:** `https://github.com/nmrugg/stockfish.js/releases/tag/v19.0.0`
- **Distribution:** Not committed to this Git repository; downloaded directly from the official release by `install-engines.ps1` with SHA-256 verification.
- **License:** GNU General Public License v3.0 (`GPL-3.0`) — see [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) and [`engines/LICENSE-Stockfish-js.txt`](engines/LICENSE-Stockfish-js.txt).

---

## Python Runtime & Development Dependencies

- **`chess` (`python-chess` `1.11.2`):** Copyright (C) Niklas Fiekas and contributors. Licensed under **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — see [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt). Directly imported into `app.py` (sole runtime dependency in `requirements.txt`).
- **Development / Asset-Generation Dependencies (`requirements-dev.txt`, not required at runtime):**
  - `Pillow` (`13.0.0`): Copyright © 1997-2011 by Secret Labs AB, Copyright © 1995-2011 by Fredrik Lundh and contributors, Copyright © 2010 by Jeffrey A. Clark and contributors. Licensed under **MIT-CMU** — see [`LICENSES/Pillow-MIT-CMU.txt`](LICENSES/Pillow-MIT-CMU.txt) (used only by `scripts/generate_grain.py`).
  - `numpy` (`2.4.4`): `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` (used only by `scripts/generate_sounds.py`).
  - `pytest` (`9.2.0`): `MIT` (optional test runner; its transitive dev dependencies `iniconfig`, `pluggy`, `packaging`, `Pygments`, and `colorama` use MIT / BSD / Apache-2.0 OR BSD-2-Clause).
  - Non-Python tool: `FFmpeg` (used only externally by `scripts/generate_sounds.py` when regenerating MP3 files; not bundled).
- **Python Version Requirement:** Python `3.8+` for runtime (`chess==1.11.2`); Python `3.11+` for development/asset generation (`Pillow==13.0.0` and `numpy==2.4.4`).

> **Overall Project License:** The original application source code of `chess-mvp` is licensed under **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)**, `Copyright (c) 2026 Ahmet Çolak` (see [`LICENSE`](LICENSE) and [`LICENSE_SCOPE.md`](LICENSE_SCOPE.md)). Original first-party assets (move badges, panel SVG icons, synthesized sounds, procedural grain texture) are additionally offered under the **MIT License** ([`LICENSES/MIT.txt`](LICENSES/MIT.txt)) to the extent licensable.

---

## JavaScript & External Browser Tooling

- **Application JavaScript (`index.html`, `board-interactions.js`, `tests/playwright/*.js`):** 100% original vanilla JavaScript with **zero** third-party CDN links, **zero** npm runtime dependencies, and **zero** bundled third-party JS libraries.
- **Node.js (`v22.22.1`):** External system runtime (`https://nodejs.org`, `MIT` license) — not bundled; used optionally for Stockfish 19 Lite and Playwright CLI.
- **Playwright (`1.63.0` / `@playwright/cli`):** External development/test tool (`https://github.com/microsoft/playwright`, `Apache-2.0` license, GPLv3+ compatible) — not bundled.
- **Stockfish.js (`v19.0.0`):** See the Chess Engines section above (`GPL-3.0`).

---

## First-Party / Original Project Assets (Clarification)

### Move Classification Badges (`assets/move-icons/*.svg`)

- **Files:** `assets/move-icons/{brilliant,great,best,excellent,good,book,inaccuracy,mistake,blunder,miss}.svg`
- **Status:** Original, AI-assisted programmatic SVG vector assets created specifically for `chess-mvp` via `badge-designs/generate_badges.py`. They are **not** third-party assets and do not incorporate any external SVG paths, icon packs, fonts, or rasters.
- **License:** Offered under the **MIT License** ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`) to the extent applicable intellectual property rights and tool terms of service permit.
- **Provenance & Checksums:** See [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md).

### Panel SVG Icons (`assets/panel/*.svg`)

- **Files:** `assets/panel/{board-rotate,nav-skip,nav-step,tools}.svg`
- **Status:** Original first-party SVG icons created for `chess-mvp`. Not third-party assets.
- **License:** Offered under the **MIT License** ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`) to the extent licensable.
- **Provenance & Checksums:** See [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md).

### Procedural Background Grain Texture (`assets/grain.png`)

- **File:** `assets/grain.png`
- **Status:** Original deterministic procedural RGBA texture generated by `scripts/generate_grain.py` (`SEED = 20261218`). Not a third-party asset.
- **License:** Offered under the **MIT License** ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`).
- **Provenance & Checksums:** See [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md).

### Procedural Chess Sound Effects (`assets/sounds/chess/*.mp3`)

- **Files:** `assets/sounds/chess/{move-self,capture,castle,move-check}.mp3`
- **Status:** Original mathematically synthesized audio assets generated deterministically by `scripts/generate_sounds.py` (`SEED = 20261218`, Python `3.14.3`, FFmpeg `8.1.1`) without any external audio samples or recordings. Not third-party assets.
- **License:** Offered under the **MIT License** ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`).
- **Provenance & Checksums:** See [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md).

### Panel Control Icons (`assets/panel/*.svg`)

- **Files:** `assets/panel/{board-rotate,nav-skip,nav-step,tools}.svg`
- **Status:** Original, AI-assisted SVG source authored directly as geometry for the panel controls in `chess-mvp`.
- **License Plan:** Intended for release under the **MIT License** under the same plan as the original move classification badges.
- **Source & Checksums:** See [`ASSET_PROVENANCE.md`](ASSET_PROVENANCE.md).
