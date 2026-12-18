# Asset Provenance

This document records the origin, licensing, and cryptographic verification of visual assets used in `chess-mvp`.

## Chess Pieces — Cburnett Set (`pieces/cburnett/`)

- **Asset Set:** Cburnett chess pieces (12 SVG files)
- **Original Author / Designer:** Colin M.L. Burnett (`https://en.wikipedia.org/wiki/User:Cburnett`)
- **Upstream Repository:** `https://github.com/lichess-org/lila`
- **Upstream Directory:** `https://github.com/lichess-org/lila/tree/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett`
- **Pinned Commit SHA:** `6a5f9bd585fded01bc43d417e006ffdea300c5cf`
- **Commit Timestamp (UTC):** `2026-12-18T09:56:21Z`
- **License (verified via `COPYING.md`):** GNU General Public License, version 2 or later (`GPLv2+`)
- **License Reference (upstream):** `https://github.com/lichess-org/lila/blob/6a5f9bd585fded01bc43d417e006ffdea300c5cf/COPYING.md` (line 41)
- **Full License Text (local):** [`LICENSES/GPL-2.0.txt`](LICENSES/GPL-2.0.txt) (downloaded verbatim from `https://www.gnu.org/licenses/old-licenses/gpl-2.0.txt`)
- **Modifications:** None. All 12 SVG files were downloaded verbatim from the pinned commit above and are unmodified.

### File Inventory & SHA-256 Verification

| Local Path | Upstream Raw URL | Size (bytes) | SHA-256 |
| --- | --- | ---: | --- |
| `pieces/cburnett/wK.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/wK.svg` | 642 | `09837f1f99dae2d05c2a0bfb5ce0fb9f37a95b124de44f428a08ae18d7b7c557` |
| `pieces/cburnett/wQ.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/wQ.svg` | 827 | `9c0a960b360e08cea48eedab54e852107145de289b81a82fe27942045e2ab665` |
| `pieces/cburnett/wR.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/wR.svg` | 531 | `05746153e11de3ff4a43d6725f704e226e5d5b49c6ff170ed598d3e9883f2cd5` |
| `pieces/cburnett/wB.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/wB.svg` | 755 | `8bf4f38cc170686775f81158934301942b07e3f1162e76c6305e76d66aaa0910` |
| `pieces/cburnett/wN.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/wN.svg` | 648 | `43d8bed9cd40836335072a20f52d30237e6e2cbe304ffb13e258fa1d576c156a` |
| `pieces/cburnett/wP.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/wP.svg` | 455 | `a8bd79f344ea69a577cdd7b11cbab7bbebfc157cce01c6d29b8f2edf1c44068e` |
| `pieces/cburnett/bK.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/bK.svg` | 815 | `2dc3caba39a67a707ebc27f4e41b727dd5252f4f49da695fc15cc2589dd92a47` |
| `pieces/cburnett/bQ.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/bQ.svg` | 965 | `2d0162d1fe776ac5a4d307d4f6e5960804273edc0d3743f1c97a158f5a64c4b1` |
| `pieces/cburnett/bR.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/bR.svg` | 612 | `5928b86919ae815f5d35dea8a25f5a84c3f8839468a137e429d42f618185cbcd` |
| `pieces/cburnett/bB.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/bB.svg` | 738 | `48ff9dba84dae861b1a81ac58f4647e05cee8a827acad1618bf11beaedcce60d` |
| `pieces/cburnett/bN.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/bN.svg` | 837 | `72e1565fbc9024015dcb6ee28d918c876523119f6f552c0a40d3118c13a67e13` |
| `pieces/cburnett/bP.svg` | `https://raw.githubusercontent.com/lichess-org/lila/6a5f9bd585fded01bc43d417e006ffdea300c5cf/public/piece/cburnett/bP.svg` | 353 | `93e11e46deceff0768211a28df3e39c6d3427aa172bdb5e3928b025bd2858587` |

---

## Move Classification Badges — Premium SVG Set (`assets/move-icons/`)

- **Asset Set:** `chess-mvp` Premium move classification badges (10 SVG files)
- **Origin / Creation Method:** Original, AI-assisted programmatic SVG vector artwork generated specifically for `chess-mvp` via [`badge-designs/generate_badges.py`](badge-designs/generate_badges.py) (zero copied icons, zero third-party SVG paths, zero external fonts, zero embedded rasters, zero generative image models).
- **Design Specification & Validation:** [`badge-designs/DESIGN_SYSTEM.md`](badge-designs/DESIGN_SYSTEM.md), [`badge-designs/VALIDATION_REPORT.md`](badge-designs/VALIDATION_REPORT.md)
- **License:** MIT License ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`), offered to the extent applicable copyright/ownership rights and AI tool terms of service permit. See [`LICENSE_SCOPE.md`](LICENSE_SCOPE.md).
- **Reproducibility:** Run `python badge-designs/generate_badges.py` to deterministically reproduce the source files in `badge-designs/premium/`.

### File Inventory & SHA-256 Verification

| Local Path | Source Generator Output | Size (bytes) | SHA-256 |
| --- | --- | ---: | --- |
| `assets/move-icons/brilliant.svg` | `badge-designs/premium/brilliant.svg` | 2065 | `5e05811ddbcf0be2582a65a1c903b7ca1cce7e3ec682d7fbe4ebbfd69d1b0dff` |
| `assets/move-icons/great.svg` | `badge-designs/premium/great.svg` | 2019 | `1246affd255cd92a38764c9da226fc5c5d1507ce46d48568f906179e3b32eb51` |
| `assets/move-icons/best.svg` | `badge-designs/premium/best.svg` | 1691 | `6fbd9feab2330c63c8e6ac56746312ed1560e8838ccd562a049688ef852ebb63` |
| `assets/move-icons/excellent.svg` | `badge-designs/premium/excellent.svg` | 2039 | `eed04f801c17c79a62c779ffcd850f2a623caf2e33bd09eb4d558c2e16f61db5` |
| `assets/move-icons/good.svg` | `badge-designs/premium/good.svg` | 1689 | `aa91bee79f27b08d1fc74c1d621052b281e375efa53e7e1385cc1525fd3d7269` |
| `assets/move-icons/book.svg` | `badge-designs/premium/book.svg` | 1855 | `b5007a75a27a229cb1e613d4376438de8c4f435b5be622dcc192875fcdfb63e` |
| `assets/move-icons/inaccuracy.svg` | `badge-designs/premium/inaccuracy.svg` | 1822 | `2ba776a883bf2cb10739189d829b9ed80968e270a60dba05f64289bfda29b628` |
| `assets/move-icons/mistake.svg` | `badge-designs/premium/mistake.svg` | 1933 | `42abb4ffe40096ec40271d683c94b1b8d0b08f694312608c4adf46fdd33d2f88` |
| `assets/move-icons/blunder.svg` | `badge-designs/premium/blunder.svg` | 2499 | `d374a69f8e620d2e271cc4b6816a338a6bc452805fc318b65081286d17dec904` |
| `assets/move-icons/miss.svg` | `badge-designs/premium/miss.svg` | 2443 | `474c8892fc3c9a5cfbc8c1093820afe3ddb0d2f952cc201f61791d1235918247` |

---

## Board Wood Textures (`assets/wood/`)

- **Asset Set:** Poly Haven wood veneer diffuse textures (2 JPEG files, unmodified)
- **Original Author / Creator:** Jenelle van Heerden (via Poly Haven)
- **License:** CC0 1.0 Universal (`https://polyhaven.com/license`) — Public Domain; free to use, modify, and redistribute including commercially.
- **Local Attribution File:** [`assets/wood/CREDITS.txt`](assets/wood/CREDITS.txt)
- **Modifications:** None. Both files match the official Poly Haven 1K Diffuse JPG downloads byte-for-byte (SHA-256 verified); rotation and per-square cropping are applied purely via CSS.

### File Inventory & SHA-256 Verification

| Local Path | Official Poly Haven Asset & Download URL | Resolution | Size (bytes) | SHA-256 |
| --- | --- | --- | ---: | --- |
| `assets/wood/white-maple.jpg` | White Maple Veneer — `https://polyhaven.com/a/white_maple_veneer` (`https://dl.polyhaven.org/file/ph-assets/Textures/jpg/1k/white_maple_veneer/white_maple_veneer_diff_1k.jpg`) | `1024 × 1024` | 443279 | `0cdcb6d726ca7e6039ab0eeb2b1828a0ef188b43c2370972cf6eebeaff76aaa0` |
| `assets/wood/walnut.jpg` | Walnut Veneer — `https://polyhaven.com/a/walnut_veneer` (`https://dl.polyhaven.org/file/ph-assets/Textures/jpg/1k/walnut_veneer/walnut_veneer_diff_1k.jpg`) | `1024 × 1024` | 496596 | `d8c971e403b185b5c350d1e6fa75c3e7fcc36130781c7686263f6bcd23ac4db1` |

---

## Procedural Background Grain Texture (`assets/grain.png`)

- **Asset:** Tileable background grain overlay (`assets/grain.png`)
- **Origin / Creation Method:** Original procedural asset deterministically generated by [`scripts/generate_grain.py`](scripts/generate_grain.py) using Python's standard `random.Random(20261218)` PRNG (`256 × 256` RGBA, constant RGB `(255, 255, 255)`, discrete-uniform alpha noise in `[0, 24]`).
- **License:** MIT License ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`). See [`LICENSE_SCOPE.md`](LICENSE_SCOPE.md).
- **Reproducibility:** Run `python scripts/generate_grain.py` to deterministically reproduce the exact byte-for-byte file below.

| Local Path | Generator Script & Seed | Resolution | Size (bytes) | SHA-256 |
| --- | --- | --- | ---: | --- |
| `assets/grain.png` | `scripts/generate_grain.py` (`SEED = 20261218`) | `256 × 256` RGBA | 61755 | `85044301390ee7bdfe4555e2ea5393236053fbfd15f51aed28bd22547869b42a` |

---

## Procedural Chess Sound Effects (`assets/sounds/chess/`)

- **Asset Set:** 4 original mathematically synthesized wood-on-wood chess sound effects (`48 kHz`, Stereo, `128 kbps` MP3, stripped metadata)
- **Origin / Creation Method:** 100% original physical-modeling DSP synthesis via [`scripts/generate_sounds.py`](scripts/generate_sounds.py) (`SEED = 20261218`) using heavily damped hardwood modal resonators, band-pass filtered short contact-noise transients, damped board-body thump with impact pitch droop, and subtle early reflections. Zero external audio samples, recordings, or slicing.
- **Build Toolchain Versions:** Python `3.14.3`, FFmpeg `8.1.1-essentials_build-www.gyan.dev` (`libmp3lame`, `-fflags +bitexact -map_metadata -1 -write_xing 0`).
- **License:** MIT License ([`LICENSES/MIT.txt`](LICENSES/MIT.txt), `Copyright (c) 2026 Ahmet Çolak`). See [`LICENSE_SCOPE.md`](LICENSE_SCOPE.md).
- **Reproducibility:** Run `python scripts/generate_sounds.py` to deterministically reproduce all 4 MP3 files byte-for-byte.

### File Inventory & SHA-256 Verification

| Local Path | Acoustic Role | Duration | Peak / RMS (dBFS) | Size (bytes) | SHA-256 |
| --- | --- | ---: | --- | ---: | --- |
| `assets/sounds/chess/move-self.mp3` | Warm wooden placement | 192.0 ms | -1.7 / -24.4 | 3092 | `5ecdb11a0edfcc5a29f2f37e2fab5cdece63ea8e85fc4be58a44920e6d84a5a8` |
| `assets/sounds/chess/capture.mp3` | Crisp two-piece wooden collision | 288.0 ms | -1.6 / -26.6 | 4628 | `241ec19e3b0abbc712667d0256ba2bc1db0c5f8e0837783f71865e7ff5b57797` |
| `assets/sounds/chess/castle.mp3` | Natural dual-tap king + rook placement | 312.0 ms | -1.5 / -23.8 | 5012 | `bb54a8e072434d383bd849336eeacaa939c22dc355aa9b6fbf42f505934bf9a2` |
| `assets/sounds/chess/move-check.mp3` | Bright, distinct hardwood check snap | 288.0 ms | -1.8 / -25.0 | 4628 | `3e11f84175661de299d86fd4f1384a1f11ea562c81e60b971ae1a09ecfa0da74` |

---

## ECO Chess Opening Dataset (`data/eco/`)

- **Asset Set:** Lichess ECO chess opening dataset (`a.tsv` – `e.tsv`, 5 UTF-8 TSV files, **3,810** opening lines total)
- **Upstream Repository:** `https://github.com/lichess-org/chess-openings`
- **Verified Commit SHA:** `4b8622759e7ae6f93f011cc6c83a3823401ab45e`
- **Commit Timestamp (UTC):** `2026-08-04T02:17:01Z` (`Merge pull request #386 from zl050/add-b21-smith-morra-fianchetto-lines`)
- **License:** Creative Commons Zero v1.0 Universal (`CC0-1.0`) — Public Domain; free for commercial use, modification, and redistribution without restriction.
- **Full License Text (local):** [`LICENSES/CC0-1.0.txt`](LICENSES/CC0-1.0.txt) (downloaded verbatim from `https://raw.githubusercontent.com/lichess-org/chess-openings/4b8622759e7ae6f93f011cc6c83a3823401ab45e/COPYING.txt`)
- **Modifications:** None. All 5 TSV files match the upstream commit byte-for-byte (SHA-256 verified) and are not merged with any other dataset.

### File Inventory & SHA-256 Verification

| Local Path | Upstream Raw URL | Records | Size (bytes) | SHA-256 |
| --- | --- | ---: | ---: | --- |
| `data/eco/a.tsv` | `https://raw.githubusercontent.com/lichess-org/chess-openings/4b8622759e7ae6f93f011cc6c83a3823401ab45e/a.tsv` | 817 | 66338 | `41722fa3d44f294357326fe2ca1b956d9e56490b30efcfa68db61114c9df7e10` |
| `data/eco/b.tsv` | `https://raw.githubusercontent.com/lichess-org/chess-openings/4b8622759e7ae6f93f011cc6c83a3823401ab45e/b.tsv` | 772 | 77372 | `310f0997d5a26ac6c9abfabac028e47e78f24356a6ba322cfffbf8f5a3f88d25` |
| `data/eco/c.tsv` | `https://raw.githubusercontent.com/lichess-org/chess-openings/4b8622759e7ae6f93f011cc6c83a3823401ab45e/c.tsv` | 1250 | 132306 | `b2e64f32e42e6418b327d03a55af65f3a18e762f7cbc0efffc7e9d1ed3aa7343` |
| `data/eco/d.tsv` | `https://raw.githubusercontent.com/lichess-org/chess-openings/4b8622759e7ae6f93f011cc6c83a3823401ab45e/d.tsv` | 614 | 69199 | `58cad40b886bd499717eabcce281d4bfcf00eeadbdc00552f42042cf4aac50d2` |
| `data/eco/e.tsv` | `https://raw.githubusercontent.com/lichess-org/chess-openings/4b8622759e7ae6f93f011cc6c83a3823401ab45e/e.tsv` | 357 | 42837 | `f1f8494f488f660e284f23527d5acfbeccdbbc3acc76e74f05d125f39d2f8a74` |
| `data/eco/book_index.json` *(derived)* | Deterministically compiled from `a.tsv`–`e.tsv` via `scripts/build_eco_index.py` (`schema_version=1`, `CC0-1.0`) | 5478 pos. | 748460 | `ff708edd1ae00793009acdf2c0f13c2c066d284e49e79c133d4fbb4e79682a54` |

---

## Chess Engines — Install-Time Official Downloads (`engines/`)

> **Distribution Policy (Option C):** Engine binaries (`stockfish.exe`, `stockfish-19-lite-single.js`, `stockfish-19-lite-single.wasm`) are **excluded from Git** (`.gitignore`, verified absent from Git index and history) and downloaded directly from official upstream GitHub Releases during setup via [`install-engines.ps1`](install-engines.ps1) with mandatory SHA-256 verification.

### Stockfish 19 (Native Windows x86-64 Universal)

- **Upstream Repository & Release:** `https://github.com/official-stockfish/Stockfish/releases/tag/sf_19` (published `2026-09-05T08:33:17Z`)
- **License:** GNU General Public License v3.0 (`GPL-3.0`) — see [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) and [`engines/LICENSE-Stockfish.txt`](engines/LICENSE-Stockfish.txt)
- **Embedded NNUE Network:** `nn-1a298aa575a0.nnue` (compiled directly into `stockfish.exe`; distributed under GPLv3 as part of Stockfish; trained on Leela Chess Zero data provided under ODbL 1.0 per official Stockfish `sf_19` `README.md`).
- **Build Info:** `x86-64-avxvnni`, `g++ 15.2.0` on MinGW64 (`64bit VNNI BMI2 AVX2 SSE41 SSSE3 SSE2 POPCNT`). Unmodified official binary.

### Stockfish 19 Lite (Node.js / WASM Single-Threaded)

- **Upstream Repository & Release:** `https://github.com/nmrugg/stockfish.js/releases/tag/v19.0.0` (published `2026-09-15T19:07:56Z`)
- **License:** GNU General Public License v3.0 (`GPL-3.0`) — see [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) and [`engines/LICENSE-Stockfish-js.txt`](engines/LICENSE-Stockfish-js.txt)

### Engine Artifact SHA-256 Verification Table

| Artifact | Official Release URL | Size (bytes) | SHA-256 |
| --- | --- | ---: | --- |
| `stockfish-windows-x86-64-universal.zip` (archive) | `https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip` | 81431614 | `3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7` |
| `engines/stockfish-19/stockfish.exe` (extracted) | Extracted from `sf_19` archive above | 103046300 | `45bc8e4969147db9c2eb533810637994619bff0eacc81ccfd9854394901bcbd0` |
| `engines/stockfish-19-lite/stockfish-19-lite-single.js` | `https://github.com/nmrugg/stockfish.js/releases/download/v19.0.0/stockfish-19-lite-single.js` | 21415 | `d3344124ab067fb0b90ee77873bb8e9fbf5fc01bc525fe714b0f942581e889e6` |
| `engines/stockfish-19-lite/stockfish-19-lite-single.wasm` | `https://github.com/nmrugg/stockfish.js/releases/download/v19.0.0/stockfish-19-lite-single.wasm` | 1787571 | `57ac2d72312aba346760e3f173f687a8c211208e97a87268436f7f0e10bb5387` |

---

## Python Runtime & Development Dependencies (`requirements.txt`, `requirements-dev.txt`)

- **Minimum Python Version:** **Python 3.8+** for runtime (`chess==1.11.2`); **Python 3.11+** for development/asset generation (`Pillow==13.0.0` and `numpy==2.4.4`; `pytest==9.2.0` requires `>=3.10`). Verified on Python `3.14.3`.
- **Non-Python Build Tool:** `FFmpeg` (`8.1.1-essentials_build-www.gyan.dev`) is required only when regenerating MP3 sound effects via `scripts/generate_sounds.py` (not required at runtime).

| Package | Pinned Version | Category | Official Source | SPDX License | Local License Text |
| --- | --- | --- | --- | --- | --- |
| `chess` (`python-chess`) | `1.11.2` | Runtime (`requirements.txt`) | `https://github.com/niklasf/python-chess` | `GPL-3.0-or-later` | [`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt) |
| `Pillow` | `13.0.0` | Dev / Asset Gen (`requirements-dev.txt`) | `https://github.com/python-pillow/Pillow` | `MIT-CMU` | [`LICENSES/Pillow-MIT-CMU.txt`](LICENSES/Pillow-MIT-CMU.txt) |
| `numpy` | `2.4.4` | Dev / Asset Gen (`requirements-dev.txt`) | `https://numpy.org` | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | Upstream `.dist-info` (not shipped at runtime) |
| `pytest` | `9.2.0` | Dev / Test (`requirements-dev.txt`) | `https://pytest.org` | `MIT` | Upstream `.dist-info` (not shipped at runtime) |

> **Transitive Dependencies:** `chess==1.11.2`, `Pillow==13.0.0`, and `numpy==2.4.4` have **0** transitive dependencies. `pytest==9.2.0` pulls 5 permissive dev-only transitive packages (`iniconfig`, `pluggy`, `packaging`, `Pygments`, `colorama` — MIT / BSD / Apache-2.0 OR BSD-2-Clause). For strict reproducible CI/dev installs of transitive dev packages, a lockfile (`pip freeze` or `pip-compile`) can optionally be used alongside `requirements-dev.txt`.

---

## Panel SVG Icons (`assets/panel/`)

- **Asset Set:** 4 original geometric panel icons (`assets/panel/*.svg`)
- **Origin:** Original first-party SVG artwork created for `chess-mvp` (replacing earlier PNG icons).
- **License:** Offered under the **MIT License** (`LICENSES/MIT.txt`, `Copyright (c) 2026 Ahmet Çolak`) to the extent licensable.

| Local Path | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `assets/panel/board-rotate.svg` | 445 | `3b79933cd3f19e766e4b004d28750efc2c25fe82da771abfb1ed62ed31ad6bce` |
| `assets/panel/nav-skip.svg` | 242 | `487a8ab3cfc23522089545837e2b962a1c4950c060cb9dff7096dc9d5c69b32d` |
| `assets/panel/nav-step.svg` | 201 | `6294a9edcbde47e1b17f018e2a487b9c83d62b7243bfd95a3bcc18541e807f24` |
| `assets/panel/tools.svg` | 802 | `5ca08d3249a8e9ddb18b572d42ea7e4feef2c8ec6da21cf9b59d4f0fc1e14b50` |

---

## JavaScript Architecture & External JS Tooling

- **Frontend Application Code:** `index.html` (inline `<script>`) and `board-interactions.js` (`19,437 B`) are **100% original vanilla JavaScript** licensed under **`GPL-3.0-or-later`** (`Copyright (c) 2026 Ahmet Çolak`).
- **External CDN / npm Runtime Libraries:** **None (`0`)**. There is no `package.json`, no `package-lock.json`, no `node_modules/`, and no external `<script src="https://...">` or third-party JS library (chess move validation and analysis run server-side in Python via `app.py` + `python-chess`).
- **Browser Regression Tests (`tests/playwright/*.js`):** 5 original Playwright CLI test scripts (`GPL-3.0-or-later`).
- **External System / Dev Tools (not bundled in the repository):**
  - **Node.js `v22.22.1`** (`https://nodejs.org`, SPDX `MIT`) — optional runtime for `stockfish-19-lite` and Playwright CLI.
  - **Playwright `1.63.0`** / `@playwright/cli` (`https://github.com/microsoft/playwright`, SPDX `Apache-2.0`, 0 known OSV vulnerabilities) — external browser test runner.
  - **Stockfish.js `v19.0.0`** (`engines/stockfish-19-lite/*`, SPDX `GPL-3.0`) — see the Chess Engines section above.
## Panel Control Icons (`assets/panel/`)

The four original SVGs were authored directly in coordinate space for this project. The files below are the editable source code. They use SVG primitives with explicit geometry, without external icon libraries, fonts, pre-made paths, embedded rasters, or generative image models.

| SVG source | Construction | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| [board-rotate.svg](assets/panel/board-rotate.svg) | Circular arc of radius 43.2 and a three-point arrowhead on a 100-unit canvas. A second arrow is rotated 180° around (50, 50). | 445 | `3b79933cd3f19e766e4b004d28750efc2c25fe82da771abfb1ed62ed31ad6bce` |
| [nav-skip.svg](assets/panel/nav-skip.svg) | A vertical end marker and a three-point chevron on a 24-unit canvas. | 242 | `487a8ab3cfc23522089545837e2b962a1c4950c060cb9dff7096dc9d5c69b32d` |
| [nav-step.svg](assets/panel/nav-step.svg) | Two equal diagonal segments form a chevron on a 24-unit canvas. | 201 | `6294a9edcbde47e1b17f018e2a487b9c83d62b7243bfd95a3bcc18541e807f24` |
| [tools.svg](assets/panel/tools.svg) | Concentric ring and eight identical trapezoids rotated in 45° steps from 22.5° around (49, 49). | 802 | `5ca08d3249a8e9ddb18b572d42ea7e4feef2c8ec6da21cf9b59d4f0fc1e14b50` |

The navigation controls already displayed inline chevrons before this replacement. Their 27 CSS-pixel image boxes, 4.5-unit round strokes and `#dce5de` color were carried into the SVGs. The first and previous controls reflect the same files horizontally. The board flip remains white at 28 CSS pixels. The tools glyph uses `#e9e9e9` in the 20 CSS-pixel header image and the existing white filter in the 43.2 CSS-pixel board settings image.

The pre-change backup in `output/panel-icons-backup/` contains the four PNGs, the application HTML, and the two asset license records. The backup is local and ignored by Git. These are the SHA-256 values of the retired PNGs.

| File | SHA-256 |
| --- | --- |
| `board-rotate.png` | `9120dad0bc2863c969516ff9286cf7f5f237e9206ba0a32f0d663d9bde85667e` |
| `nav-skip.png` | `e1f2ee7a85c5389e3bcd9dd6e17e7708e35784476d83220ff996945d64937436` |
| `nav-step.png` | `10d68a59af71cd724275d64553c6192f600193c461d712f7cc42ec913f62a791` |
| `tools.png` | `99e02ec85f7c6f2343d7e527a50f229807c262c764688d3e65f7527fefc20a17` |

Run `Get-FileHash -Algorithm SHA256 assets/panel/*.svg` in PowerShell to verify the active source files. These original SVGs are planned for MIT licensing as recorded in [Third-Party Notices](THIRD_PARTY_NOTICES.md).

### Browser Verification

- Compared the saved application HTML and the updated application in Chromium at 1280 × 720, 1600 × 900, and 1280 × 480. All seven button rectangles and image box sizes matched. Explicit grid tracks centered the 43.2-pixel board settings icon within its 42-pixel button, correcting a 0.6-pixel offset on each axis.
- With glyph alpha sampled at 256 × 256, the visible bounds centers were within 0.59 CSS pixels of each button center on both axes. The alpha-weighted centers were within 1.01 pixels, including the mirrored end markers. The alpha-weighted area changed by −4.54% for board rotation, +3.34% for tools, and at most +0.01% for navigation in the 1280 × 720 comparison.
- Verified all four navigation actions against a four-ply PGN, flipping the board in both directions, opening and closing settings from the two shortcuts, and closing with Escape and restoring focus.
- All 214 Python tests and the Playwright engine scheduling suite passed. The board interactions, click selection, drag subsystem, and right panel Playwright suites reproduced the same failures with the saved application HTML and the updated application.

[Before and after comparison](output/playwright/panel-icons-comparison.png) · [Full before screenshot](output/playwright/panel-icons-before.png) · [Full after screenshot](output/playwright/panel-icons-after.png)
