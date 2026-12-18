# Browser interaction regressions

These files are Playwright CLI `run-code` suites. Start the local app, open it in a named browser session, then run both suites from the repository root:

```powershell
npx --yes --package @playwright/cli playwright-cli -s=chess-regression open http://127.0.0.1:8765
npx --yes --package @playwright/cli playwright-cli -s=chess-regression run-code --filename tests/playwright/drag-subsystem-regression.js
npx --yes --package @playwright/cli playwright-cli -s=chess-regression reload
npx --yes --package @playwright/cli playwright-cli -s=chess-regression run-code --filename tests/playwright/click-selection-regression.js
npx --yes --package @playwright/cli playwright-cli -s=chess-regression reload
npx --yes --package @playwright/cli playwright-cli -s=chess-regression run-code --filename tests/playwright/board-interactions-regression.js
npx --yes --package @playwright/cli playwright-cli -s=chess-regression reload
npx --yes --package @playwright/cli playwright-cli -s=chess-regression run-code --filename tests/playwright/engine-scheduling-regression.js
npx --yes --package @playwright/cli playwright-cli -s=chess-regression close
```

The drag suite asserts pointer-to-piece geometry, immediate legal-drop DOM handoff, the complete absence of drag-triggered move animation, cleanup after legal and illegal drops, repeated moves, post-drag navigation animation, and post-drag annotations. The click-selection suite asserts deterministic small-movement clicks, selection and legal-highlight state, click-to-move animation and board state, click/drag isolation, rerender stability, and post-click annotations.

The engine scheduling suite asserts latest-request-wins behavior during ten rapid navigation steps, guards against late stale UI writes, verifies that live analysis completes while full-game analysis is still running, and confirms both engines remain usable afterward.
