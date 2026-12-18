# Chess Engines

Run `./install-engines.ps1` from PowerShell to download and install the pinned official engine builds into this folder. Every downloaded archive, binary, and license file is **SHA-256 verified** before extraction or installation; already-installed verified files are reused without re-downloading.

| Name | Build | Official Release | License |
| --- | --- | --- | --- |
| Stockfish 19 | Official Windows x86-64 universal UCI build (`x86-64-avxvnni`, embedded `nn-1a298aa575a0.nnue`), release `sf_19` | [Official Stockfish `sf_19`](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19) | GPL-3.0 |
| Stockfish 19 Lite | Stockfish.js `v19.0.0` lite single-threaded WASM build | [Stockfish.js `v19.0.0`](https://github.com/nmrugg/stockfish.js/releases/tag/v19.0.0) | GPL-3.0 |

## Distribution & Integrity

- Engine binaries (`stockfish.exe`, `stockfish-19-lite-single.js`, `stockfish-19-lite-single.wasm`) are **excluded from Git** (`.gitignore`) and downloaded directly from official upstream GitHub Releases at install time (Option C).
- `catalog.json` records their fixed project-relative paths. Stockfish 19 Lite runs through Node.js and does not expose a `Threads` option.
- `app.py` communicates with both engines exclusively as separate OS subprocesses over the standard UCI text protocol (`stdin`/`stdout`).
- Official SHA-256 checksums and full provenance records are documented in [`../ASSET_PROVENANCE.md`](../ASSET_PROVENANCE.md); the full GPLv3 license text is stored in [`../LICENSES/GPL-3.0.txt`](../LICENSES/GPL-3.0.txt) as well as alongside the engines (`LICENSE-Stockfish.txt`, `LICENSE-Stockfish-js.txt`).
