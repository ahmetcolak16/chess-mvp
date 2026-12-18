# ECO Opening Data

- **Source Repository:** [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (Lichess opening-name dataset)
- **Verified Commit:** `4b8622759e7ae6f93f011cc6c83a3823401ab45e` (`2026-08-04T02:17:01Z`)
- **License:** Creative Commons Zero v1.0 Universal (`CC0-1.0`) — see [`../../LICENSES/CC0-1.0.txt`](../../LICENSES/CC0-1.0.txt)
- **Records:** 3,810 total opening lines (`a.tsv`: 817, `b.tsv`: 772, `c.tsv`: 1,250, `d.tsv`: 614, `e.tsv`: 357)
- **Integrity:** All five TSV files (`a.tsv` – `e.tsv`) are unmodified byte-for-byte copies from the pinned commit above. SHA-256 checksums are recorded in [`../../ASSET_PROVENANCE.md`](../../ASSET_PROVENANCE.md).
- **Precompiled Index (`book_index.json`):** Deterministically derived from `a.tsv`–`e.tsv` via `python scripts/build_eco_index.py` (retaining `CC0-1.0`). `app.py` verifies `schema_version` and all five source TSV SHA-256 hashes before loading the index and safely falls back to raw TSV parsing if the index is missing, corrupted, or outdated.

These files are indexed locally by `app.py` (`load_book_moves()`) to identify opening names and classify matching opening-line moves as `Book`.
