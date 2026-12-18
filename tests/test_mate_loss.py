import copy
import math
import unittest
from unittest.mock import patch

import chess
import chess.engine

import app


def evidence(board, x=-3, second_x=None, mates=(24, 31)):
    moves = list(board.legal_moves)
    played, alternative = moves[0].uci(), moves[1].uci()
    sign = 1 if board.turn else -1

    def cp(move, value):
        return {'move': move, 'cp': value * 100 * sign, 'mate': None}

    def snapshot(nodes, candidates):
        return {'completed': True, 'budgetNodes': nodes, 'depth': 18, 'candidates': candidates}

    free = snapshot(500000, [cp(alternative, x)] + [
        cp(m.uci(), x - 1) for m in moves if m.uci() != alternative][:min(2, len(moves) - 1)])
    comparisons = [snapshot(nodes, [cp(alternative, value),
                    {'move': played, 'cp': None, 'mate': -mate * sign,
                     'winner': 'b' if board.turn else 'w'}])
                   for nodes, value, mate in zip((500000, 1000000),
                                                (x, x if second_x is None else second_x), mates)]
    return played, alternative, [free, *comparisons]


class MateLossTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.addCleanup(patch.stopall)
        patch.object(app, 'CACHE', {}).start()

    def decision(self, x=-3, second_x=None, board=None, snapshots=None, before=None):
        board = self.board if board is None else board
        played, alternative, generated = evidence(board, x, second_x)
        color = 'w' if board.turn else 'b'
        with patch.object(app, 'candidate_analysis_snapshot', side_effect=(
                generated if snapshots is None else snapshots)) as search:
            result = app.mate_loss_decision(board, color, played,
                                           before or {'cp': x * 100 * (1 if board.turn else -1)},
                                           {'mate': -20 if board.turn else 20})
        return result, search

    def test_curve_points_interpolation_continuity_and_clamping(self):
        for x, expected in ((-100, .075), (-10, .075), (-5, .15), (-3, .2166666667),
                            (-2, .25), (-1, .375), (0, .5), (100, .5)):
            self.assertAlmostEqual(app.mate_loss_floor(x), expected)
        for x in (-10, -5, -2, 0):
            self.assertAlmostEqual(app.mate_loss_floor(x - 1e-8), app.mate_loss_floor(x + 1e-8))
        values = [app.mate_loss_floor(x / 10) for x in range(-150, 21)]
        self.assertEqual(values, sorted(values))

    def test_badge_boundaries_are_strict(self):
        for loss, label in ((.075, 'Inaccuracy'), (.1, 'Inaccuracy'),
                            (math.nextafter(.1, 1), 'Mistake'), (.2, 'Mistake'),
                            (math.nextafter(.2, 1), 'Blunder')):
            self.assertEqual(app.mate_loss_label(loss), label)

    def test_both_colors_positions_and_long_changing_mate_distances(self):
        for board in (self.board, self.board.mirror()):
            for x, label in ((-1, 'Blunder'), (-2.78, 'Blunder'), (-3, 'Blunder'),
                             (-5, 'Mistake'), (-10, 'Inaccuracy'), (-50, 'Inaccuracy')):
                with self.subTest(color=board.turn, x=x):
                    result, search = self.decision(x, board=board)
                    self.assertTrue(result['applied'])
                    self.assertEqual(result['label'], label)
                    self.assertAlmostEqual(result['loss'], app.mate_loss_floor(x))
                    self.assertEqual(search.call_count, 3)
                    self.assertEqual([c.args[1] for c in search.call_args_list], [500000, 500000, 1000000])
                    self.assertIsNone(search.call_args_list[0].kwargs['root_moves'])
                    self.assertEqual(search.call_args_list[1].kwargs['root_moves'],
                                     search.call_args_list[2].kwargs['root_moves'])

    def test_smaller_verification_penalty_and_winning_mate_alternative(self):
        result, _ = self.decision(-1, second_x=-5)
        self.assertEqual(result['loss'], .15)
        _, _, snapshots = evidence(self.board)
        for snapshot in snapshots:
            snapshot['candidates'][0].update(cp=None, mate=12, winner='w')
        result, _ = self.decision(snapshots=snapshots)
        self.assertEqual(result['loss'], 1)
        result, _ = self.decision(2)
        self.assertGreater(result['loss'], .5)  # Existing EP can exceed the floor.

    def test_invalid_or_contradictory_comparisons_fail_closed(self):
        _, _, source = evidence(self.board)
        edits = [
            lambda s: s[2].update(completed=False, reason='incompleteMultiPV'),
            lambda s: s[2]['candidates'].pop(),
            lambda s: s[2]['candidates'][1].update(cp=-1000, mate=None, winner=None),
            lambda s: s[2]['candidates'][0].update(cp=None, mate=-40, winner='b'),
            lambda s: s[2]['candidates'][1].update(mate=40, winner='w'),
            lambda s: s[2]['candidates'][1].update(mate=-40, winner='w'),
            lambda s: s[2]['candidates'][0].update(cp=float('nan')),
            lambda s: s[2]['candidates'][0].update(lowerbound=True),
            lambda s: s[2]['candidates'][1].update(upperbound=True),
            lambda s: s[2]['candidates'][0].update(depth=19),
            lambda s: s[2].pop('depth'),
            lambda s: s[2].update(budgetNodes=500000),
            lambda s: s[2]['candidates'][1].update(move=s[2]['candidates'][0]['move']),
            lambda s: s[2]['candidates'][0].update(move='a1a8'),
        ]
        for edit in edits:
            snapshots = copy.deepcopy(source)
            edit(snapshots)
            with self.subTest(snapshots=snapshots):
                result, _ = self.decision(snapshots=snapshots)
                self.assertFalse(result['applied'])
                self.assertTrue(result['uncertain'])
                self.assertIsNone(result['loss'])

    def test_prior_opponent_mate_does_not_search(self):
        result, search = self.decision(before={'mate': -99})
        self.assertEqual(result['reason'], 'alreadyMated')
        search.assert_not_called()

    def test_discovery_rejects_all_mated_and_incomplete_candidates(self):
        _, _, snapshots = evidence(self.board)
        for candidate in snapshots[0]['candidates']:
            candidate.update(cp=None, mate=-20, winner='b')
        result, search = self.decision(snapshots=snapshots)
        self.assertEqual(result['reason'], 'noNonMatingAlternative')
        self.assertEqual(search.call_count, 1)
        snapshots[0]['candidates'].pop()
        result, search = self.decision(snapshots=snapshots)
        self.assertEqual(result['reason'], 'invalidDiscovery')
        self.assertEqual(search.call_count, 1)

    def test_two_legal_moves_discovery_requests_both(self):
        board = chess.Board('7k/8/8/5K2/8/8/8/R7 b - - 0 1')
        # g7 is attacked by the king; g8 and h7 remain legal.
        board.set_piece_at(chess.F6, chess.Piece(chess.KING, chess.WHITE))
        board.remove_piece_at(chess.F5)
        self.assertTrue(board.is_valid())
        self.assertEqual(board.legal_moves.count(), 2)
        result, search = self.decision(board=board)
        self.assertTrue(result['applied'])
        self.assertEqual(search.call_args_list[0].args[2], 2)

    def test_no_new_mate_skips_search_and_mate_zero_needs_winner(self):
        with patch.object(app, 'candidate_analysis_snapshot', side_effect=AssertionError('search')):
            for after in ({'cp': -1000}, {'mate': 10}, {'mate': 0}):
                result = app.mate_loss_decision(self.board, 'w', 'g1h3', {'cp': -100}, after)
                self.assertEqual(result['reason'], 'noOpponentMate')
        _, _, snapshots = evidence(self.board)
        for s in snapshots[1:]:
            s['candidates'][1].update(mate=0, winner='b')
        result, _ = self.decision(snapshots=snapshots)
        self.assertTrue(result['applied'])
        snapshots[2]['candidates'][1].pop('winner')
        result, _ = self.decision(snapshots=snapshots)
        self.assertFalse(result['applied'])

    def test_budget_and_cache_hits(self):
        with patch.object(app, 'MATE_LOSS_MAX_NODES', 1500000):
            result, search = self.decision()
        self.assertEqual(result['reason'], 'mateLossBudgetExhausted')
        self.assertEqual(search.call_count, 2)
        _, _, snapshots = evidence(self.board)
        key = app.candidate_cache_key(self.board, 500000, 3)
        app.CACHE[key] = snapshots[0]
        with patch.object(app, 'MATE_LOSS_MAX_NODES', 1500000):
            result, _ = self.decision()
        self.assertTrue(result['applied'])

    def test_engine_error_and_cancellation(self):
        for failure in (chess.engine.EngineError('failed'), TimeoutError(), OSError(), ValueError()):
            with patch.object(app, 'candidate_analysis_snapshot', side_effect=failure):
                played, _, _ = evidence(self.board)
                result = app.mate_loss_decision(self.board, 'w', played, {'cp': -100}, {'mate': -10})
                self.assertEqual(result['reason'], 'analysisUnavailable')
                self.assertTrue(result['uncertain'])
        _, _, snapshots = evidence(self.board)
        for at in range(3):
            stages = snapshots[:at] + [{'completed': False, 'reason': 'stale'}]
            with patch.object(app, 'candidate_analysis_snapshot', side_effect=stages) as search:
                result = app.classify({'cp': -100}, {'mate': -10}, 'g1h3', 'w', self.board)
            self.assertEqual(result, {'stale': True})
            self.assertEqual(search.call_count, at + 1)

    def test_terminal_and_claimable_draws_do_not_search(self):
        boards = [chess.Board('7k/8/8/8/8/8/8/K7 w - - 0 1'),
                  chess.Board('7k/8/8/8/8/8/R7/K7 w - - 100 1'),
                  chess.Board('7k/8/8/8/8/8/R7/K7 w - - 99 1')]
        repetition = chess.Board()
        for move in ['g1f3', 'g8f6', 'f3g1', 'f6g8'] * 2:
            repetition.push_uci(move)
        boards.append(repetition)
        for board in boards:
            result, search = self.decision(board=board)
            self.assertEqual(result['reason'], 'terminalPosition')
            search.assert_not_called()

    def test_forced_move_book_and_miss_priority(self):
        forced = chess.Board('7k/7Q/5K2/8/8/8/8/8 b - - 0 1')
        self.assertEqual(forced.legal_moves.count(), 1)
        with patch.object(app, 'candidate_analysis_snapshot', side_effect=AssertionError('search')):
            result = app.classify({'cp': 100}, {'mate': 10}, 'h8h7', 'b', forced)
            self.assertEqual(result['mateLossDecision']['reason'], 'forced')
            result = app.classify({}, {}, 'e2e4', 'w', self.board, opening={'eco': 'B00'})
            self.assertEqual(result['label'], 'Book')
            result = app.classify({'mate': 2}, {'mate': -10}, 'e2e4', 'w', self.board)
            self.assertEqual(result['label'], 'Miss')
            with patch.object(app, 'miss_opportunity', return_value=(True, .3)):
                result = app.classify({'cp': 0}, {'mate': -10}, 'e2e4', 'w', self.board)
            self.assertEqual(result['label'], 'Miss')

    def test_wdl_and_root_best_cannot_improve_badge_ep_fields_unchanged(self):
        played, _, snapshots = evidence(self.board)
        before = {'cp': -1000, 'best': played, 'searchMeta': {'wdl': [0, 0, 1000]}}
        after = {'mate': -8, 'searchMeta': {'wdl': [0, 0, 1000]}}
        with patch.object(app, 'candidate_analysis_snapshot', side_effect=snapshots), \
                patch.object(app, 'brilliant_decision', side_effect=AssertionError('brilliant')), \
                patch.object(app, 'great_decision', side_effect=AssertionError('great')):
            result = app.classify(before, after, played, 'w', self.board)
        self.assertEqual(app.wdl_expected_points(before, 'w'), 0)
        self.assertEqual(result['label'], 'Blunder')
        self.assertEqual(result['epLoss'], round(app.expected_points(before, 'w'), 6))
        self.assertAlmostEqual(result['mateLossDecision']['loss'], .2166666667)
        distances = app._threshold_distances(result)['mateLoss']
        self.assertAlmostEqual(distances['0.2'], .0166666667)
        # A real root-best consistency veto still leaves the new loss intact.
        before['cp'] = -100
        with patch.object(app, 'candidate_analysis_snapshot', side_effect=snapshots):
            result = app.classify(before, after, played, 'w', self.board)
        self.assertTrue(result['consistencyWarning'])
        self.assertEqual(result['epLoss'], 0)
        self.assertEqual(result['label'], 'Blunder')

    def test_failure_preserves_existing_classification(self):
        with patch.object(app, 'mate_loss_decision', return_value=app.mate_loss_diagnostic('disabled')):
            old = app.classify({'cp': -1000}, {'mate': -10}, 'g1h3', 'w', self.board)
        with patch.object(app, 'candidate_analysis_snapshot', return_value={'completed': False}):
            new = app.classify({'cp': -1000}, {'mate': -10}, 'g1h3', 'w', self.board)
        self.assertEqual(old['label'], new['label'])
        self.assertTrue(new['mateLossDecision']['uncertain'])

    def test_single_and_game_path_preserve_raw_features(self):
        played, _, snapshots = evidence(self.board)
        after_board = self.board.copy()
        after_board.push_uci(played)
        before, after = {'cp': -300}, {'mate': -8}
        raw = app.move_features(self.board, chess.Move.from_uci(played))
        saved = copy.deepcopy(raw)
        app._cache_store(self.board.fen(), before)
        app._cache_store(after_board.fen(), after)
        record = {'before': self.board, 'after': after_board, 'opening': None,
                  'move': {'uci': played, 'color': 'w'}, 'moveFeatures': raw}
        with patch.object(app, 'candidate_analysis_snapshot', side_effect=snapshots * 2):
            single = app.classify(before, after, played, 'w', self.board)
            game = app._classify_game_records([record], None, app._new_game_profile())[0]
        self.assertEqual(single, game)
        self.assertEqual(raw, saved)
        self.assertNotIn('mateLossDecision', raw)

    def test_history_engine_budget_and_roots_separate_cache(self):
        for move in ('g1f3', 'g8f6', 'f3g1', 'f6g8'):
            self.board.push_uci(move)
        no_history = chess.Board(self.board.fen())
        roots = list(self.board.legal_moves)[:2]
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19'):
            key = app.candidate_cache_key(self.board, 500000, 2, roots)
            keys = [app.candidate_cache_key(no_history, 500000, 2, roots),
                    app.candidate_cache_key(self.board, 1000000, 2, roots),
                    app.candidate_cache_key(self.board, 500000, 2),
                    app.candidate_cache_key(self.board, 500000, 3)]
            self.assertEqual(key, app.candidate_cache_key(self.board, 500000, 2, roots[::-1]))
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19-lite'):
            keys.append(app.candidate_cache_key(self.board, 500000, 2, roots))
        self.assertNotIn(key, keys)


class MateLossEngineContractTests(unittest.TestCase):
    def infos(self, board, count=2, depth=12):
        return [{'depth': depth, 'multipv': i + 1, 'nodes': 500002,
                 'pv': [m], 'score': chess.engine.PovScore(chess.engine.Cp(-300), board.turn)}
                for i, m in enumerate(list(board.legal_moves)[:count])]

    def test_common_completed_depth_ignores_partial_or_bound_iterations(self):
        board = chess.Board()
        complete = self.infos(board)
        for tail in (self.infos(board, 1, 13),
                     [dict(i, upperbound=True) for i in self.infos(board, 2, 13)]):
            result = app._completed_great_snapshot(complete + tail, 2, 500000)
            self.assertTrue(result['completed'])
            self.assertEqual(result['depth'], 12)
        self.assertFalse(app._completed_great_snapshot(self.infos(board, 1), 2, 500000)['completed'])

    def test_profile_counts_actual_calls_cache_and_errors_separately(self):
        class Engine:
            def analyse(_, board, limit, **kwargs):
                return self.infos(board)

        board = chess.Board()
        profile = app._new_game_profile()
        with patch.object(app, 'CACHE', {}), patch.object(app, 'ANALYSIS_ENGINE', Engine()):
            first = app.candidate_analysis_snapshot(board, 500000, 2, profile=profile, purpose='mate-loss')
            warm = app.candidate_analysis_snapshot(board, 500000, 2, profile=profile, purpose='mate-loss')
            self.assertEqual(first, warm)
            self.assertEqual(profile['mateLossCalls'], 1)
            self.assertEqual(profile['mateLossRequestedNodes'], 500000)
            self.assertEqual(profile['mateLossReportedNodes'], 500002)
            self.assertGreater(profile['mateLossMs'], 0)
            self.assertEqual(profile['brilliantRecoveryNodes'], 0)
            self.assertEqual(profile['additionalNodes'], 0)
            with patch.object(app.ANALYSIS_ENGINE, 'analyse', side_effect=chess.engine.EngineError('fail')):
                result = app.candidate_analysis_snapshot(board, 1000000, 2, profile=profile, purpose='mate-loss')
            self.assertEqual(result['reason'], 'analysisUnavailable')
            self.assertEqual(profile['mateLossCalls'], 2)
            self.assertEqual(profile['mateLossRequestedNodes'], 1500000)
            self.assertEqual(profile['mateLossReportedNodes'], 500002)

    def test_cancelled_stream_stops_and_records_work_without_caching(self):
        state = {'current': True, 'stopped': False}
        infos = self.infos(chess.Board())

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def __iter__(self):
                yield infos[0]
                state['current'] = False
                yield infos[1]

            def stop(self):
                state['stopped'] = True

        class Engine:
            def analysis(self, *args, **kwargs):
                return Stream()

        profile = app._new_game_profile()
        with patch.object(app, 'CACHE', {}), patch.object(app, 'ANALYSIS_ENGINE', Engine()), \
                patch.object(app, 'request_is_current', side_effect=lambda *args: state['current']):
            result = app.candidate_analysis_snapshot(chess.Board(), 500000, 2,
                                                     profile=profile, purpose='mate-loss')
            self.assertEqual(result['reason'], 'stale')
            self.assertFalse(app.CACHE)
        self.assertTrue(state['stopped'])
        self.assertEqual(profile['mateLossCalls'], 1)
        self.assertEqual(profile['mateLossRequestedNodes'], 500000)
        self.assertEqual(profile['mateLossReportedNodes'], 500002)


if __name__ == '__main__':
    unittest.main()
