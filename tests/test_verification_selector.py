import copy
import threading
import unittest
from unittest.mock import patch

import chess

import app


def _legacy_select_verifications(records, candidates, profile, position_targets,
                                 budget_limit=None, req_id=None):
    """Exact pre-optimization reference implementation of _select_verifications."""
    remaining = list(candidates)
    selected = []
    skipped = []
    selective_cap = app.RELIABILITY_EXTRA_NODES if budget_limit is None else budget_limit
    while remaining:
        ranked = []
        for ply, target, risk in remaining:
            boards = {board.fen(): board for board in
                      (records[ply]['before'], records[ply]['after'])}
            cost = sum(app._verification_cost(board, target) for fen, board in
                       boards.items() if position_targets.get(fen, 0) < target)
            prior = records[ply]['before'].copy()
            if prior.move_stack:
                prior.pop()
                if (app._cache_get(prior.fen(), 1) is None and
                        position_targets.get(prior.fen(), 0) == 0):
                    cost += app.FULL_GAME_ANALYSIS_NODES
            reasons = risk.get('reasons', [])
            weight = 4 if risk['level'] == 'HIGH' else 1
            weight += 3 * ('largeDriftNearThreshold' in reasons)
            weight += 2 * ('thresholdWithinObservedDrift' in reasons)
            weight += 2 * ('consistencyWarning' in reasons)
            weight += 2 * any('lateBestMoveChange' in reason or
                              'mateTransition' in reason for reason in reasons)
            distance = max(0.005, risk.get('nearestThresholdDistance', 1.0))
            weight += min(4, risk.get('observedEpDrift', 0.0) / distance)
            ranked.append((2 if risk['level'] == 'HIGH' else 1,
                           weight / max(1, cost), weight, -cost,
                           -ply, ply, target, cost, boards))
        *_, ply, target, cost, boards = max(ranked)
        item = next(item for item in remaining if item[0] == ply)
        remaining.remove(item)
        if profile['additionalNodesReserved'] + cost > selective_cap:
            skipped.append(ply + 1)
            continue
        profile['additionalNodesReserved'] += cost
        profile['additionalNodesPeakReserved'] = max(
            profile['additionalNodesPeakReserved'],
            profile['additionalNodesReserved'])
        selected.append(ply + 1)
        for fen in boards:
            position_targets[fen] = max(target, position_targets.get(fen, 0))
    return selected, skipped


def _build_records(moves_uci):
    board = chess.Board()
    records = []
    for uci in moves_uci:
        before = board.copy()
        move = chess.Move.from_uci(uci)
        san = board.san(move)
        board.push(move)
        after = board.copy()
        records.append({
            'move': {
                'uci': uci,
                'san': san,
                'color': 'w' if before.turn == chess.WHITE else 'b',
            },
            'opening': None,
            'before': before,
            'after': after,
        })
    return records


def _fresh_profile(reserved=0):
    profile = app._new_game_profile()
    profile['additionalNodesReserved'] = reserved
    profile['additionalNodesPeakReserved'] = reserved
    return profile


def _run_both_selectors(records, candidates, *, initial_targets=None,
                        initial_reserved=0, budget_limit=None):
    records_legacy = copy.deepcopy(records)
    records_opt = copy.deepcopy(records)
    prof_legacy = _fresh_profile(initial_reserved)
    prof_opt = _fresh_profile(initial_reserved)
    pt_legacy = dict(initial_targets or {})
    pt_opt = dict(initial_targets or {})

    sel_leg, skip_leg = _legacy_select_verifications(
        records_legacy, list(candidates), prof_legacy, pt_legacy,
        budget_limit=budget_limit)
    sel_opt, skip_opt = app._select_verifications(
        records_opt, list(candidates), prof_opt, pt_opt,
        budget_limit=budget_limit)
    return (
        (sel_leg, skip_leg, prof_legacy['additionalNodesReserved'],
         prof_legacy['additionalNodesPeakReserved'], pt_legacy),
        (sel_opt, skip_opt, prof_opt['additionalNodesReserved'],
         prof_opt['additionalNodesPeakReserved'], pt_opt),
    )


class VerificationSelectorTests(unittest.TestCase):
    def setUp(self):
        self.saved = {
            'CACHE': app.CACHE,
            'ANALYSIS_ENGINES': list(app.ANALYSIS_ENGINES),
            'ANALYSIS_ENGINE': app.ANALYSIS_ENGINE,
            'ANALYSIS_ENGINE_LOCKS': list(app.ANALYSIS_ENGINE_LOCKS),
            'ACTIVE_GAME_ANALYSES': dict(app.ACTIVE_GAME_ANALYSES),
            'CANCELLED_GAME_IDS': set(app.CANCELLED_GAME_IDS),
            'LATEST_GAME_ID': app.LATEST_GAME_ID,
        }
        app.CACHE = {}
        app.ACTIVE_GAME_ANALYSES.clear()
        app.CANCELLED_GAME_IDS.clear()

    def tearDown(self):
        app.CACHE = self.saved['CACHE']
        app.ANALYSIS_ENGINES = self.saved['ANALYSIS_ENGINES']
        app.ANALYSIS_ENGINE = self.saved['ANALYSIS_ENGINE']
        app.ANALYSIS_ENGINE_LOCKS = self.saved['ANALYSIS_ENGINE_LOCKS']
        app.ACTIVE_GAME_ANALYSES.clear()
        app.ACTIVE_GAME_ANALYSES.update(self.saved['ACTIVE_GAME_ANALYSES'])
        app.CANCELLED_GAME_IDS.clear()
        app.CANCELLED_GAME_IDS.update(self.saved['CANCELLED_GAME_IDS'])
        app.LATEST_GAME_ID = self.saved['LATEST_GAME_ID']

    def test_shared_position_cost_drop_and_wave_cache_updates_match_legacy(self):
        # 6 sequential moves: adjacent plies share after == next.before, and ply i+2 uses ply i's before as prior!
        records = _build_records(['e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1b5', 'a7a6'])
        candidates = [
            (1, 100000, {'level': 'HIGH', 'reasons': ['largeDriftNearThreshold'], 'observedEpDrift': 0.25, 'nearestThresholdDistance': 0.02}),
            (2, 100000, {'level': 'MEDIUM', 'reasons': [], 'observedEpDrift': 0.04, 'nearestThresholdDistance': 0.05}),
            (3, 100000, {'level': 'MEDIUM', 'reasons': ['thresholdWithinObservedDrift'], 'observedEpDrift': 0.08, 'nearestThresholdDistance': 0.04}),
            (4, 250000, {'level': 'HIGH', 'reasons': ['consistencyWarning'], 'observedEpDrift': 0.12, 'nearestThresholdDistance': 0.01}),
            (5, 100000, {'level': 'MEDIUM', 'reasons': [], 'observedEpDrift': 0.03, 'nearestThresholdDistance': 0.05}),
        ]
        legacy_out, opt_out = _run_both_selectors(
            records, candidates, budget_limit=600000)
        self.assertEqual(opt_out, legacy_out)

        # Now simulate Wave 1 verification populating CACHE for positions from Wave 1,
        # and ensure Wave 2 uses updated CACHE (does NOT stale-cache cache hits across waves).
        sample_score = {'cp': 20, 'mate': None, 'best': 'a7a6', 'iterations': []}
        for fen, target in legacy_out[4].items():
            app._cache_store(fen, sample_score, multipv=1, nodes=target)
        # Keep records[4..5] as Wave 2 escalation/retry candidates using the SAME records objects!
        records_wave_legacy = copy.deepcopy(records)
        records_wave_opt = copy.deepcopy(records)
        prof_leg = _fresh_profile()
        prof_opt = _fresh_profile()
        pt_leg = dict(legacy_out[4])
        pt_opt = dict(opt_out[4])

        # Prime _verifyMeta on Wave 1 in records_wave_opt, then run Wave 2 after CACHE changed!
        app._select_verifications(records_wave_opt, candidates[:2], _fresh_profile(), {}, budget_limit=300000)
        # Recompute Wave 2 on both
        wave2_candidates = [
            (2, 250000, {'level': 'HIGH', 'reasons': ['lateBestMoveChange'], 'observedEpDrift': 0.2, 'nearestThresholdDistance': 0.02}),
            (5, 250000, {'level': 'HIGH', 'reasons': ['mateTransition'], 'observedEpDrift': 0.15, 'nearestThresholdDistance': 0.02}),
        ]
        sel_l, skip_l = _legacy_select_verifications(
            records_wave_legacy, wave2_candidates, prof_leg, pt_leg, budget_limit=2_000_000)
        sel_o, skip_o = app._select_verifications(
            records_wave_opt, wave2_candidates, prof_opt, pt_opt, budget_limit=2_000_000)
        self.assertEqual((sel_o, skip_o, pt_opt), (sel_l, skip_l, pt_leg))
        self.assertEqual(prof_opt['additionalNodesReserved'], prof_leg['additionalNodesReserved'])

    def test_terminal_positions_and_threefold_repetition_history(self):
        # Play Fool's Mate (terminal checkmate) and also a threefold repetition sequence
        fool_records = _build_records(['f2f3', 'e7e5', 'g2g4', 'd8h4'])
        fool_cands = [
            (3, 250000, {'level': 'HIGH', 'reasons': ['mateTransition'], 'observedEpDrift': 0.5, 'nearestThresholdDistance': 0.01}),
        ]
        leg_fool, opt_fool = _run_both_selectors(fool_records, fool_cands, budget_limit=2_000_000)
        self.assertEqual(opt_fool, leg_fool)
        # Terminal mate after Qh4# contributes 0 for after_fen!
        self.assertEqual(opt_fool[2], 300000)

        # Threefold repetition: 1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 Nf6 4. Ng1 Ng8
        rep_records = _build_records([
            'g1f3', 'g8f6', 'f3g1', 'f6g8',
            'g1f3', 'g8f6', 'f3g1', 'f6g8',
        ])
        # All 8 moves have the same repeating FEN family; only ply index 7 (after 4... Ng8) hits threefold claim_draw!
        self.assertIsNone(app.terminal_analysis_result(rep_records[3]['after']))
        self.assertIsNotNone(app.terminal_analysis_result(rep_records[7]['after']))
        rep_cands = [
            (3, 100000, {'level': 'MEDIUM', 'reasons': [], 'observedEpDrift': 0.05, 'nearestThresholdDistance': 0.03}),
            (7, 100000, {'level': 'MEDIUM', 'reasons': [], 'observedEpDrift': 0.05, 'nearestThresholdDistance': 0.03}),
        ]
        leg_rep, opt_rep = _run_both_selectors(rep_records, rep_cands, budget_limit=2_000_000)
        self.assertEqual(opt_rep, leg_rep)

    def test_tight_budget_skips_expensive_and_accepts_cheaper_candidates(self):
        records = _build_records(['e2e4', 'e7e5', 'g1f3', 'b8c6'])
        # Pre-cache ply 0's prior/after so ply 1 becomes cheaper than ply 3
        app._cache_store(records[0]['before'].fen(), {'cp': 0, 'mate': None, 'best': 'e2e4', 'iterations': []}, nodes=50000)
        app._cache_store(records[1]['before'].fen(), {'cp': 0, 'mate': None, 'best': 'e7e5', 'iterations': []}, nodes=250000)
        app._cache_store(records[1]['after'].fen(), {'cp': 0, 'mate': None, 'best': 'g1f3', 'iterations': []}, nodes=100000)
        candidates = [
            # HIGH 250k candidate costing 500k (after=250k + before=250k) -> exceeds 300k cap
            (3, 250000, {'level': 'HIGH', 'reasons': ['consistencyWarning'], 'observedEpDrift': 0.4, 'nearestThresholdDistance': 0.01}),
            # HIGH 250k candidate costing only 250k (before already at 250k) -> fits inside 300k cap!
            (1, 250000, {'level': 'HIGH', 'reasons': [], 'observedEpDrift': 0.02, 'nearestThresholdDistance': 0.05}),
        ]
        leg_out, opt_out = _run_both_selectors(
            records, candidates, budget_limit=300000)
        self.assertEqual(opt_out, leg_out)
        self.assertEqual(opt_out[0], [2])
        self.assertEqual(opt_out[1], [4])
        # Skipped candidate must not pollute position_targets
        self.assertNotIn(records[3]['after'].fen(), opt_out[4])

    def test_equal_priority_tie_breaks_by_smaller_ply(self):
        # Four disjoint/symmetric moves or independent non-overlapping FEN costs after caching shared positions
        records = _build_records(['e2e4', 'e7e5', 'g1f3', 'b8c6', 'd2d4', 'd7d5', 'c2c4', 'c7c6'])
        for rec in records:
            app._cache_store(rec['before'].fen(), {'cp': 0, 'mate': None, 'best': 'a1a1', 'iterations': []}, nodes=50000)
        risk = {'level': 'HIGH', 'reasons': ['consistencyWarning'], 'observedEpDrift': 0.1, 'nearestThresholdDistance': 0.02}
        # Pass candidates in reverse and scrambled orders: identical level, weight, cost must pick smallest ply first.
        candidates_rev = [(6, 100000, risk), (4, 100000, risk), (2, 100000, risk), (0, 100000, risk)]
        leg_out, opt_out = _run_both_selectors(records, candidates_rev, budget_limit=2_000_000)
        self.assertEqual(opt_out, leg_out)
        self.assertEqual(opt_out[0], [1, 3, 5, 7])

    def test_cancellation_during_select_verifications_stops_analysis(self):
        records = _build_records(['e2e4', 'e7e5', 'g1f3', 'b8c6'])
        candidates = [
            (ply, 100000, {'level': 'HIGH', 'reasons': [], 'observedEpDrift': 0.1, 'nearestThresholdDistance': 0.02})
            for ply in range(len(records))
        ]
        app.advance_request('game', 901)
        app.cancel_game_request(901)
        sel, skip = app._select_verifications(
            records, candidates, _fresh_profile(), {}, budget_limit=2_000_000, req_id=901)
        self.assertIsNone(sel)
        self.assertIsNone(skip)

        # Cancel mid-way through selection loop after 1 iteration
        app.advance_request('game', 902)
        orig_is_current = app.request_is_current
        calls = [0]

        def cancel_mid_select(scope, rid):
            if scope == 'game' and rid == 902:
                calls[0] += 1
                if calls[0] >= len(candidates) + 3:
                    app.cancel_game_request(902)
                    return False
            return orig_is_current(scope, rid)

        with patch.object(app, 'request_is_current', side_effect=cancel_mid_select):
            chosen, skipped_w, labels = app._verify_candidate_waves(
                records, candidates, {}, 902, _fresh_profile(), total_plies=len(records))
        self.assertIsNone(chosen)
        self.assertIsNone(skipped_w)
        self.assertIsNone(labels)

        # End-to-end analyse_full_game returns stale=True without launching verification engine calls
        class StubEngine:
            def __init__(self):
                self.nodes_seen = []

            def analyse(self, board, limit, *, multipv=1, root_moves=None):
                self.nodes_seen.append(limit.nodes)
                legal = list(root_moves) if root_moves is not None else list(board.legal_moves)
                return [
                    {
                        'score': chess.engine.PovScore(chess.engine.Cp(20 - i * 10), chess.WHITE),
                        'pv': [legal[i]],
                        'depth': 14,
                        'multipv': i + 1,
                        'nodes': limit.nodes,
                    }
                    for i in range(min(multipv, len(legal)))
                ]

        eng = StubEngine()
        app.ANALYSIS_ENGINES = [eng]
        app.ANALYSIS_ENGINE = eng
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.CACHE = {}
        app.advance_request('game', 903)

        orig_meta = app._record_verification_meta

        def cancel_inside_select(*args, **kwargs):
            app.cancel_game_request(903)
            return orig_meta(*args, **kwargs)

        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_record_verification_meta', side_effect=cancel_inside_select):
            res = app.analyse_full_game('1. e4 e5 2. Nf3 Nc6 *', req_id=903, reliability_mode='selective')
        self.assertTrue(res.get('stale'))
        self.assertEqual(res['labels'], [])
        # Zero 100k/250k verification engine searches started!
        self.assertFalse(any(n >= 100000 for n in eng.nodes_seen))

    def test_full_game_equivalence_legacy_vs_optimized_selector(self):
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 7. Qf3+ Ke6 *'

        class EquivEngine:
            def analyse(self, board, limit, *, multipv=1, root_moves=None):
                ply = len(board.move_stack)
                legal = sorted(
                    list(root_moves) if root_moves is not None else list(board.legal_moves),
                    key=lambda m: m.uci(),
                )
                drift = 160 if (limit.nodes >= 100000 and ply % 3 == 1) else 0
                return [
                    {
                        'score': chess.engine.PovScore(chess.engine.Cp(30 + drift - i * 45), chess.WHITE),
                        'pv': [legal[i]],
                        'depth': 14,
                        'multipv': i + 1,
                        'nodes': limit.nodes,
                    }
                    for i in range(min(multipv, len(legal)))
                ]

        engines = [EquivEngine() for _ in range(3)]
        app.ANALYSIS_ENGINES = engines
        app.ANALYSIS_ENGINE = engines[0]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK, threading.Lock(), threading.Lock()]

        for cap in (None, 12_000_000):
            app.CACHE = {}
            with patch.object(app, 'opening_for_move', return_value=None):
                res_opt = app.analyse_full_game(
                    pgn, reliability_mode='selective',
                    budget=app.GameExtraBudget(total_limit=cap, reliability_mode='selective'))

            app.CACHE = {}
            with patch.object(app, 'opening_for_move', return_value=None), \
                    patch.object(app, '_select_verifications', side_effect=_legacy_select_verifications):
                res_leg = app.analyse_full_game(
                    pgn, reliability_mode='selective',
                    budget=app.GameExtraBudget(total_limit=cap, reliability_mode='selective'))

            self.assertEqual([l['label'] for l in res_opt['labels']], [l['label'] for l in res_leg['labels']])
            self.assertEqual(res_opt['profile']['reliability']['selected100k'], res_leg['profile']['reliability']['selected100k'])
            self.assertEqual(res_opt['profile']['reliability']['selected250k'], res_leg['profile']['reliability']['selected250k'])
            self.assertEqual(res_opt['profile']['reliability']['skippedBudget'], res_leg['profile']['reliability']['skippedBudget'])
            self.assertEqual(res_opt['profile']['reliability']['additionalNodesReserved'], res_leg['profile']['reliability']['additionalNodesReserved'])
            self.assertEqual(res_opt['profile']['reliability']['additionalNodesPeakReserved'], res_leg['profile']['reliability']['additionalNodesPeakReserved'])
            self.assertEqual(res_opt['profile']['reliability']['additionalNodesActual'], res_leg['profile']['reliability']['additionalNodesActual'])
            self.assertEqual(res_opt['profile']['extraBudget']['skippedChecks'], res_leg['profile']['extraBudget']['skippedChecks'])


if __name__ == '__main__':
    unittest.main()
