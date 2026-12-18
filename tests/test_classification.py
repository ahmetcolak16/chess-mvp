import unittest
from unittest.mock import patch

import chess

import app


class MateMissTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.move = chess.Move.from_uci('e2e4')

    def missed(self, before_mate, after_mate, *, loss=0.0, best=False,
               color='w', board=None, move=None):
        before = {'mate': before_mate}
        after = {'mate': after_mate, 'cp': 0 if after_mate is None else None}
        return app.missed_mate_opportunity(
            board or self.board, move or self.move, color, before, after, loss, best)

    def test_m1_requires_checkmate_regardless_of_later_evaluation(self):
        self.assertTrue(self.missed(1, 9))
        self.assertTrue(self.missed(1, None))
        self.assertTrue(self.missed(1, None, best=True))

        board = chess.Board('rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2')
        move = chess.Move.from_uci('d8h4')
        self.assertIn(move, board.legal_moves)
        self.assertTrue(board.gives_check(move))
        after = board.copy(stack=False)
        after.push(move)
        self.assertTrue(after.is_checkmate())
        self.assertFalse(self.missed(-1, 8, color='b', board=board, move=move))

        white_board = chess.Board('7k/5Q2/6K1/8/8/8/8/8 w - - 0 1')
        white_mate = chess.Move.from_uci('f7g7')
        self.assertIn(white_mate, white_board.legal_moves)
        self.assertFalse(self.missed(1, -8, color='w', board=white_board,
                                     move=white_mate))

    def test_m1_from_fen_with_empty_move_stack_is_still_a_miss(self):
        board = chess.Board('rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2')
        self.assertEqual(len(board.move_stack), 0)
        move = chess.Move.from_uci('b8c6')
        self.assertTrue(self.missed(-1, -9, color='b', board=board, move=move))

    def test_m2_m3_continuing_mate_is_never_a_miss_and_classified_by_distance(self):
        for start in (2, 3):
            # Scheduled progression (e.g. M3 -> M2, M2 -> M1): delay = 0 -> Best
            target_fastest = start - 1
            self.assertFalse(self.missed(start, target_fastest))
            res = app.evaluate_mate_move(self.board, self.move, 'w', {'mate': start}, {'mate': target_fastest}, False)
            self.assertEqual(res['label'], 'Best')

            # Remaining at same mate distance (e.g. M3 -> M3): delay = 1 -> Excellent
            self.assertFalse(self.missed(start, start, best=False))
            res = app.evaluate_mate_move(self.board, self.move, 'w', {'mate': start}, {'mate': start}, False)
            self.assertEqual(res['label'], 'Excellent')

            # Extended by 2 moves (e.g. M3 -> M4, M2 -> M3): delay = 2 -> Excellent
            self.assertFalse(self.missed(start, start + 1, best=False))
            res = app.evaluate_mate_move(self.board, self.move, 'w', {'mate': start}, {'mate': start + 1}, False)
            self.assertEqual(res['label'], 'Excellent')

            # Extended by 3+ moves (e.g. M3 -> M5, M2 -> M4): delay >= 3 -> Good
            for extra in (2, 3):
                self.assertFalse(self.missed(start, start + extra, best=False))
                res = app.evaluate_mate_move(self.board, self.move, 'w', {'mate': start}, {'mate': start + extra}, False)
                self.assertEqual(res['label'], 'Good')

    def test_m2_m3_lost_mate_is_always_a_miss(self):
        for start in (2, 3):
            self.assertTrue(self.missed(start, None, loss=0.0, best=False))
            self.assertTrue(self.missed(start, None, loss=0.0, best=True))
            self.assertTrue(self.missed(start, -start, loss=0.0, best=True))

    def test_m4_plus_continuing_mate_is_not_a_special_miss(self):
        self.assertFalse(self.missed(4, 30, loss=0.5))

    def test_m4_plus_lost_mate_crushing_boundary(self):
        # When mate is lost but position is still crushingly winning (after_ep >= 0.85): not a miss!
        crushing_after = {'mate': None, 'cp': 1200}
        self.assertFalse(app.missed_mate_opportunity(self.board, self.move, 'w', {'mate': 8}, crushing_after))

        # When mate is lost and advantage collapsed (cp: 0, after_ep = 0.50): it is a miss!
        equal_after = {'mate': None, 'cp': 0}
        self.assertTrue(app.missed_mate_opportunity(self.board, self.move, 'w', {'mate': 8}, equal_after))

    def test_m4_plus_examples_and_root_best_protection(self):
        self.assertTrue(self.missed(4, None, loss=0.01))
        self.assertTrue(self.missed(6, None, loss=0.02))
        self.assertTrue(self.missed(8, None, loss=0.03))
        self.assertFalse(self.missed(4, None, loss=0.50, best=True))

    def test_negative_mate_scores_are_from_black_perspective(self):
        self.assertEqual(app.mate_distance_for_color({'mate': 3}, 'w'), 3)
        self.assertIsNone(app.mate_distance_for_color({'mate': 3}, 'b'))
        self.assertEqual(app.mate_distance_for_color({'mate': -3}, 'b'), 3)
        self.assertIsNone(app.mate_distance_for_color({'mate': -3}, 'w'))
        self.assertEqual(app.expected_points({'mate': 3}, 'w'), 1.0)
        self.assertEqual(app.expected_points({'mate': 3}, 'b'), 0.0)
        self.assertEqual(app.expected_points({'mate': -3}, 'w'), 0.0)
        self.assertEqual(app.expected_points({'mate': -3}, 'b'), 1.0)
        self.assertTrue(self.missed(-3, None, color='b'))
        self.assertFalse(self.missed(-3, None, color='w'))

    def test_opponent_mate_is_not_mistaken_for_a_continuing_mate(self):
        self.assertTrue(self.missed(4, -4, loss=1.0, color='w'))
        self.assertTrue(self.missed(-4, 4, loss=1.0, color='b'))


class ClassificationPrecedenceTests(unittest.TestCase):
    def test_precedence_is_deterministic(self):
        select = app.select_classification_label
        self.assertEqual(select('Blunder', opening={'eco': 'A00'}, is_miss=True,
                                brilliant=True, great=True), 'Book')
        self.assertEqual(select('Best', is_miss=True, brilliant=True), 'Miss')
        self.assertEqual(select('Best', is_miss=True, great=True), 'Miss')
        self.assertEqual(select('Good', brilliant=True, great=True), 'Brilliant')
        self.assertEqual(select('Inaccuracy'), 'Inaccuracy')

    def test_classify_marks_m1_miss_from_fen_without_history(self):
        board = chess.Board('rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2')
        before = {'mate': -1, 'cp': None, 'best': 'd8h4'}
        after = {'mate': -9, 'cp': None, 'best': 'a2a3'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'b8c6', 'b', board)
        self.assertEqual(result['label'], 'Miss')

    def test_mate_miss_short_circuits_generic_opportunity_search(self):
        board = chess.Board('rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2')
        before = {'mate': -1, 'cp': None, 'best': 'd8h4'}
        after = {'mate': None, 'cp': -500, 'best': 'a2a3'}
        with patch.object(app, 'analyse', return_value={'stale': True}), \
                patch.object(app, 'miss_opportunity', wraps=app.miss_opportunity) as generic:
            result = app.classify(before, after, 'b8c6', 'b', board)
        self.assertEqual(result['label'], 'Miss')
        generic.assert_not_called()

    def test_m4_root_best_cannot_become_miss_after_mate_disappears(self):
        board = chess.Board()
        before = {'mate': 4, 'cp': None, 'best': 'e2e4'}
        after = {'mate': None, 'cp': 0, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', board)
        self.assertEqual(result['label'], 'Best')
        self.assertTrue(result['consistencyWarning'])

    def test_m2_root_best_is_still_miss_when_mate_is_fully_lost(self):
        board = chess.Board()
        before = {'mate': 2, 'cp': None, 'best': 'e2e4'}
        after = {'mate': None, 'cp': 500, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', board)
        self.assertEqual(result['label'], 'Miss')

    def test_book_return_shape_and_label_are_preserved(self):
        result = app.classify({}, {}, 'e2e4', 'w', chess.Board(),
                              opening={'eco': 'B00', 'name': 'Test'})
        self.assertEqual(result, {
            'label': 'Book', 'loss': 0, 'mateTransition': False,
            'opening': {'eco': 'B00', 'name': 'Test'},
            'forced': False, 'sacrifice': False,
            'mateLossDecision': app.mate_loss_diagnostic('book'),
        })

    def test_non_book_response_schema_is_preserved(self):
        board = chess.Board()
        before = {'mate': None, 'cp': 20, 'best': 'e2e4'}
        after = {'mate': None, 'cp': 20, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', board)
        self.assertEqual(set(result), {
            'label', 'loss', 'epLoss', 'rawEpLoss', 'signedEpLoss',
            'beforeEp', 'afterEp',
            'secondGapEp', 'greatDecision', 'brilliantDecision', 'opportunityGain', 'consistencyWarning',
            'mateTransition', 'opening', 'forced', 'sacrifice', 'mateLossDecision',
        })

    def test_generic_miss_logic_still_works_without_a_mate(self):
        board = chess.Board()
        board.push_uci('e2e4')
        with patch.object(app, 'analyse', return_value={'cp': 0, 'mate': None}):
            is_miss, gain = app.miss_opportunity(
                board, 'b', {'cp': -352, 'mate': None}, {'cp': 0, 'mate': None},
                0.9, 0.5, 0.4, False)
        self.assertTrue(is_miss)
        self.assertAlmostEqual(gain, 0.4)

    def test_signed_ep_loss_preserves_negative_search_disagreement(self):
        board = chess.Board()
        before = {'mate': None, 'cp': 0, 'best': 'd2d4'}
        after = {'mate': None, 'cp': 100, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', board)
        self.assertLess(result['signedEpLoss'], 0)
        self.assertEqual(result['rawEpLoss'], 0)


class NewMateModelFlowchartTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()

    def test_m1_played_without_mate_is_miss(self):
        before = {'mate': 1, 'cp': None, 'best': 'e2e4'}
        after = {'mate': 5, 'cp': None, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertEqual(result['label'], 'Miss')

    def test_m3_remaining_at_m3_is_extended_by_one_and_gives_excellent(self):
        # M3 position where move keeps it at M3 (delays by 1 move): Excellent! (e.g. h4)
        before = {'mate': 3, 'cp': None, 'best': 'd2d4'}
        after = {'mate': 3, 'cp': None, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertEqual(result['label'], 'Excellent')

    def test_m3_extended_by_two_moves_to_m4_is_excellent(self):
        # M3 position where move delays mate by 2 (after becomes M4): Excellent!
        before = {'mate': 3, 'cp': None, 'best': 'd2d4'}
        after = {'mate': 4, 'cp': None, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertEqual(result['label'], 'Excellent')

    def test_m3_extended_by_three_moves_to_m5_is_good(self):
        # M3 position where move delays mate by 3 (after becomes M5): Good!
        before = {'mate': 3, 'cp': None, 'best': 'd2d4'}
        after = {'mate': 5, 'cp': None, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertEqual(result['label'], 'Good')

    def test_m3_shortened_to_m2_is_best(self):
        # M3 position where move reduces to M2 (on schedule, delay = 0): Best!
        before = {'mate': 3, 'cp': None, 'best': 'd2d4'}
        after = {'mate': 2, 'cp': None, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertEqual(result['label'], 'Best')

    def test_m4_plus_lost_mate_with_crushing_advantage_is_not_miss(self):
        # M5, player takes queen and is +1200 cp (after_ep = 0.9994 >= 0.85): not a miss!
        before = {'mate': 5, 'cp': None, 'best': 'd2d4'}
        after = {'mate': None, 'cp': 1200, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertNotEqual(result['label'], 'Miss')

    def test_m4_plus_lost_mate_with_collapsed_advantage_is_miss(self):
        # M5, player blunders into equal endgame (+20 cp, after_ep = 0.53 < 0.85): Miss!
        before = {'mate': 5, 'cp': None, 'best': 'd2d4'}
        after = {'mate': None, 'cp': 20, 'best': 'e7e5'}
        with patch.object(app, 'analyse', return_value={'stale': True}):
            result = app.classify(before, after, 'e2e4', 'w', self.board)
        self.assertEqual(result['label'], 'Miss')


if __name__ == '__main__':
    unittest.main()
