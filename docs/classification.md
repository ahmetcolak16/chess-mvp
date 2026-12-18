# Move Classification Methodology

> **Important:** All classification rules in `chess-mvp` are original project-specific heuristics designed for transparent local analysis. They do not replicate Chess.com's proprietary algorithms.

## Categories (10 Badges)
Precedence order (`select_classification_label` in `app.py`):
1. **`Book`** — Matched against the 3,810 Lichess ECO opening database (`opening_for_move`).
2. **`Miss`** — Missed winning opportunity (`miss_opportunity`) or missed forced mate (`missed_mate_opportunity`).
3. **`Brilliant`** — Verified tactical sacrifice (`brilliant_decision`).
4. **`Great`** — Verified critical/only-good-move group (`great_decision`).
5. **Standard Expected-Points Labels (`ep-logistic-160-v1`):** `Best`, `Excellent`, `Good`, `Inaccuracy`, `Mistake`, `Blunder` (plus `mate_loss_decision` when a move allows a new forced mate).

## Expected-Points Model
Centipawn scores are mapped to continuous expected points in `[0, 1]` using a logistic curve (`ep_k = 160.0`), combined with Stockfish `UCI_ShowWDL` data when available (`combined_normal_label`).

## Multi-Stage Brilliant Verification
1. **Static Exchange Evaluation (`sacrifice_evidence`):** Identifies non-pawn material offers where opponent captures appear statically profitable.
2. **Common-Root Quality Check (`brilliant_quality_decision`):** Runs a `500,000`-node MultiPV search on the pre-move board to confirm `qualityLossEp <= 0.01`, no lost mate, and `playedEp >= 0.42`.
3. **Tactical Recovery Refinement (`RecoveryAnalysis`):** When sacrifice status depends on whether a recapture is tactically bad, evaluates unrestricted and restricted-root `500,000`-node MultiPV pairs (reusing `free` on degenerate root sets).

## Dual-Gate Great Verification
- Evaluates `great_group` across `50,000` and `100,000`-node MultiPV=3 searches (reusing an already-completed `500,000`-node MultiPV=3 snapshot when present).
- Requires stability across both budgets, a small top-move group (`<= 2` moves within `0.05` EP), an outside alternative with sufficient gap, passing either the **opportunity gain gate** (`>= 0.10` EP) or **critical move gap gate** (`>= 0.10` EP), and passing `ordinary_recapture_filter`.

## Budget & Selective Verification
Full-game analysis uses `FULL_GAME_ANALYSIS_NODES = 50,000` for baseline PV1 scoring and `GameExtraBudget` (`RELIABILITY_EXTRA_NODES = 2,000,000`) to selectively verify `MEDIUM`/`HIGH`-risk plies at `100,000`/`250,000` nodes without unbounded compute time. For deeper rule details, see [../GREAT_CLASSIFICATION.md](../GREAT_CLASSIFICATION.md) and [../ROZET_SINIFLANDIRMA.md](../ROZET_SINIFLANDIRMA.md).
