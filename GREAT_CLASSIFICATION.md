# Great classification

This is the user's custom rule derived from their examples. It is not a
claim about Chess.com's algorithm.

Great has two independent paths, sharing the same candidate searches:

| Path | Required evidence |
| --- | --- |
| Opportunity | Opponent-move gain >= `0.10 EP`, group gap >= `0.05 EP` at both budgets |
| Critical move | Group gap >= `0.10 EP` at both budgets; no opponent-move gain required |

The opportunity path recovers and validates the position before the opponent's
last move from the board's move stack. Both evaluations use the replying
player's perspective:

```text
opportunity_ep_gain = EP(current pre-reply position)
                    - EP(position before opponent's last move)
opportunity_ep_gain >= 0.10
```

The signed difference is used; a decrease never qualifies, regardless of
its absolute size. Missing or invalid history, or either unavailable
evaluation, closes only the opportunity gate. A valid position without history
can still qualify through the critical-move path; a recapture cannot be inferred
from its FEN alone. The prior-position evaluation is shared with
the Miss check when both need it. In full-game analysis it reuses the
already-analyzed position before the opponent's move.

The pre-move position is searched with true MultiPV for its best three
legal moves (two if only two are legal). Scores use the existing
`expected_points()` function from the moving player's perspective. Mate
scores retain their mate/winner meaning; they are never replaced by
artificial centipawn values.

Candidates are sorted by descending EP. The group contains candidates
within `GREAT_GROUP_TOLERANCE_EP = 0.05` of the highest EP. Great requires:

- More than one legal move.
- One or two group members (`GREAT_GROUP_MAX_SIZE = 2`).
- The played move belongs to the group.
- An alternative outside the group exists.
- The lowest group EP exceeds the highest outside EP by at least
  `GREAT_GROUP_MIN_GAP_EP = 0.05`.
- The same group and the gap requirement survive the verification search.

The critical-move path additionally requires the group gap to meet
`GREAT_CRITICAL_MIN_GAP_EP = 0.10` in **both** searches. It can recognize defense,
maintaining equality, or preserving an advantage, even with zero or negative
opportunity gain. It does not require check or a losing position. Merely delaying
a forced mate does not qualify when the existing EP conversion gives all moves
the same EP.

The first completed MultiPV search has a 50,000-node limit. Only moves
passing the first group check trigger a 100,000-node verification search.
The verification runs only if the first group passes and either the opportunity
gate or the critical gap passes. Each path must qualify across both budgets:
a critical gap dropping below `0.10` closes that path, but a passing opportunity
path can still award Great with gaps >= `0.05`. Both searches must supply a complete set of exact candidate scores from
one common depth. Incomplete newer depth updates are not mixed with older
lines. Group members may change order, and the outside alternative may
change, provided group membership and the required gap survive. Missing,
failed, cancelled, or incomplete verification cannot award Great.

Results are cached separately by position and exact node budget; legacy
PV1/PV2 results assembled from separate searches cannot substitute for a
complete MultiPV result. These bounded searches run in both individual-move
and full-game classification. In full-game profiles they appear as
`great-group` and `great-verify` calls, with node totals in `greatSearchNodes`
and `greatVerificationNodes`. These are separate from the existing optional
reliability review budget. Both paths share at most one 50,000-node and one
100,000-node search per decision. More positions now reach the first search,
so full-game analysis can take longer. Cached raw search evidence is reused;
history-dependent decisions and recapture vetoes are recalculated.

Neither path has an additional gate based on before/after `epLoss`, minimum
`afterEp`, maximum `secondEp`, or the normal badge. A second-ranked group member or a move in a losing
position can receive Great. Priority remains Book, Miss, Brilliant, Great,
then the normal badge; higher priority badges skip Great analysis. Existing
EP conversion and other badge rules remain.

Every non-Book classification includes `greatDecision`. It records the
custom rule identifier, award status, reason, sorted candidates with UCI
moves and EPs, group members, outside move, group gap, and stability result.
The rule identifier is `custom-ep-dual-gate-group-v3`. It also records
`opportunityEpGain`, `opportunityGatePassed`, and
`opportunityGateReason` for the signed opponent-move gain and its `0.10 EP`
gate result. When a higher-priority badge or a forced move skips the Great
check before that evidence is available, the gate fields remain unevaluated.
`analyses` retains each budget's candidate/group details, allowing membership
and score changes to be inspected. New fields are:

- `criticalMoveGatePassed`: verified critical path result; null if skipped.
- `criticalMoveGateReason`: confirmation, failure, or skip reason.
- `qualifiedPaths`: `opportunity`, `criticalMove`, both, or an empty list. These
  are the verified paths **before** the recapture veto; `awarded` is final.
- `analyses[].criticalMoveGapPassed`: whether that search's group gap meets
  `0.10`; null if a valid group gap could not be formed. This alone does not
  confirm membership, stability, or an award.

`stability.confirmed` retains its shared `0.05` group-gap meaning; a stable group
can still fail both paths. The overall reason is then `noQualifiedPath`.
Threshold comparisons use unrounded EP with a `1e-12` arithmetic tolerance.
The existing optional reliability JSONL
log includes this field as part of the classification. No log is enabled
automatically.

## Ordinary recapture filter

A stable Great group is vetoed when the opponent's immediately preceding
move captured a piece, the played move captures that same opponent piece
at its landing square, exactly one legal move can make that recapture,
the played move has SEE >= 0, and it is not a promotion. The count examines
all legal moves, including promotion choices; pinned illegal captures do
not count. Multiple recaptures, a negative SEE, or a promotion merely remove
this veto; they do not themselves qualify a move for Great.

Detection reconstructs the previous board from the move stack and verifies
the previous legal capture. Identical FENs without history do not imply a
recapture. For en passant, the removed pawn's square is distinct from the
capturing pawn's landing square. A later recapture must take the pawn at
its landing square. En passant following a double pawn push is not a
recapture, because the preceding move did not capture anything.

SEE starts on the board before the played move. It evaluates legal capture
continuations on the destination square by material minimax with existing
`PIECE_VALUE` values (in centipawns). Each capture updates the board, so
x-rays, pinned defenders, king safety, and promotion material gains are
included. A side can stop the exchange when a legal move elsewhere exists.
This is a static exchange calculation, not a search of unrelated tactics.
The search is capped at `SEE_MAX_NODES = 10000`. Invalid inputs or an
unfinished search produce no SEE score and cannot activate the veto.

`greatDecision` also records:

- `directRecapture`: true/false, or null when history cannot establish it.
- `legalRecaptureCount`: all legal moves taking the just-moved capturer.
- `seeCp`: the completed SEE value, or null if unavailable/not needed.
- `seeReason`: completion or unavailability reason.
- `recaptureFilterBlocked`: whether this filter vetoes Great eligibility.
- `recaptureFilterReason`: ordinary recapture, exemption, or missing evidence.

The existing candidate and stability evidence is retained even when the
filter vetoes Great. The final badge falls back to the existing normal
classification; it is never automatically changed to Good or Excellent.
Book, Miss, and Brilliant retain their priority over Great.

## Local validation (2026-09-27)

The 109 Python tests pass, including both colors, threshold boundaries, shared
searches, failed verification, recapture vetoes, and identical single/full-game
decisions. A cold-cache baseline-mode run of `tests/fixtures/benchmark-73-ply.pgn`
used Stockfish 19, one worker, one thread, and 64 MB hash. The comparison emulated
the previous opportunity-only early return in the same runtime code:

| Metric | Previous gate | Dual gate |
| --- | ---: | ---: |
| Total analysis seconds | 15.065 | 18.839 |
| Great search/verification calls | 20 | 43 |
| Initial Great search nodes reported | 800,628 | 1,901,191 |
| Great verification nodes reported | 400,286 | 500,401 |
| Great badges | 3 | 4 |

These are single-run local measurements, not timing guarantees. The node totals
are engine-reported and can slightly exceed requested budgets.
