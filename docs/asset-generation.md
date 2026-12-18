# Asset Generation & Reproducibility

All first-party assets in `chess-mvp` are deterministically reproducible from source scripts included in this repository (licensed under **MIT**; see [../LICENSE_SCOPE.md](../LICENSE_SCOPE.md) and [../ASSET_PROVENANCE.md](../ASSET_PROVENANCE.md)).

## 1. Precompiled ECO Opening Index (`data/eco/book_index.json`)
Generates a SHA-256-verified JSON index from the 5 CC0 Lichess ECO TSV files (`data/eco/{a..e}.tsv`):

```powershell
python scripts/build_eco_index.py
```

If `book_index.json` is missing, corrupt, or out of sync with the TSV SHA-256 hashes, `app.py` automatically falls back to parsing the TSV files safely.

## 2. Background Grain Texture (`assets/grain.png`)
Deterministically generates the 256×256 RGBA pure-white subtle grain overlay (`alpha ∈ [0, 24]`, fixed seed):

```powershell
# Requires Pillow (included in requirements-dev.txt)
python scripts/generate_grain.py
```

## 3. Synthesized Chess Sound Effects (`assets/sounds/chess/*.mp3`)
Mathematically synthesizes 4 natural wood sound effects (`move-self.mp3`, `capture.mp3`, `castle.mp3`, `move-check.mp3`) using damped resonators, filtered noise, and a fixed seed — no external audio samples:

```powershell
# Requires numpy (requirements-dev.txt) and FFmpeg on PATH
python scripts/generate_sounds.py
```

## 4. Premium Move Classification Badges (`assets/move-icons/*.svg`)
Generates the 10 mathematically centered (`viewBox="0 0 64 64"`) Premium SVG move badges:

```powershell
python badge-designs/generate_badges.py
```

Design geometry, centering tolerances, and provenance details are documented in [../badge-designs/DESIGN_SYSTEM.md](../badge-designs/DESIGN_SYSTEM.md) and [../badge-designs/VALIDATION_REPORT.md](../badge-designs/VALIDATION_REPORT.md).
