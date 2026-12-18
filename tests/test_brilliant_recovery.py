import copy
import math
import unittest
from unittest.mock import Mock, patch

import chess
import chess.engine

import app


FEN = 'k1r5/1p6/nP1B4/5p1q/8/6P1/5P2/R4BK1 w - - 0 8'


def accepted():
    board = chess.Board(FEN)
    board.push_uci('a1a6')
    board.push_uci('b7a6')
    return board


def snapshot(board, moves, scores):
    color = 'w' if board.turn else 'b'
    lines = []
    for move, score in zip(moves, scores):
        if isinstance(score, dict):
            value = score
        else:
            cp = 160 * math.log(score / (1 - score))
            value = {'cp': cp if color == 'w' else -cp, 'mate': None}
        lines.append({'move': move, **value})
    return {'completed': True, 'depth': 16, 'budgetNodes': 500000, 'candidates': lines}


def search_pair(first=(.8, .7, .6), second=(.8, .6)):
    board = accepted()
    return [snapshot(board, ['f1g2', 'g3g4', 'f1a6'], first),
            snapshot(board, ['f1g2', 'f1a6'], second)]


class RecoveryQualityTests(unittest.TestCase):
    def check(self, results):
        recovery = app.RecoveryAnalysis()
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=results):
            excluded = recovery.excluded(accepted(), [chess.Move.from_uci('f1a6')])
        return recovery, excluded

    def test_requires_two_agreeing_bad_results(self):
        for first, second, expected in ((.6, .6, True), (.8, .6, False),
                                         (.6, .8, False), (.8, .8, False)):
            with self.subTest(first=first, second=second):
                recovery, excluded = self.check(search_pair((.8, .7, first), (.8, second)))
                self.assertEqual(bool(excluded), expected)
                self.assertEqual(recovery.nodes, 1000000)

    def test_ep_boundary(self):
        for value, expected in ((.79, False), (.789999, True)):
            _, excluded = self.check(search_pair((.8, .795, value), (.8, value)))
            self.assertEqual(bool(excluded), expected)

    def test_mate_loss_even_when_ep_loss_is_tiny_and_longer_mate_allowed(self):
        mate = {'mate': 3, 'cp': None, 'winner': 'w'}
        longer = {'mate': 9, 'cp': None, 'winner': 'w'}
        _, excluded = self.check(search_pair((mate, .999, .998), (mate, .998)))
        self.assertTrue(excluded)
        _, excluded = self.check(search_pair((mate, .999, longer), (mate, longer)))
        self.assertFalse(excluded)

    def test_absent_move_requires_outside_band_or_non_mating_tail(self):
        b = accepted()
        first = snapshot(b, ['f1g2', 'g3g4', 'd6f4'], [.8, .799, .798])
        second = search_pair()[1]
        _, excluded = self.check([first, second])
        self.assertFalse(excluded)
        first = snapshot(b, ['f1g2', 'g3g4', 'd6f4'], [.8, .7, .6])
        _, excluded = self.check([first, second])
        self.assertTrue(excluded)
        mate = {'mate': 3, 'winner': 'w'}
        first = snapshot(b, ['f1g2', 'g3g4', 'd6f4'], [mate, mate, mate])
        second = snapshot(b, ['f1g2', 'f1a6'], [mate, .9999])
        _, excluded = self.check([first, second])
        self.assertFalse(excluded)

    def test_white_black_symmetry(self):
        b = accepted().mirror()
        moves = ['f8g7', 'g6g5', 'f8a3']
        results = [snapshot(b, moves, [.8, .7, .6]),
                   snapshot(b, [moves[0], moves[2]], [.8, .6])]
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=results):
            excluded = app.RecoveryAnalysis().excluded(b, [chess.Move.from_uci(moves[2])])
        self.assertEqual(excluded, {chess.Move.from_uci(moves[2])})

    def test_bad_recapture_does_not_remove_good_alternative(self):
        b = chess.Board('4k3/8/8/3r4/2B1B3/8/8/4K3 w - - 0 1')
        moves = [chess.Move.from_uci(s) for s in ('c4d5', 'e4d5')]
        results = [snapshot(b, ['c4d5', 'e4d5', 'e1f1'], [.8, .6, .5]),
                   snapshot(b, ['c4d5', 'e4d5'], [.8, .6])]
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=results):
            excluded = app.RecoveryAnalysis().excluded(b, moves)
        self.assertEqual(excluded, {moves[1]})

    def test_error_missing_invalid_and_bound_evidence_keep_recaptures(self):
        bad = search_pair()[0]
        bad['candidates'][0]['lowerbound'] = True
        for result in ({'completed': False}, bad, TimeoutError(), OSError(),
                       chess.engine.EngineError('failed')):
            with self.subTest(result=result):
                recovery, excluded = self.check([result])
                self.assertFalse(excluded)
                self.assertEqual(recovery.checks[0]['recaptures'][0]['status'], 'uncertain')

    def test_pair_budget_reservation_and_cache_hits(self):
        b = accepted()
        capture = chess.Move.from_uci('f1a6')
        recovery = app.RecoveryAnalysis()
        recovery.nodes = 1500000
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot') as search:
            self.assertFalse(recovery.excluded(b, [capture]))
            search.assert_not_called()
        first, second = search_pair()
        roots = [chess.Move.from_uci('f1g2'), capture]
        cache = {app.candidate_cache_key(b, 500000, 3): first,
                 app.candidate_cache_key(b, 500000, 2, roots): second}
        recovery = app.RecoveryAnalysis()
        recovery.nodes = 2000000
        with patch.object(app, 'CACHE', cache), \
                patch.object(app, 'ANALYSIS_ENGINE', None):
            self.assertTrue(recovery.excluded(b, [capture]))
        self.assertEqual(recovery.nodes, 2000000)
        self.assertEqual(recovery.calls, 0)

    def test_total_budget_across_positions_never_exceeds_two_million(self):
        recovery = app.RecoveryAnalysis()
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=search_pair() * 2) as search:
            for turn in range(3):
                b = accepted()
                b.fullmove_number += turn
                recovery.excluded(b, [chess.Move.from_uci('f1a6')])
        self.assertEqual(search.call_count, 4)
        self.assertEqual(recovery.nodes, 2000000)
        self.assertEqual(recovery.checks[-1]['reason'], 'recoveryBudgetExhausted')


class RecoveryExchangeTests(unittest.TestCase):
    def test_single_and_game_records_share_decision_without_mutating_features(self):
        b = chess.Board(FEN)
        m = chess.Move.from_uci('a1a6')
        after = b.copy()
        after.push(m)
        before_score = {'mate': 4, 'best': m.uci()}
        after_score = {'mate': 3}
        record = {'before': b, 'after': after, 'opening': None,
                  'move': {'uci': m.uci(), 'color': 'w'}}
        root = snapshot(b, ['a1a6', 'd6c7', 'f1g2'], [.9, .7, .6])
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=[root, *search_pair(), root, *search_pair()]), \
                patch.object(app, 'great_analysis_snapshot', side_effect=AssertionError('Great')):
            single = app.classify(before_score, after_score, m.uci(), 'w', b)
            app._cache_store(b.fen(), before_score)
            app._cache_store(after.fen(), after_score)
            game = app._classify_game_records([record], None, app._new_game_profile())[0]
        self.assertEqual(single, game)
        self.assertEqual(single['label'], 'Brilliant')
        self.assertTrue(single['sacrifice'])
        self.assertFalse(record['moveFeatures']['sacrifice'])
        self.assertNotIn('recoveryChecks', record['moveFeatures']['sacrificeEvidence'])

    def test_forced_recapture_is_not_filtered(self):
        # Qxh7+ leaves the black king exactly one legal reply: Kxh7.
        b = chess.Board('7k/7p/5KQ1/8/8/8/8/8 w - - 0 1')
        move = chess.Move.from_uci('g6h7')
        self.assertTrue(b.is_valid())
        after = b.copy()
        after.push(move)
        self.assertEqual(list(after.legal_moves), [chess.Move.from_uci('h8h7')])
        recovery = app.RecoveryAnalysis()
        with patch.object(recovery, 'excluded', side_effect=AssertionError('forced search')):
            result = app.quality_aware_exchange(b, move, chess.BLACK, recovery, 10000)
        self.assertEqual(result['value'], -800)

    def test_rxa6_adjusts_80_to_180_without_mutating_raw_evidence(self):
        b = chess.Board(FEN)
        move = chess.Move.from_uci('a1a6')
        raw = app.sacrifice_evidence(b, move)
        saved = copy.deepcopy(raw)
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=search_pair()):
            result = app.refine_sacrifice_evidence(b, move, raw, app.RecoveryAnalysis())
        self.assertEqual(raw, saved)
        self.assertTrue(result['qualified'])
        self.assertEqual(result['witness']['netSacrifice'], 80)
        self.assertEqual(result['witness']['adjustedNetSacrifice'], 180)

    def test_good_or_unknown_recapture_keeps_80_and_rejects_sacrifice(self):
        b = chess.Board(FEN)
        m = chess.Move.from_uci('a1a6')
        for results in (search_pair((.8, .7, .8), (.8, .8)), [{'completed': False}]):
            with patch.object(app, 'CACHE', {}), \
                    patch.object(app, 'candidate_analysis_snapshot', side_effect=results):
                e = app.refine_sacrifice_evidence(b, m, app.sacrifice_evidence(b, m), app.RecoveryAnalysis())
            self.assertFalse(e['qualified'])
            self.assertEqual(e['captures'][0]['adjustedNetSacrifice'], 80)

    def test_later_recaptures_checked_and_opponent_unrestricted(self):
        b = chess.Board('3r2k1/8/4p3/R2p4/4P3/8/8/3Q2K1 w - - 0 1')
        # White Qxd5, black ...Rxd5, white Rxd5, black ...exd5, white exd5.
        # White made the initial acceptance; black is the sacrificing side.
        recovery = app.RecoveryAnalysis()
        seen = []
        def keep(board, moves):
            seen.append((board.turn, len(board.move_stack), [m.uci() for m in moves]))
            return set()
        with patch.object(recovery, 'excluded', side_effect=keep):
            app.quality_aware_exchange(b, chess.Move.from_uci('d1d5'), chess.BLACK, recovery, 10000)
        self.assertTrue(any('d8d5' in moves for _, _, moves in seen))
        self.assertTrue(any('e6d5' in moves for _, _, moves in seen))
        self.assertTrue(all(turn == chess.BLACK for turn, _, _ in seen))
        self.assertGreater(max(depth for _, depth, _ in seen), 1)

    def test_forced_exchange_promotion_and_node_exhaustion(self):
        b = chess.Board('7k/8/8/8/8/8/1p6/R3K3 b - - 0 1')
        move = chess.Move.from_uci('b2a1q')
        self.assertIn(move, b.legal_moves)
        recovery = app.RecoveryAnalysis()
        with patch.object(recovery, 'excluded', return_value=set()):
            old = app.static_exchange_evaluation(b, move)
            new = app.quality_aware_exchange(b, move, chess.WHITE, recovery, 10000)
        self.assertEqual(old['value'], new['value'])
        self.assertFalse(app.quality_aware_exchange(b, move, chess.WHITE, recovery, 0)['reliable'])

    def test_stale_search_and_stale_exchange_propagate(self):
        b = chess.Board(FEN)
        m = chess.Move.from_uci('a1a6')
        raw = app.sacrifice_evidence(b, m)
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', return_value={'completed': False, 'reason': 'stale'}):
            result = app.refine_sacrifice_evidence(b, m, raw, app.RecoveryAnalysis())
        self.assertEqual(result['reason'], 'stale')
        self.assertFalse(result['qualified'])

    def test_original_move_quality_failure_skips_recovery(self):
        b = chess.Board(FEN)
        raw = app.sacrifice_evidence(b, chess.Move.from_uci('a1a6'))
        root = snapshot(b, ['a1a6', 'd6c7', 'f1g2'], [.7, .8, .6])
        with patch.object(app, 'refine_sacrifice_evidence') as refine:
            result = app.brilliant_decision(b, 'w', 'a1a6', raw, lambda *_: root)
            refine.assert_not_called()
        self.assertFalse(result['awarded'])

    def test_root_cache_separates_restricted_search_and_root_set_order_is_irrelevant(self):
        b = accepted()
        moves = [chess.Move.from_uci(m) for m in ('f1g2', 'f1a6')]
        self.assertEqual(app.candidate_cache_key(b, 500000, 2, moves),
                         app.candidate_cache_key(b, 500000, 2, moves[::-1]))
        self.assertNotEqual(app.candidate_cache_key(b, 500000, 2, moves),
                            app.candidate_cache_key(b, 500000, 2))
        self.assertNotEqual(app.candidate_cache_key(b, 500000, 2, moves),
                            app.candidate_cache_key(b, 500000, 2, [moves[0], chess.Move.from_uci('g3g4')]))


if __name__ == '__main__':
    unittest.main()
