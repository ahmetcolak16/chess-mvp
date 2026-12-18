import math
import unittest
from unittest.mock import Mock, patch

import chess
import chess.engine

import app


MOVES = ('e2e4', 'd2d4', 'c2c4')
BLACK_MOVES = ('e7e5', 'd7d5', 'c7c5')


def ep_score(ep, color):
    mover_cp = app.CLASSIFICATION['ep_k'] * math.log(ep / (1 - ep))
    return {'cp': mover_cp if color == 'w' else -mover_cp, 'mate': None}


def response_board(color='w'):
    board = chess.Board()
    if color == 'w':
        board.turn = chess.BLACK
        board.push_uci('h7h6')
    else:
        board.push_uci('h2h3')
    return board


def snapshot(eps, moves=MOVES, color='w', nodes=50000):
    return {
        'completed': True, 'budgetNodes': nodes, 'depth': 14,
        'candidates': [
            {'move': move, 'cp': (1 if color == 'w' else -1)
             * app.CLASSIFICATION['ep_k'] * math.log(ep / (1 - ep)), 'mate': None}
            for move, ep in zip(moves, eps)
        ],
    }


class GreatGroupTests(unittest.TestCase):
    def setUp(self):
        self.board = response_board()

    def decision(self, first, second=None, played='e2e4', board=None, color='w',
                 opportunity_gain=.20, prior_score=None):
        second = dict(first if second is None else second, budgetNodes=100000)
        lookup = Mock(side_effect=[first, second])
        board = board or (self.board if color == 'w' else response_board('b'))
        current_score = ep_score(.5, color)
        prior_score = prior_score or ep_score(.5 - opportunity_gain, color)
        result = app.great_decision(
            board, color, played, lookup, current_score=current_score,
            prior_score_lookup=lambda _prior: prior_score)
        return result, lookup

    def test_requested_examples_and_second_member(self):
        for eps, accepted, size, gap in (
                ((.912, .876, .545), True, 2, .331),
                ((.369, .307, .286), True, 1, .062),
                ((.800, .780, .770), False, 3, None),
                ((.800, .760, .740), False, 2, .020)):
            with self.subTest(eps=eps):
                result, lookup = self.decision(snapshot(eps))
                self.assertEqual(result['awarded'], accepted)
                self.assertEqual(len(result['group']), size)
                if gap is not None:
                    self.assertAlmostEqual(result['groupGapEp'], gap)
                self.assertEqual(lookup.call_count, 2 if accepted else 1)
        result, _ = self.decision(snapshot((.912, .876, .545)), played='d2d4')
        self.assertTrue(result['awarded'])

    def test_group_order_can_change_but_members_cannot(self):
        first = snapshot((.912, .876, .545))
        reordered = snapshot((.90, .88, .54), ('d2d4', 'e2e4', 'c2c4'))
        result, _ = self.decision(first, reordered)
        self.assertTrue(result['awarded'])
        changed = snapshot((.91, .88, .54), ('e2e4', 'c2c4', 'd2d4'))
        result, _ = self.decision(first, changed)
        self.assertFalse(result['awarded'])
        self.assertEqual(result['stability']['reason'], 'groupChanged')

    def test_gap_must_survive_verification(self):
        result, _ = self.decision(snapshot((.912, .876, .545)),
                                  snapshot((.8, .76, .74)))
        self.assertFalse(result['awarded'])
        self.assertEqual(result['stability']['reason'], 'insufficientGroupGap')

    def test_missing_or_non_increasing_verification_falls_back(self):
        first = snapshot((.912, .876, .545))
        for second in ({'completed': False}, first,
                       dict(first, completed=False, budgetNodes=100000)):
            lookup = Mock(side_effect=[first, second])
            result = app.great_decision(
                self.board, 'w', 'e2e4', lookup,
                current_score=ep_score(.5, 'w'),
                prior_score_lookup=lambda _prior: ep_score(.3, 'w'))
            self.assertFalse(result['awarded'])

    def test_black_scores_are_normalized_and_sorted(self):
        board = response_board('b')
        moves = BLACK_MOVES
        first = snapshot((.369, .307, .286), moves, color='b')
        first['candidates'].reverse()
        result, _ = self.decision(first, played='e7e5', board=board, color='b')
        self.assertTrue(result['awarded'])
        self.assertEqual(result['group'], ['e7e5'])
        self.assertAlmostEqual(result['candidates'][0]['ep'], .369)

    def test_two_legal_moves_need_an_outside_alternative(self):
        board = chess.Board('8/8/8/8/8/2k5/8/K7 w - - 0 1')
        moves = tuple(move.uci() for move in board.legal_moves)
        self.assertEqual(len(moves), 2)
        for eps, accepted in (((.8, .78), False), ((.8, .7), True)):
            with patch.object(app, 'previous_move_position',
                              return_value=(board, 'available')):
                result, _ = self.decision(
                    snapshot(eps, moves), played=moves[0], board=board)
            self.assertEqual(result['awarded'], accepted)

    def test_forced_move_and_played_outside_group_are_rejected(self):
        board = chess.Board('8/8/8/8/8/8/2k5/K7 w - - 0 1')
        self.assertEqual(board.legal_moves.count(), 1)
        result = app.great_group(snapshot((.8,), ('a1a2',)), board, 'w', 'a1a2')
        self.assertEqual(result['reason'], 'forced')
        result, lookup = self.decision(snapshot((.912, .876, .545)), played='c2c4')
        self.assertFalse(result['awarded'])
        self.assertEqual(lookup.call_count, 1)

    def test_inclusive_group_and_gap_boundaries(self):
        result, _ = self.decision(snapshot((.8, .75, .70)), played='d2d4')
        self.assertTrue(result['awarded'])
        self.assertEqual(result['group'], ['e2e4', 'd2d4'])
        result, _ = self.decision(snapshot((.8, .750001, .700002)))
        self.assertFalse(result['awarded'])

    def test_incomplete_duplicate_illegal_and_missing_scores_are_rejected(self):
        good = snapshot((.912, .876, .545))
        for candidates in (good['candidates'][:2],
                           [good['candidates'][0]] * 3,
                           [*good['candidates'][:2], {'move': 'a1a8', 'cp': 0}],
                           [*good['candidates'][:2], {'move': 'c2c4', 'cp': None}],
                           [*good['candidates'][:2], {'move': 'c2c4', 'cp': float('nan')} ]):
            result, lookup = self.decision(dict(good, candidates=candidates))
            self.assertFalse(result['awarded'])
            self.assertEqual(lookup.call_count, 1)

    def test_mates_use_existing_ep_conversion_without_fake_cp(self):
        first = snapshot((.912, .876, .545))
        first['candidates'][0].update(cp=None, mate=3, winner='w')
        result, _ = self.decision(first)
        self.assertTrue(result['awarded'])
        self.assertEqual(result['candidates'][0]['ep'], 1)
        self.assertIsNone(result['candidates'][0]['cp'])
        for candidate in first['candidates']:
            candidate.update(cp=None, mate=-3, winner='b')
        result, _ = self.decision(first)
        self.assertFalse(result['awarded'])

    def test_classify_does_not_gate_great_on_before_after_loss_or_best_move(self):
        first = snapshot((.912, .876, .545))
        before = {'cp': 400, 'mate': None, 'best': 'e2e4'}
        after = {'cp': 300, 'mate': None}
        lookup = Mock(side_effect=[first, dict(first, budgetNodes=100000)])
        prior = ep_score(.70, 'w')
        analysis_lookup = lambda position, _multipv: (
            prior if position.fen() == self.board.root().fen() else before)
        result = app.classify(before, after, 'd2d4', 'w', self.board,
                              analysis_lookup=analysis_lookup,
                              great_analysis_lookup=lookup)
        self.assertGreater(result['rawEpLoss'], .02)
        self.assertGreater(result['afterEp'], .65)
        self.assertEqual(result['label'], 'Great')
        self.assertTrue(result['greatDecision']['stability']['confirmed'])

    def test_opportunity_gate_is_signed_in_both_colors_and_inclusive_at_point_one(self):
        for color, played, moves in (
                ('w', 'e2e4', MOVES), ('b', 'e7e5', BLACK_MOVES)):
            board = response_board(color)
            for gain, passed in ((.10, True), (.099999, False), (-.20, False)):
                with self.subTest(color=color, gain=gain):
                    result, lookup = self.decision(
                        snapshot((.80, .76, .70), moves, color=color),
                        played=played, board=board, color=color,
                        opportunity_gain=gain)
                    self.assertEqual(result['opportunityGatePassed'], passed)
                    self.assertAlmostEqual(result['opportunityEpGain'], gain, places=5)
                    self.assertEqual(result['awarded'], passed)
                    self.assertEqual(result['qualifiedPaths'], ['opportunity'] if passed else [])
                    self.assertEqual(lookup.call_count, 2 if passed else 1)

    def test_missing_history_or_analysis_only_closes_opportunity_path(self):
        first = snapshot((.912, .876, .545))
        corrupted = self.board.copy()
        corrupted.halfmove_clock += 1
        good = ep_score(.5, 'w')
        for board, current, prior, reason in (
                (chess.Board(), good, Mock(return_value=good), 'missingHistory'),
                (corrupted, good, Mock(return_value=good), 'unreliableHistory'),
                (self.board, good, None, 'priorAnalysisUnavailable'),
                (self.board, good, Mock(return_value=None), 'priorAnalysisUnavailable'),
                (self.board, good, Mock(side_effect=chess.engine.EngineError('failed')),
                 'priorAnalysisUnavailable'),
                (self.board, None, Mock(return_value=good), 'currentAnalysisUnavailable')):
            with self.subTest(reason=reason):
                lookup = Mock(side_effect=[first, dict(first, budgetNodes=100000)])
                result = app.great_decision(
                    board, 'w', 'e2e4', lookup, current_score=current,
                    prior_score_lookup=prior)
                self.assertTrue(result['awarded'])
                self.assertEqual(result['opportunityGateReason'], reason)
                self.assertFalse(result['opportunityGatePassed'])
                self.assertEqual(result['qualifiedPaths'], ['criticalMove'])
                self.assertEqual(lookup.call_count, 2)
                if reason in ('missingHistory', 'unreliableHistory', 'currentAnalysisUnavailable'):
                    prior.assert_not_called()

    def test_critical_path_is_signed_color_independent_and_inclusive(self):
        for color, moves in (('w', MOVES), ('b', BLACK_MOVES)):
            for gain in (0, -.20, .099999):
                for eps, played, passes in (
                        ((.80, .70, .60), moves[0], True),
                        ((.80, .700001, .60), moves[0], False),
                        ((.80, .76, .66), moves[1], True),
                        ((.80, .76, .660001), moves[1], False),
                        ((.80, .76, .74), moves[0], False),
                        ((.80, .78, .77), moves[0], False),
                        ((.80, .70, .60), moves[1], False)):
                    with self.subTest(color=color, gain=gain, eps=eps, played=played):
                        result, lookup = self.decision(
                            snapshot(eps, moves, color), color=color,
                            played=played, opportunity_gain=gain)
                        self.assertEqual(result['awarded'], passes)
                        self.assertEqual(result['criticalMoveGatePassed'], passes)
                        self.assertEqual(result['qualifiedPaths'], ['criticalMove'] if passes else [])
                        self.assertFalse(result['opportunityGatePassed'])
                        self.assertEqual(lookup.call_count, 2 if passes else 1)

    def test_each_path_must_survive_both_search_budgets(self):
        strong = snapshot((.8, .76, .60))
        weak = snapshot((.8, .76, .70))
        for first, second, gain, paths in (
                (strong, weak, 0, []),
                (strong, weak, .20, ['opportunity']),
                (weak, strong, .20, ['opportunity']),
                (strong, strong, .20, ['opportunity', 'criticalMove'])):
            with self.subTest(gain=gain, paths=paths):
                result, lookup = self.decision(first, second, opportunity_gain=gain)
                self.assertEqual(result['awarded'], bool(paths))
                self.assertEqual(result['qualifiedPaths'], paths)
                self.assertEqual(result['criticalMoveGatePassed'], 'criticalMove' in paths)
                self.assertTrue(result['stability']['confirmed'])
                self.assertEqual(lookup.call_count, 2)
                self.assertEqual([item['criticalMoveGapPassed'] for item in result['analyses']],
                                 [first is strong, second is strong])

    def test_critical_group_verification_allows_order_and_outside_changes(self):
        first = snapshot((.80, .76, .60))
        for second, passes in (
                (snapshot((.81, .78, .60), ('d2d4', 'e2e4', 'g1f3')), True),
                (snapshot((.81, .78, .60), ('e2e4', 'c2c4', 'd2d4')), False)):
            result, _ = self.decision(first, second, opportunity_gain=0)
            self.assertEqual(result['awarded'], passes)

    def test_invalid_and_forced_positions_skip_both_searches(self):
        lookup = Mock(side_effect=AssertionError('must not search'))
        for fen, move, reason in (
                ('8/8/8/8/8/8/2k5/K7 w - - 0 1', 'a1a2', 'forced'),
                ('8/8/8/8/8/8/P7/K7 w - - 0 1', 'a2a3', 'invalidPosition')):
            result = app.great_decision(chess.Board(fen), 'w', move, lookup)
            self.assertFalse(result['awarded'])
            self.assertEqual(result['reason'], reason)
            self.assertIsNone(result['criticalMoveGatePassed'])
        lookup.assert_not_called()

    def test_critical_path_fails_closed_on_search_error_or_wrong_budget(self):
        first = snapshot((.8, .76, .60))
        for responses in (
                [chess.engine.EngineError('failed')],
                [first, TimeoutError('verification failed')],
                [first, {'completed': False, 'reason': 'stale'}],
                [first, dict(first, budgetNodes=75000)],
                [dict(first, budgetNodes=25000), dict(first, budgetNodes=100000)]):
            lookup = Mock(side_effect=responses)
            result = app.great_decision(chess.Board(), 'w', 'e2e4', lookup)
            self.assertFalse(result['awarded'])
            self.assertEqual(result['qualifiedPaths'], [])

    def test_history_free_classification_promotes_good_only_for_critical_group(self):
        board = chess.Board()
        before = {**ep_score(.50, 'w'), 'best': 'd2d4'}
        after = ep_score(.46, 'w')
        for eps, label in (((.80, .76, .60), 'Great'), ((.80, .76, .70), 'Good')):
            first = snapshot(eps)
            result = app.classify(before, after, 'e2e4', 'w', board,
                                  analysis_lookup=lambda *_: before,
                                  great_analysis_lookup=Mock(side_effect=[
                                      first, dict(first, budgetNodes=100000)]))
            self.assertEqual(result['label'], label)
            self.assertEqual(result['greatDecision']['opportunityGateReason'], 'missingHistory')

    def test_miss_and_great_share_the_prior_position_evaluation(self):
        before = {**ep_score(.82, 'w'), 'best': 'e2e4'}
        after = ep_score(.60, 'w')
        prior = ep_score(.70, 'w')
        prior_fen = self.board.root().fen()
        calls = []

        def analysis_lookup(position, _multipv):
            calls.append(position.fen())
            return prior if position.fen() == prior_fen else before

        candidates = snapshot((.912, .876, .545))
        great_lookup = Mock(side_effect=[candidates,
                                         dict(candidates, budgetNodes=100000)])
        result = app.classify(
            before, after, 'd2d4', 'w', self.board,
            analysis_lookup=analysis_lookup,
            great_analysis_lookup=great_lookup)
        self.assertEqual(result['label'], 'Great')
        self.assertAlmostEqual(result['opportunityGain'], .12, places=5)
        self.assertAlmostEqual(result['greatDecision']['opportunityEpGain'], .12, places=5)
        self.assertEqual(calls.count(prior_fen), 1)

    def test_old_great_conditions_do_not_award_badge_without_stable_group(self):
        before = {'cp': 500, 'mate': None, 'best': 'e2e4',
                  'second': 'd2d4', 'secondCp': -500, 'secondMate': None}
        with patch.object(app, 'analyse', return_value=before):
            result = app.classify(before, before, 'e2e4', 'w', self.board,
                                  great_analysis_lookup=Mock(return_value=snapshot((.8, .78, .77))))
        self.assertEqual(result['label'], 'Best')

    def test_book_miss_brilliant_keep_priority_and_skip_great_search(self):
        lookup = Mock(side_effect=AssertionError('Great should not be searched'))
        before = {'cp': 100, 'mate': None, 'best': 'e2e4',
                  'second': 'd2d4', 'secondCp': -100, 'secondMate': None}
        with patch.object(app, 'analyse', return_value=before):
            book = app.classify({}, {}, 'e2e4', 'w', self.board,
                                opening={'eco': 'A00'}, great_analysis_lookup=lookup)
            self.assertEqual(book['label'], 'Book')
            with patch.object(app, 'missed_mate_opportunity', return_value=True):
                miss = app.classify(before, before, 'e2e4', 'w', self.board,
                                    great_analysis_lookup=lookup)
                self.assertEqual(miss['label'], 'Miss')
            with patch.object(app, 'move_features', return_value={
                    'forced': False, 'sacrifice': True,
                    'sacrificeEvidence': {'qualified': True}}):
                brilliant = app.classify(before, before, 'e2e4', 'w', self.board,
                                         brilliant_analysis_lookup=lambda *_: snapshot((.8, .78, .77)),
                                         great_analysis_lookup=lookup)
                self.assertEqual(brilliant['label'], 'Brilliant')
        lookup.assert_not_called()


def engine_lines(depth=12):
    return [{'score': chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
             'pv': [chess.Move.from_uci(move)], 'multipv': rank,
             'depth': depth, 'nodes': 45000}
            for rank, (move, cp) in enumerate(zip(MOVES, (374, 313, 29)), 1)]


class GreatSearchTests(unittest.TestCase):
    def test_only_complete_same_depth_exact_results_are_used(self):
        complete = engine_lines()
        incomplete_next = engine_lines(13)[:2]
        result = app._completed_great_snapshot(complete + incomplete_next, 3, 50000)
        self.assertEqual(result['depth'], 12)
        self.assertFalse(app._completed_great_snapshot(incomplete_next, 3, 50000)['completed'])
        complete[2]['upperbound'] = True
        self.assertFalse(app._completed_great_snapshot(complete, 3, 50000)['completed'])

    def test_budgeted_multipv_cache_does_not_reuse_pv1_or_pv2(self):
        engine = Mock(spec=['analyse'])
        engine.analyse.return_value = engine_lines()
        board = chess.Board()
        cache = {board.fen() + '|pv2': {'best': 'e2e4'}}
        with patch.object(app, 'ANALYSIS_ENGINE', engine), patch.object(app, 'CACHE', cache):
            first = app.great_analysis_snapshot(board, 50000)
            second = app.great_analysis_snapshot(board, 100000)
            self.assertEqual(app.great_analysis_snapshot(board, 100000), second)
        self.assertTrue(first['completed'])
        self.assertEqual(engine.analyse.call_count, 2)
        self.assertEqual([call.args[1].nodes for call in engine.analyse.call_args_list], [50000, 100000])
        self.assertTrue(all(call.kwargs == {'multipv': 3} for call in engine.analyse.call_args_list))

    def test_failed_verification_does_not_award_great(self):
        engine = Mock(spec=['analyse'])
        engine.analyse.side_effect = [engine_lines(), chess.engine.EngineError('failed')]
        with patch.object(app, 'ANALYSIS_ENGINE', engine), patch.object(app, 'CACHE', {}):
            board = response_board()
            result = app.great_decision(
                board, 'w', 'e2e4', app.great_analysis_snapshot,
                current_score=ep_score(.5, 'w'),
                prior_score_lookup=lambda _prior: ep_score(.3, 'w'))
        self.assertFalse(result['awarded'])

    def test_stale_search_does_not_populate_cache(self):
        engine = Mock(spec=['analyse'])
        engine.analyse.return_value = engine_lines()
        cache = {}
        with patch.object(app, 'ANALYSIS_ENGINE', engine), patch.object(app, 'CACHE', cache), \
                patch.object(app, 'request_is_current', side_effect=[True, True, False]):
            result = app.great_analysis_snapshot(chess.Board(), 50000)
        self.assertFalse(result['completed'])
        self.assertEqual(cache, {})

    def test_mate_zero_winner_is_preserved_in_engine_snapshot(self):
        lines = engine_lines()
        lines[0]['score'] = chess.engine.PovScore(chess.engine.MateGiven, chess.WHITE)
        lines[1]['score'] = chess.engine.PovScore(chess.engine.Mate(0), chess.WHITE)
        result = app._completed_great_snapshot(lines, 3, 50000)
        self.assertEqual(app.expected_points(result['candidates'][0], 'w'), 1)
        self.assertEqual(app.expected_points(result['candidates'][1], 'w'), 0)

    def test_live_stream_cancellation_stops_search_and_clears_registration(self):
        class Stream:
            def __init__(self):
                self.stopped = False

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.stop()

            def stop(self):
                self.stopped = True

            def __iter__(self):
                yield engine_lines()[0]
                app.advance_request('live', 11)
                yield engine_lines()[1]

        stream = Stream()
        engine = Mock(spec=['analysis'])
        engine.analysis.return_value = stream
        with patch.object(app, 'ANALYSIS_ENGINE', engine), patch.object(app, 'CACHE', {}), \
                patch.object(app, 'LATEST_LIVE_ID', 10), \
                patch.object(app, 'ACTIVE_HELPER_ID', None), \
                patch.object(app, 'ACTIVE_HELPER_ANALYSIS', None):
            result = app.great_analysis_snapshot(chess.Board(), 50000, req_id=10)
            self.assertEqual(result['reason'], 'stale')
            self.assertIsNone(app.ACTIVE_HELPER_ANALYSIS)
            self.assertEqual(app.CACHE, {})
        self.assertTrue(stream.stopped)

    def test_full_game_uses_group_verification_and_reuses_cached_evidence(self):
        class Engine:
            def analyse(self, board, limit, *, multipv, root_moves=None):
                if multipv == 3:
                    moves = list(board.legal_moves)
                    played = chess.Move.from_uci('h7h6')
                    if played not in moves:
                        played = moves[0]
                    alternatives = [move for move in moves if move != played][:2]
                    cp_lines = []
                    for rank, (move, ep) in enumerate(
                            zip([played, *alternatives], (.912, .876, .545)), 1):
                        mover_cp = app.CLASSIFICATION['ep_k'] * math.log(ep / (1 - ep))
                        white_cp = mover_cp if board.turn else -mover_cp
                        cp_lines.append({
                            'score': chess.engine.PovScore(
                                chess.engine.Cp(round(white_cp)), chess.WHITE),
                            'pv': [move], 'multipv': rank, 'depth': 14,
                            'nodes': limit.nodes,
                        })
                    return cp_lines
                moves = list(root_moves) if root_moves is not None else list(board.legal_moves)
                chosen = chess.Move.from_uci('h7h6')
                if chosen not in moves:
                    chosen = moves[0]
                cp = (round(app.CLASSIFICATION['ep_k'] * math.log(initial_ep / (1 - initial_ep)))
                      if board.turn == chess.WHITE and board.fullmove_number == 1
                      else 0)
                return [{'score': chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                         'pv': [chosen], 'depth': 14, 'nodes': limit.nodes}]

        for initial_ep, paths in ((.70, ['opportunity', 'criticalMove']),
                                  (.50, ['criticalMove'])):
            with self.subTest(paths=paths):
                engine = Engine()
                with patch.object(app, 'ANALYSIS_ENGINE', engine), \
                        patch.object(app, 'ANALYSIS_ENGINES', [engine]), \
                        patch.object(app, 'ANALYSIS_ENGINE_LOCKS', [app.ANALYSIS_ENGINE_LOCK]), \
                        patch.object(app, 'CACHE', {}), \
                        patch.object(app, 'opening_for_move', return_value=None), \
                        patch.object(app, 'RELIABILITY_LOG_PATH', None):
                    first = app.analyse_full_game('1. h3 h6 *', reliability_mode='baseline')
                    second = app.analyse_full_game('1. h3 h6 *', reliability_mode='baseline')
                    board = chess.Board()
                    board.push_uci('h2h3')
                    after = board.copy()
                    after.push_uci('h7h6')
                    single = app.classify(
                        app._full_game_cached_analysis(board),
                        app._full_game_cached_analysis(after), 'h7h6', 'b', board,
                        analysis_lookup=app._full_game_cached_analysis)
                decision = first['labels'][1]['greatDecision']
                self.assertEqual(first['labels'][1]['label'], 'Great')
                self.assertEqual(single['label'], 'Great')
                self.assertEqual(single['greatDecision'], decision)
                self.assertEqual(decision['qualifiedPaths'], paths)
                self.assertTrue(decision['stability']['confirmed'])
                self.assertAlmostEqual(decision['opportunityEpGain'], initial_ep - .50, places=2)
                calls = [call for call in first['profile']['callDurationsMs']
                         if call['phase'].startswith('great-')]
                # First ply is now searched; being outside the group skips verification.
                self.assertEqual([call['nodesLimit'] for call in calls], [50000, 50000, 100000])
                self.assertEqual(first['profile']['greatSearchNodes'], 100000)
                self.assertEqual(first['profile']['greatVerificationNodes'], 100000)
                self.assertEqual(second['profile']['engineCalls'], 0)
                self.assertEqual(first['labels'], second['labels'])


if __name__ == '__main__':
    unittest.main()
