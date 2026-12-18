import json
import math
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import chess
import chess.engine

import app


CASES = json.loads((Path(__file__).parent / 'fixtures/brilliant_examples.json').read_text())['examples']


def position(case):
    board = chess.Board()
    for uci in case['history']:
        board.push_uci(uci)
    return board


def snapshot(board, moves, eps):
    sign = 1 if board.turn else -1
    return {'completed': True, 'budgetNodes': 500000, 'depth': 18,
            'candidates': [{'move': move, 'cp': sign * 160 * math.log(ep / (1 - ep)),
                            'mate': None} for move, ep in zip(moves, eps)]}


class SacrificeTests(unittest.TestCase):
    def test_all_ten_positive_fixtures_and_mirrors_have_real_witnesses(self):
        amounts = [330, 170, 220, 170, 300, 130, 170, 170, 220, 220]
        for case, amount in zip(CASES, amounts):
            board = position(case)
            self.assertEqual(board.fen(), case['fen'])
            move = chess.Move.from_uci(case['uci'])
            for mirrored in (False, True):
                with self.subTest(example=case['example'], mirrored=mirrored):
                    b = board.mirror() if mirrored else board
                    m = (chess.Move(chess.square_mirror(move.from_square),
                                    chess.square_mirror(move.to_square)) if mirrored else move)
                    original = b.fen()
                    evidence = app.sacrifice_evidence(b, m)
                    self.assertTrue(evidence['qualified'])
                    self.assertEqual(evidence['witness']['netSacrifice'], amount)
                    self.assertEqual(b.fen(), original)

    def test_other_piece_offer_and_bad_queen_capture(self):
        for number, victim in ((1, 'c4'), (4, 'f8'), (9, 'e4')):
            case = CASES[number - 1]
            evidence = app.sacrifice_evidence(position(case), chess.Move.from_uci(case['uci']))
            self.assertEqual(evidence['witness']['victimSquare'], victim)
        board = position(CASES[8])
        board.push_uci('f3e5')
        self.assertEqual(app.static_exchange_evaluation(board, chess.Move.from_uci('e6e5'))['value'], -580)

    def test_equal_exchange_free_capture_and_pawn_only_are_not_sacrifices(self):
        for fen, uci in (
            ('3rk3/8/8/3r4/8/8/8/3RK3 w - - 0 1', 'd1d5'),
            ('4k3/8/8/3r4/8/8/8/3RK3 w - - 0 1', 'd1d5'),
            ('4k3/8/8/2p5/8/3P4/8/4K3 w - - 0 1', 'd3d4'),
            # Capturing queen wins more than the offered rook is worth.
            ('3rk3/8/8/3q4/8/8/8/3RK3 w - - 0 1', 'd1d5'),
            # The e7 rook is pinned and cannot legally capture Qh7.
            ('4k3/4r1Q1/8/8/8/8/8/4RK2 w - - 0 1', 'g7h7'),
        ):
            with self.subTest(uci=uci, fen=fen):
                b = chess.Board(fen)
                m = chess.Move.from_uci(uci)
                self.assertIn(m, b.legal_moves)
                self.assertFalse(app.sacrifice_evidence(b, m)['qualified'])

    def test_threshold_is_inclusive_and_uncertain_see_cannot_qualify(self):
        b = position(CASES[0])
        m = chess.Move.from_uci(CASES[0]['uci'])
        for value, reliable, expected in ((100, True, True), (99, True, False),
                                          (None, False, False), (0, True, False)):
            with patch.object(app, 'static_exchange_evaluation', return_value={
                    'value': value, 'reliable': reliable, 'nodes': 1, 'reason': 'test'}):
                self.assertEqual(app.sacrifice_evidence(b, m)['qualified'], expected)

    def test_total_see_budget_stops_work(self):
        b = position(CASES[8])
        with patch.object(app, 'BRILLIANT_SEE_MAX_NODES', 2), \
                patch.object(app, 'static_exchange_evaluation', return_value={
                    'value': None, 'reliable': False, 'nodes': 2, 'reason': 'budget'}) as see:
            evidence = app.sacrifice_evidence(b, chess.Move.from_uci('f3e5'))
        self.assertFalse(evidence['qualified'])
        self.assertEqual(evidence['reason'], 'seeBudgetExhausted')
        self.assertEqual(see.call_count, 1)
        self.assertEqual(see.call_args.args[2], 2)

    def test_promotion_gain_is_deducted_and_en_passant_gain_is_counted(self):
        # Promoted knight can be taken, but promotion already gained 220.
        b = chess.Board('1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1')
        e = app.sacrifice_evidence(b, chess.Move.from_uci('a7a8n'))
        self.assertEqual(e['moveMaterialGain'], 220)
        self.assertEqual(e['witness']['netSacrifice'], 100)
        b = chess.Board('4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1')
        e = app.sacrifice_evidence(b, chess.Move.from_uci('e5d6'))
        self.assertEqual(e['moveMaterialGain'], 100)
        self.assertFalse(e['qualified'])


class BrilliantQualityTests(unittest.TestCase):
    def decision(self, eps, *, black=False, played=1):
        board = chess.Board()
        if black:
            board.push_uci('e2e4')
        moves = [m.uci() for m in board.legal_moves][:3]
        lookup = Mock(return_value=snapshot(board, moves, eps))
        result = app.brilliant_decision(board, 'b' if black else 'w', moves[played],
                                        {'qualified': True}, lookup)
        self.assertEqual(lookup.call_args.args[1:], (500000, 3))
        return result

    def test_quality_and_minimum_ep_boundaries_for_both_colors(self):
        for black in (False, True):
            for eps, expected in (((.43, .42, .3), True),
                                  ((.430001, .42, .3), False),
                                  ((.42, .419999, .3), False),
                                  ((.42, .420001, .3), True),
                                  ((.98, .975, .97), True)):
                with self.subTest(black=black, eps=eps):
                    self.assertEqual(self.decision(eps, black=black)['awarded'], expected)

    def test_expands_when_played_is_fourth_near_best(self):
        b = chess.Board()
        moves = [m.uci() for m in b.legal_moves][:6]
        lookup = Mock(side_effect=[snapshot(b, moves[:3], [.8, .799, .798]),
                                   snapshot(b, moves, [.8, .799, .798, .795, .6, .4])])
        d = app.brilliant_decision(b, 'w', moves[3], {'qualified': True}, lookup)
        self.assertTrue(d['awarded'])
        self.assertEqual([c.args[2] for c in lookup.call_args_list], [3, 6])

    def test_absent_move_outside_quality_band_does_not_expand(self):
        b = chess.Board()
        moves = [m.uci() for m in b.legal_moves][:4]
        lookup = Mock(return_value=snapshot(b, moves[:3], [.8, .79, .78]))
        d = app.brilliant_decision(b, 'w', moves[3], {'qualified': True}, lookup)
        self.assertEqual(d['reason'], 'playedOutsideQualityBand')
        lookup.assert_called_once()

    def test_missing_malformed_and_failed_analysis_never_awards(self):
        b = chess.Board()
        moves = [m.uci() for m in b.legal_moves][:3]
        bad = snapshot(b, moves, [.8, .7, .6])
        bad['candidates'][1]['cp'] = float('nan')
        for result in ({'completed': False}, {'completed': False, 'reason': 'stale'}, bad,
                       {'completed': True, 'candidates': []}):
            d = app.brilliant_decision(b, 'w', moves[0], {'qualified': True}, lambda *_: result)
            self.assertFalse(d['awarded'])
        for error in (TimeoutError(), chess.engine.EngineError('failed'), OSError()):
            d = app.brilliant_decision(b, 'w', moves[0], {'qualified': True}, Mock(side_effect=error))
            self.assertEqual(d['reason'], 'analysisUnavailable')

    def test_no_offer_and_forced_skip_engine(self):
        lookup = Mock(side_effect=AssertionError('unexpected search'))
        b = chess.Board()
        self.assertFalse(app.brilliant_decision(b, 'w', 'e2e4', {'qualified': False}, lookup)['awarded'])
        forced = chess.Board('7k/7Q/5K2/8/8/8/8/8 b - - 0 1')
        self.assertEqual(forced.legal_moves.count(), 1)
        self.assertFalse(app.brilliant_decision(forced, 'b', 'h8h7', {'qualified': True}, lookup)['awarded'])
        lookup.assert_not_called()


class BrilliantIntegrationTests(unittest.TestCase):
    def test_full_game_records_reuse_features_and_never_prefetch_pv2(self):
        case = CASES[4]
        b = position(case)
        after_board = b.copy()
        after_board.push_uci(case['uci'])
        score = {'cp': -300, 'mate': None, 'best': case['uci']}
        moves = [case['uci']] + [m.uci() for m in b.legal_moves if m.uci() != case['uci']][:2]
        record = {'before': b, 'after': after_board, 'opening': None,
                  'move': {'uci': case['uci'], 'color': 'b'}}
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', return_value=snapshot(b, moves, [.8, .79, .6])), \
                patch.object(app, 'move_features', wraps=app.move_features) as features, \
                patch.object(app, '_prefetch_game_jobs', return_value=True) as prefetch:
            app._cache_store(b.fen(), score)
            app._cache_store(after_board.fen(), score)
            first = app._classify_game_records([record], None, app._new_game_profile())
            second = app._classify_game_records([record], None, app._new_game_profile())
            self.assertEqual(first, second)
            self.assertEqual(first[0]['label'], 'Brilliant')
            features.assert_called_once()
            self.assertTrue(all(call.args[1] == [] for call in prefetch.call_args_list))

    def test_failed_brilliant_analysis_falls_back_to_great(self):
        case = CASES[0]
        before = {'cp': 500, 'mate': None, 'best': case['uci']}
        with patch.object(app, 'great_decision', return_value={'awarded': True}) as great:
            result = app.classify(before, before, case['uci'], 'w', position(case),
                                  brilliant_analysis_lookup=lambda *_: {'completed': False, 'reason': 'analysisUnavailable'})
        self.assertEqual(result['label'], 'Great')
        great.assert_called_once()

    def test_deep_root_rescues_bad_shallow_loss_and_single_game_paths_agree(self):
        case = CASES[4]
        b = position(case)
        moves = [case['uci']] + [m.uci() for m in b.legal_moves if m.uci() != case['uci']][:2]
        root = snapshot(b, moves, [.8, .797, .7])
        before = {'cp': -300, 'mate': None, 'best': case['uci']}
        after = {'cp': 0, 'mate': None}
        features = app.move_features(b, chess.Move.from_uci(case['uci']))
        with patch.object(app, 'candidate_analysis_snapshot', return_value=root), \
                patch.object(app, 'great_analysis_snapshot', side_effect=AssertionError('Great')), \
                patch.object(app, 'analyse', side_effect=AssertionError('legacy search')):
            single = app.classify(before, after, case['uci'], 'b', b)
            game = app.classify(before, after, case['uci'], 'b', b, request_scope='game',
                                analysis_lookup=lambda *_: before, move_feature_data=features)
        self.assertEqual(single['label'], 'Brilliant')
        self.assertGreater(single['rawEpLoss'], .01)
        self.assertEqual(single, game)

    def test_miss_and_book_skip_brilliant_engine(self):
        case = CASES[0]
        b = position(case)
        before = {'cp': 500, 'mate': None, 'best': case['uci']}
        lookup = Mock(side_effect=AssertionError('Brilliant search'))
        with patch.object(app, 'missed_mate_opportunity', return_value=True):
            result = app.classify(before, before, case['uci'], 'w', b,
                                  brilliant_analysis_lookup=lookup)
        self.assertEqual(result['label'], 'Miss')
        result = app.classify({}, {}, case['uci'], 'w', b, opening={'eco': 'test'},
                              brilliant_analysis_lookup=lookup)
        self.assertEqual(result['label'], 'Book')
        lookup.assert_not_called()

    def test_stale_brilliant_stops_classification_before_great(self):
        case = CASES[0]
        before = {'cp': 500, 'mate': None, 'best': case['uci']}
        with patch.object(app, 'great_analysis_snapshot', side_effect=AssertionError('Great')):
            result = app.classify(before, before, case['uci'], 'w', position(case),
                                  brilliant_analysis_lookup=lambda *_: {'completed': False, 'reason': 'stale'})
        self.assertEqual(result, {'stale': True})

    def test_cache_separates_history_count_budget_and_engine(self):
        b = chess.Board()
        for uci in ('g1f3', 'g8f6', 'f3g1', 'f6g8'):
            b.push_uci(uci)
        no_history = chess.Board(b.fen())
        engine = Mock(spec=['analyse'])
        def analyse(board, limit, multipv):
            return [{'depth': 10, 'multipv': i + 1, 'nodes': limit.nodes,
                     'score': chess.engine.PovScore(chess.engine.Cp(100 - i), chess.WHITE),
                     'pv': [m]} for i, m in enumerate(list(board.legal_moves)[:multipv])]
        engine.analyse.side_effect = analyse
        with patch.object(app, 'ANALYSIS_ENGINE', engine), patch.object(app, 'CACHE', {}):
            app.candidate_analysis_snapshot(b, 500000, 3)
            app.candidate_analysis_snapshot(b, 500000, 3)
            app.candidate_analysis_snapshot(no_history, 500000, 3)
            app.candidate_analysis_snapshot(b, 500000, 6)
            app.candidate_analysis_snapshot(b, 100000, 3)
            with patch.object(app, 'ACTIVE_ENGINE_ID', 'different-engine'):
                app.candidate_analysis_snapshot(b, 500000, 3)
        self.assertEqual(engine.analyse.call_count, 5)


if __name__ == '__main__':
    unittest.main()
