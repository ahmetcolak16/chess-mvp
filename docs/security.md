# Security Model & Hardening

## Threat Model
`chess-mvp` is a **local-only** single-user desktop web server. Its primary security threats are:
1. Cross-site requests or DNS rebinding from untrusted browser tabs targeting `127.0.0.1:8765`.
2. Malformed, oversized, or hostile PGN/JSON payloads causing memory exhaustion or XSS.
3. Supply-chain tampering when downloading Stockfish engine binaries.
4. Untrusted external URLs embedded in PGN avatar headers.

## Implemented Protections
- **Loopback Binding:** `SingleInstanceHTTPServer` binds strictly to `127.0.0.1:8765` with `SO_EXCLUSIVEADDRUSE` on Windows.
- **Host / Origin / Fetch Metadata Validation (`Handler._validate_local_request`):**
  - `GET` and `POST` enforce `Host` in `{127.0.0.1:<port>, localhost:<port>, [::1]:<port>}` (`403` otherwise; `400` on missing/duplicate HTTP/1.1 `Host`).
  - `POST` enforces `Origin` allowlist and rejects `Sec-Fetch-Site: cross-site` (`403`). No wildcard CORS headers are emitted.
- **Strict HTTP Body Parsing (`Handler._read_json_body`):**
  - Rejects `Transfer-Encoding` (`400`), duplicate/conflicting `Content-Length` (`400`), missing `Content-Length` (`411`), negative/non-numeric/zero `Content-Length` (`400`), bodies `> 2 MB` (`413`), invalid UTF-8/JSON (`400`), and non-object JSON (`400`).
- **Path Traversal Prevention:** Static `/pieces/` and `/assets/` paths and `engines/catalog.json` paths are `.resolve()`-checked against their allowed root directories.
- **XSS-Free Frontend:** Zero `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, or `new Function` in `index.html` and `board-interactions.js`.
- **Avatar URL Allowlist (`chesscom_avatar_url` + frontend guard):** Accepts only `https://images.chesscomfiles.com` (port 443/default, no credentials, no `..` or `\`, `/uploads/v1/{user,master_player}/`, image extensions only).
- **SHA-256 Engine Downloads:** `install-engines.ps1` verifies exact byte length and SHA-256 for every downloaded archive, binary, script, WASM, and license file before installation.
- **Dependency Hygiene:** `0` known CVEs/GHSAs across `requirements.txt` and `requirements-dev.txt` (verified via OSV.dev).

## Explicit Network Connections
1. `install-engines.ps1` → `github.com` / `raw.githubusercontent.com` (one-time engine setup).
2. `/api/chesscom-avatars` → `api.chess.com` / `www.chess.com` (optional, only when loading Chess.com PGNs).
3. Browser `<img>` → `images.chesscomfiles.com` (only verified Chess.com CDN avatars).

For vulnerability reporting, see [../SECURITY.md](../SECURITY.md).
