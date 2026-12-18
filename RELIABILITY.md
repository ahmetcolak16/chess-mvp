# Full-game reliability policy

The normal full-game request starts at 50,000 nodes per search. This is an
uncalibrated review policy, not a probability model. It leaves the expected
points formula and every move-quality threshold in `CLASSIFICATION` unchanged.

## Decision and budget

- `LOW`: accept 50k. Book moves and forced moves are excluded from verification.
- `MEDIUM`: search the position before and after the move at 100k.
- `HIGH`: search those two positions directly at 250k.
- After 100k, consider 250k only if the label changed or the new observations
  still produce a `MEDIUM` or `HIGH` decision.

The reasons recorded for each ply are: `consistencyWarning`, a negative signed
expected-points loss, a mate or bound transition in the last completed UCI
iterations, a late best-move change, limited iteration history, or a class
threshold within observed evaluation drift. The policy prioritizes HIGH
before MEDIUM, then uses evidence strength divided by estimated node cost.

`CHESS_RELIABILITY_EXTRA_NODES` defaults to 2,000,000 per game. A candidate
reserves the full limit for each missing PV1 at both positions; a possible
missing prior position also reserves 50k. Unused reservations are released
after each verification wave. Positions are deduplicated
by FEN, so adjacent moves can share the same search. The response profile
reports actual additional nodes, peak reserved nodes, selected plies, class
changes, and budget-skipped plies. A skipped ply receives no new search of
its own; it can still benefit from a neighbor's shared position.

Deep PV1 results satisfy shallow requests. A shallow cache result cannot
satisfy a deeper request. PV2 entries include the excluded current best move
and the search node budget in their cache key, so a new best move invalidates
the old PV2 relationship.

Brilliant no longer requests the excluded-root PV2 search. Its separate
500k common-root MultiPV verification runs only for proven net sacrifices;
expanded candidate searches each receive 500k. This cost is outside the
selective 2M budget and is reported as `brilliantVerificationNodes` and
`brilliant-verify` calls. Reliability threshold distances now use the
Brilliant decision's root quality loss and played EP, not the removed
0.08 second-candidate gap or 0.90 starting-EP cap. Candidate caches include
game history, engine, node budget, and candidate count.

Quality-aware sacrifice recovery adds at most 2M requested nodes per move,
outside both the root Brilliant search and the selective game budget. Only
potential sacrifices that pass root quality and fail raw SEE need this work.
Two 500k searches must agree before a recapture is excluded; uncertain
recaptures remain in the material tree. `brilliantRecoveryCalls`,
`brilliantRecoveryRequestedNodes`, `brilliantRecoveryNodes`, and
`brilliant-recovery` profile calls expose this cost. Restricted-root cache
keys also include the sorted root move set. Rule version:
`custom-quality-aware-sacrifice-v3`.

When supported by the installed Stockfish, `UCI_ShowWDL` is enabled for
recording. WDL is observational data only; classification still uses the
existing expected-points formula.

## Calibration data

Use one game per `.pgn` file. `collect` runs a cold 50k baseline, the selective
policy on the same 50k cache, then complete 100k and 250k reference analyses.
The JSONL schema is version 2. Each non-Book row has `gameId`, `ply`, `stage`
(`50k`, `100k`, `250k`, or `selective`), `playedMove`, `fenHash`, before/after
PV1 and PV2 snapshots, final iterations, WDL when available, threshold
distances, risk reasons, budget, and class. `gameId` is a hash of the PGN;
`gameId` plus `ply` pairs the three reference budgets. The profiles JSONL
contains wall time, engine calls, actual additional nodes, selected plies,
and final labels.

```powershell
python reliability_eval.py collect --pgn-dir tests/fixtures --engine "$HOME\Desktop\stockfish\stockfish-windows-x86-64-universal.exe" --records output/reliability/calibration.jsonl --profiles output/reliability/calibration-profiles.jsonl
python reliability_eval.py evaluate --records output/reliability/calibration.jsonl --profiles output/reliability/calibration-profiles.jsonl
python reliability_eval.py train --records output/reliability/calibration.jsonl --model output/reliability/model.json
```

`evaluate` uses complete 250k labels as a reference. `flip_recall` counts
50k-to-250k label changes whose plies were selected for reanalysis;
`severe_flip_recall` does the same for changes involving Mistake, Blunder, or
Miss. `accepted_error_rate` is the fraction of unselected plies whose 50k
label differs from the 250k label. The report also includes reanalysis rate,
actual additional nodes, and p50/p95 total game time. With one game, p50 and
p95 are the same observation and do not estimate a distribution.

`train` separates whole games into train, validation, and test groups by a
stable game hash, fits a logistic model for label-flip probability, and uses
validation games for Platt calibration. It refuses to write a model until
there are at least 30 paired games and at least five flips in each split.
The model remains diagnostic; production continues to use the heuristic.

## Position-dependent new mate loss

`mateLossDecision` records the independent `custom-position-mate-loss-v1`
classification rule. Only new opponent mates trigger discovery (500k nodes)
and two fixed-alternative root comparisons (500k and 1m). Uncertain evidence
preserves the existing classification; cancellation stops the request.
This custom severity is not a winning-probability estimate and does not
replace the existing `epLoss` field or feed the WDL average.

`thresholdDistances.mateLoss` records distances of the confirmed penalty
from 0.10 and 0.20 and participates in the nearest-threshold diagnostic.
Actual calls, requested nodes, reported nodes and compute time are tracked
as `mateLossCalls`, `mateLossRequestedNodes`, `mateLossReportedNodes` and
`mateLossMs`, including failed/cancelled calls. Cache hits incur no cost.
These searches have their own per-move 2m requested-node limit; they do not
consume the selective reliability or Brilliant recovery budgets.
The historical timing figures below predate this rule.

See [the rule](ROZET_SINIFLANDIRMA.md) and
[the two-engine verification report](output/MAT_KAYBI_DOGRULAMA.md), including
the Nd5 alternative-selection discrepancy.

## Current 73-ply fixture result

One measured run with the local Stockfish 19 universal build and 3 workers ×
2 threads produced 68 calls and 13.96 seconds for cold 50k. Selective review
added 12 calls, 1,652,370 reported nodes, and 9.70 seconds, for 23.66 seconds
total. It selected six plies at 100k and two at 250k, changing three labels.
Against a separate complete 250k pass, 11 of 50 non-Book plies flipped;
selective review selected 3 of those 11. Severe-flip recall was 2/5 and the
accepted-error rate was 8/42. The sample is one game; Stockfish's parallel
search also makes exact labels and timings vary across runs. The remaining
budget-skipped and LOW decisions therefore retain measurable classification
risk. At least 29 more independent labeled games, with enough flips in each
game-level split, are needed before the training command will produce a model.
