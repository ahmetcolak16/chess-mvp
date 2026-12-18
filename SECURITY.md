# Security Policy

## Scope
`chess-mvp` is designed as a **local-only** analysis application binding to `127.0.0.1:8765`. It is not intended to be exposed directly to the public internet or untrusted multi-user networks.

## Reporting a Vulnerability
If you discover a security vulnerability (such as DNS rebinding bypass, path traversal, XSS, command injection, or supply-chain integrity issues in `install-engines.ps1`), please **do not** open a public issue with exploit details before coordination.

Instead, report it responsibly via GitHub Security Advisories (once the repository is published) or by contacting the maintainer (**Ahmet Çolak**) privately with:
- A clear description of the vulnerability and affected file/line numbers.
- Minimal reproduction steps or proof of concept.
- Potential impact and any suggested remediation.

## Security Guarantees Maintained
- Loopback-only HTTP server binding (`127.0.0.1`).
- Strict `Host`, `Origin`, and `Sec-Fetch-Site` validation on local HTTP endpoints.
- Strict `Content-Length`, `Transfer-Encoding`, `2 MB` size limit, and JSON object validation.
- Path containment checks on all static asset and engine catalog paths.
- Strict `https://images.chesscomfiles.com` allowlist for PGN and API player avatars.
- Exact byte-size and SHA-256 verification for all downloaded Stockfish binaries.

For full architectural security details, see [docs/security.md](docs/security.md).
