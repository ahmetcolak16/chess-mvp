import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import chess

import app
from test_brilliant_recovery import snapshot


CASES = json.loads((Path(__file__).parent / 'fixtures/brilliant_alternative_examples.json')
                   .read_text())['examples']


def position():
    board = chess.Board()
    for move in CASES[0]['history']:
        board.push_uci(move)
    return board


def search_with(scores, *, free_moves=None, comparison_scores=None):
    def search(board, nodes, count, **kwargs):
        roots = kwargs.get('root_moves')
        values = comparison_scores if roots is not None and comparison_scores else scores
        moves = [m.uci() for m in (roots if roots is not None else board.legal_moves)]
        moves.sort(key=lambda m: (-values.get(m, .1), m))
        if roots is None and free_moves:
            moves = free_moves
        return snapshot(board, moves[:count], [values.get(m, .1) for m in moves[:count]])
    return search


class AlternativeRecoveryTests(unittest.TestCase):
    def refine(self, search, board=None, recovery=None):
        board = position() if board is None else board
        move = chess.Move.from_uci('f3d4' if board.turn else 'f6d5')
        raw = app.sacrifice_evidence(board, move)
        saved = copy.deepcopy(raw)
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=search) as engine:
            result = app.refine_sacrifice_evidence(board, move, raw, recovery or app.RecoveryAnalysis())
        self.assertEqual(raw, saved)
        return result, engine

    def test_nxd4_bxb7_is_330_and_net_material_is_plus_110_both_colors(self):
        for black in (False, True):
            b = position().mirror() if black else position()
            other, direct1, direct2 = (('g7b2', 'b7d5', 'd8d5') if black else
                                       ('g2b7', 'b2d4', 'd1d4'))
            result, engine = self.refine(search_with({other: .8, direct1: .6, direct2: .5}), b)
            self.assertFalse(result['qualified'])
            capture = result['captures'][0]
            self.assertEqual(capture['adjustedNetSacrifice'], -110)
            self.assertEqual(capture['adjustedMaterialChange'], 110)
            alternative = capture['adjustedSee']['alternativeCaptures'][0]
            self.assertEqual(alternative['move'], other)
            self.assertEqual(alternative['targetSquare'], other[2:])
            self.assertEqual(alternative['seeGain'], 330)
            self.assertTrue(alternative['reliable'])
            self.assertTrue(alternative['usedInMaterial'])
            self.assertTrue(alternative['selectedAtNode'])
            self.assertEqual(engine.call_count, 2)
            self.assertEqual([m.uci() for m in engine.call_args.kwargs['root_moves']],
                             sorted([other, direct1, direct2]))

    def test_direct_and_other_capture_are_alternatives_not_added(self):
        result, _ = self.refine(search_with({'g2b7': .8, 'b2d4': .8, 'd1d4': .8}))
        self.assertEqual(result['captures'][0]['adjustedNetSacrifice'], -110)

    def test_bad_other_capture_can_be_ignored_only_when_both_searches_agree(self):
        scores = {'e2e4': .8, 'g2b7': .6, 'b2d4': .5, 'd1d4': .4}
        result, _ = self.refine(search_with(scores))
        self.assertTrue(result['qualified'])
        self.assertEqual(result['witness']['adjustedNetSacrifice'], 220)
        self.assertFalse(result['witness']['adjustedSee']['alternativeCaptures'][0]['usedInMaterial'])
        for first, second in ((.8, .6), (.6, .8)):
            result, _ = self.refine(search_with({**scores, 'g2b7': first},
                                                comparison_scores={**scores, 'g2b7': second}))
            self.assertFalse(result['qualified'])
            self.assertEqual(result['captures'][0]['adjustedSee']['reason'], 'alternativeQualityUncertain')

    def test_absent_good_comparison_does_not_prove_good_free_search(self):
        scores = {'e2e4': .8, 'a2a4': .799, 'c2c4': .798,
                  'g2b7': .8, 'b2d4': .5, 'd1d4': .4}
        result, _ = self.refine(search_with(scores, free_moves=['e2e4', 'a2a4', 'c2c4']))
        item = result['captures'][0]['adjustedSee']['alternativeCaptures'][0]
        self.assertFalse(result['qualified'])
        self.assertEqual(item['status'], 'uncertain')
        self.assertIsNone(item['unrestricted']['bad'])
        self.assertFalse(item['comparison']['bad'])

    def test_absent_bad_tail_and_bad_comparison_can_exclude(self):
        scores = {'e2e4': .8, 'a2a4': .6, 'c2c4': .5,
                  'g2b7': .4, 'b2d4': .3, 'd1d4': .2}
        result, _ = self.refine(search_with(scores, free_moves=['e2e4', 'a2a4', 'c2c4']))
        self.assertTrue(result['qualified'])
        item = result['witness']['adjustedSee']['alternativeCaptures'][0]
        self.assertTrue(item['unrestricted']['bad'])
        self.assertFalse(item['unrestricted']['present'])

    def test_other_capture_quality_boundary_is_inclusive(self):
        for ep, used in ((.79, True), (.789999, False)):
            result, _ = self.refine(search_with({'e2e4': .8, 'g2b7': ep, 'b2d4': .5, 'd1d4': .4}))
            item = result['captures'][0]['adjustedSee']['alternativeCaptures'][0]
            self.assertEqual(item['usedInMaterial'], used)
            self.assertEqual(result['qualified'], not used)

    def test_mate_loss_rejects_other_capture_and_longer_mate_preserves_it(self):
        def search(board, nodes, count, **kwargs):
            moves = ['e2e4', 'g2b7', 'b2d4', 'd1d4']
            if kwargs.get('root_moves') is None:
                moves = moves[:3]
            values = [{'mate': 3, 'winner': 'w'}, other, .6, .5]
            return snapshot(board, moves, values)
        for other, expected in ((.999, True), ({'mate': 9, 'winner': 'w'}, False)):
            result, _ = self.refine(search)
            self.assertEqual(result['qualified'], expected)
            item = result['captures'][0]['adjustedSee']['alternativeCaptures'][0]
            self.assertEqual(item['unrestricted']['mateLost'], expected)

    def test_nonpositive_or_uncertain_other_see(self):
        original = app.static_exchange_evaluation
        for value in (0, -100, None):
            def see(board, move, *args, **kwargs):
                if move.uci() == 'g2b7':
                    return {'value': value, 'reliable': value is not None,
                            'nodes': 1, 'reason': 'completed' if value is not None else 'nodeBudgetExceeded'}
                return original(board, move, *args, **kwargs)
            with patch.object(app, 'static_exchange_evaluation', side_effect=see):
                result, engine = self.refine(search_with({'e2e4': .8, 'b2d4': .5, 'd1d4': .4}))
            self.assertEqual(result['qualified'], value is not None)
            item = result['captures'][0]['adjustedSee']['alternativeCaptures'][0]
            self.assertFalse(item['usedInMaterial'])
            self.assertNotIn(chess.Move.from_uci('g2b7'), engine.call_args.kwargs['root_moves'])

    def test_other_see_counts_against_shared_budget(self):
        # Raw SEE uses 3 nodes; adjusted root uses 1, Bxb7 uses the fifth.
        for budget, expected in ((4, False), (5, True)):
            with patch.object(app, 'BRILLIANT_SEE_MAX_NODES', budget):
                result, _ = self.refine(search_with({'g2b7': .8, 'b2d4': .6, 'd1d4': .5}))
            self.assertLessEqual(result['seeNodes'] + result['recoverySeeNodes'], budget)
            self.assertEqual(result['captures'][0]['adjustedSee']['reliable'], expected)
            self.assertFalse(result['qualified'])

    def test_engine_budget_errors_missing_and_cancellation_cannot_create_sacrifice(self):
        for response in ({'completed': False}, RuntimeError('failed'), ValueError('failed'),
                         {'completed': False, 'reason': 'stale'}):
            result, _ = self.refine([response])
            self.assertFalse(result['qualified'])
            if isinstance(response, dict) and response.get('reason') == 'stale':
                self.assertEqual(result['reason'], 'stale')
        recovery = app.RecoveryAnalysis()
        recovery.nodes = 2000000
        result, engine = self.refine(search_with({}), recovery=recovery)
        engine.assert_not_called()
        self.assertFalse(result['qualified'])
        self.assertEqual(recovery.nodes, 2000000)

    def test_cancellation_inside_alternative_see(self):
        b = position()
        b.push_uci('f3d4')
        recovery = app.RecoveryAnalysis()
        with patch.object(app, 'request_is_current', side_effect=[True, True, False]), \
                patch.object(app, 'candidate_analysis_snapshot') as search:
            result = app.quality_aware_exchange(b, chess.Move.from_uci('c6d4'),
                                                chess.WHITE, recovery, 1000)
        self.assertEqual(result['reason'], 'stale')
        self.assertTrue(recovery.stale)
        search.assert_not_called()

    def test_memo_separates_expanded_comparison_root_lists(self):
        b = position()
        b.push_uci('f3d4')
        b.push_uci('c6d4')
        recovery = app.RecoveryAnalysis()
        captures = [chess.Move.from_uci(m) for m in ('b2d4', 'd1d4')]
        with patch.object(app, 'CACHE', {}), patch.object(app, 'candidate_analysis_snapshot',
                side_effect=search_with({'g2b7': .8, 'b2d4': .6, 'd1d4': .5})) as engine:
            recovery.excluded(b, captures)
            recovery.excluded(b, [*captures, chess.Move.from_uci('g2b7')])
            recovery.excluded(b, [chess.Move.from_uci('g2b7'), *captures[::-1]])
        self.assertEqual(engine.call_count, 4)
        self.assertEqual(len(recovery.checks), 2)

    def test_raw_proven_sacrifice_fast_path_never_refines(self):
        b = position()
        with patch.object(app, 'refine_sacrifice_evidence', side_effect=AssertionError('refine')):
            result = app.brilliant_decision(b, 'w', 'f3d4', {'qualified': True},
                lambda *_: snapshot(b, ['f3d4', 'd1d4', 'd1d3'], [.8, .6, .5]))
        self.assertTrue(result['awarded'])

    def test_later_exchange_stages_also_examine_other_squares(self):
        b = chess.Board('3r2k1/7b/4p1N1/R2p4/4P3/8/8/3Q2K1 w - - 0 1')
        recovery = app.RecoveryAnalysis()
        def search(board, nodes, count, **kwargs):
            scores = {m.uci(): .8 for m in board.generate_legal_captures()}
            return search_with(scores)(board, nodes, count, **kwargs)
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=search):
            result = app.quality_aware_exchange(b, chess.Move.from_uci('d1d5'),
                                                chess.BLACK, recovery, 10000)
        alternatives = [item for item in result['alternativeCaptures'] if item['move'] == 'h7g6']
        self.assertGreaterEqual(len({item['fen'] for item in alternatives}), 2)
        self.assertTrue(any(item['usedInMaterial'] for item in alternatives))
        self.assertLessEqual(recovery.nodes, 2000000)

    def test_pawn_capture_after_en_passant_and_all_capture_promotions_are_scanned(self):
        cases = [('7k/8/8/3pP3/8/p7/1R6/7K w - d6 0 1', 'e5d6', ['a3b2']),
                 ('4k3/8/8/3r4/8/8/7p/K2Q2R1 w - - 0 1', 'd1d5',
                  ['h2g1b', 'h2g1n', 'h2g1q', 'h2g1r'])]
        for fen, uci, expected in cases:
            b = chess.Board(fen)
            scores = {m: .8 if m.endswith('q') or len(m) == 4 else .3 for m in expected}
            recovery = app.RecoveryAnalysis()
            with patch.object(app, 'CACHE', {}), patch.object(app, 'candidate_analysis_snapshot',
                    side_effect=search_with(scores)):
                result = app.quality_aware_exchange(b, chess.Move.from_uci(uci), chess.BLACK,
                                                    recovery, 10000)
            self.assertTrue(result['reliable'])
            self.assertEqual([item['move'] for item in result['alternativeCaptures']], expected)
            self.assertEqual(result['value'], -400 if uci == 'e5d6' else -800)

    def test_pinned_other_capture_is_not_scanned(self):
        b = chess.Board('6k1/5Nr1/8/3r4/8/8/8/K2Q2R1 w - - 0 1')
        # The pinned rook may move along the pin, but not capture sideways.
        b_after = b.copy()
        b_after.push_uci('d1d5')
        self.assertIn(chess.Move.from_uci('g7f7'), b_after.pseudo_legal_moves)
        self.assertNotIn(chess.Move.from_uci('g7f7'), b_after.legal_moves)
        with patch.object(app, 'CACHE', {}), patch.object(app, 'candidate_analysis_snapshot',
                side_effect=search_with({'g7g1': .8})):
            result = app.quality_aware_exchange(b, chess.Move.from_uci('d1d5'), chess.BLACK,
                                                app.RecoveryAnalysis(), 10000)
        self.assertNotIn('g7f7', [item['move'] for item in result['alternativeCaptures']])

    def test_hanging_capture_uses_net_see_not_visible_victim_value(self):
        b = chess.Board('6k1/1r6/1p6/2B5/8/8/3n4/3RK3 w - - 0 1')
        # Rxd2 is the initial acceptance; black ...bxc5 appears to win 330,
        # but a white rook on c1 can recapture the pawn, leaving only 230.
        b.set_piece_at(chess.C1, chess.Piece(chess.ROOK, chess.WHITE))
        with patch.object(app, 'CACHE', {}), patch.object(app, 'candidate_analysis_snapshot',
                side_effect=search_with({'b6c5': .8})):
            result = app.quality_aware_exchange(b, chess.Move.from_uci('d1d2'), chess.BLACK,
                                                app.RecoveryAnalysis(), 10000)
        item = next(item for item in result['alternativeCaptures'] if item['move'] == 'b6c5')
        self.assertEqual(item['seeGain'], 230)
        self.assertEqual(result['value'], 90)

    def test_uncertain_acceptance_does_not_block_independent_reliable_witness(self):
        b = position()
        b.set_piece_at(chess.F5, chess.Piece(chess.KNIGHT, chess.BLACK))
        move = chess.Move.from_uci('f3d4')
        raw = app.sacrifice_evidence(b, move)
        self.assertFalse(raw['qualified'])
        good = search_with({'e2e4': .8, 'b2d4': .3, 'd1d4': .2, 'g2b7': .1})
        def search(board, *args, **kwargs):
            if board.peek().uci() == 'c6d4':
                return {'completed': False, 'reason': 'analysisUnavailable'}
            return good(board, *args, **kwargs)
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=search):
            result = app.refine_sacrifice_evidence(b, move, raw, app.RecoveryAnalysis())
        self.assertTrue(result['qualified'])
        self.assertFalse(result['captures'][0]['adjustedSee']['reliable'])
        self.assertEqual(result['witness']['capture'], 'f5d4')

    def test_original_quality_requires_exact_scores_and_preserves_forced_mate(self):
        b = position()
        mate = {'mate': 3, 'winner': 'w'}
        for played, reason in ((.999, 'mateLost'), ({'mate': 9, 'winner': 'w'}, 'verifiedSacrifice')):
            root = snapshot(b, ['d1d4', 'f3d4', 'd1d3'], [mate, played, .6])
            result = app.brilliant_decision(b, 'w', 'f3d4', {'qualified': True}, lambda *_: root)
            self.assertEqual(result['reason'], reason)
        for flag in ('lowerbound', 'upperbound'):
            root = snapshot(b, ['f3d4', 'd1d4', 'd1d3'], [.8, .6, .5])
            root['candidates'][0][flag] = True
            result = app.brilliant_decision(b, 'w', 'f3d4', {'qualified': True}, lambda *_: root)
            self.assertEqual(result['reason'], 'invalidCandidates')

    def test_reliability_distance_uses_new_ep_threshold(self):
        distances = app._threshold_distances({'brilliantDecision': {'playedEp': .42}})
        self.assertEqual(distances['brilliantPlayedEp'], 0)

    def test_single_and_full_game_path_match_without_mutating_raw_features(self):
        b = position()
        after = b.copy()
        after.push_uci('f3d4')
        root = snapshot(b, ['f3d4', 'd1d4', 'd1d3'], [.8, .6, .5])
        scores = {'cp': 222, 'mate': None, 'best': 'f3d4'}
        record = {'before': b, 'after': after, 'opening': None,
                  'move': {'uci': 'f3d4', 'color': 'w'}}
        offsite = search_with({'g2b7': .8, 'b2d4': .6, 'd1d4': .5})
        def search(board, *args, **kwargs):
            return root if board.fen() == b.fen() else offsite(board, *args, **kwargs)
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=search), \
                patch.object(app, 'great_decision', return_value={'awarded': True}):
            single = app.classify(scores, scores, 'f3d4', 'w', b)
            app._cache_store(b.fen(), scores)
            app._cache_store(after.fen(), scores)
            game = app._classify_game_records([record], None, app._new_game_profile())[0]
        self.assertEqual(single, game)
        self.assertEqual(single['label'], 'Great')
        self.assertNotIn('recoveryChecks', record['moveFeatures']['sacrificeEvidence'])


if __name__ == '__main__':
    unittest.main()
