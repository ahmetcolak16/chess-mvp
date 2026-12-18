import math
import unittest
from unittest.mock import Mock, patch

import chess

import app


def after_capture(fen, previous):
    board = chess.Board(fen)
    assert board.is_valid()
    board.push_uci(previous)
    return board


def bishop_recapture(multiple=False):
    board = chess.Board()
    moves = ('g1f3 g8f6 b1c3 e7e6 e2e3 f8b4 a2a3 b4c3' if multiple else
             'd2d4 g8f6 c2c4 e7e6 b1c3 f8b4 e2e3 b4c3')
    for move in moves.split():
        board.push_uci(move)
    return board


def stable_lookup(board, played, acceptable=True):
    # Deliberately omit other recaptures: their count must come from legal moves.
    alternatives = [move.uci() for move in board.legal_moves
                    if move.to_square != chess.Move.from_uci(played).to_square][:2]
    assert len(alternatives) == 2
    eps = (.80, .30, .20) if acceptable else (.80, .79, .78)
    candidates = [{'move': move, 'cp': (1 if board.turn else -1)
                   * app.CLASSIFICATION['ep_k'] * math.log(ep / (1 - ep)),
                   'mate': None}
                  for move, ep in zip([played, *alternatives], eps)]
    return Mock(side_effect=lambda _board, nodes: {
        'completed': True, 'budgetNodes': nodes, 'depth': 14, 'candidates': candidates})


class RecaptureFilterTests(unittest.TestCase):
    def classify(self, board, played, acceptable=True, *, best=True, after_cp=0):
        before = {'cp': 0, 'mate': None,
                  'best': played if best else next(move.uci() for move in board.legal_moves
                                                   if move.uci() != played)}
        after = {'cp': after_cp, 'mate': None}
        prior = board.copy()
        if prior.move_stack:
            prior.pop()
        mover_cp = app.CLASSIFICATION['ep_k'] * math.log(.30 / .70)
        prior_score = {'cp': mover_cp if board.turn else -mover_cp, 'mate': None}

        def analysis_lookup(position, _multipv):
            return prior_score if position.fen() == prior.fen() else before

        return app.classify(before, after, played, 'w' if board.turn else 'b', board,
                            analysis_lookup=analysis_lookup,
                            great_analysis_lookup=stable_lookup(board, played, acceptable))

    def test_single_safe_bishop_recapture_blocks_stable_great_and_preserves_best(self):
        board = bishop_recapture()
        before_fen, history = board.fen(), list(board.move_stack)
        result = self.classify(board, 'b2c3')
        decision = result['greatDecision']
        self.assertEqual(result['label'], 'Best')
        self.assertTrue(decision['stability']['confirmed'])
        self.assertFalse(decision['awarded'])
        self.assertTrue(decision['directRecapture'])
        self.assertEqual(decision['legalRecaptureCount'], 1)
        self.assertEqual(decision['seeCp'], app.PIECE_VALUE[chess.BISHOP])
        self.assertTrue(decision['recaptureFilterBlocked'])
        self.assertEqual(decision['reason'], 'ordinaryRecapture')
        self.assertEqual((board.fen(), board.move_stack), (before_fen, history))

    def test_filter_falls_back_to_actual_normal_label(self):
        result = self.classify(bishop_recapture(), 'b2c3', best=False, after_cp=-50)
        self.assertEqual(result['label'], 'Inaccuracy')
        self.assertEqual(result['label'], app.normal_ep_label(result['epLoss'], False))

    def test_multiple_legal_recaptures_outside_engine_candidates_do_not_block(self):
        board = bishop_recapture(multiple=True)
        result = self.classify(board, 'b2c3')
        decision = result['greatDecision']
        self.assertNotIn('d2c3', [item['move'] for item in decision['candidates']])
        self.assertEqual(decision['legalRecaptureCount'], 2)
        self.assertFalse(decision['recaptureFilterBlocked'])
        self.assertEqual(result['label'], 'Great')
        failed_group = self.classify(board, 'b2c3', acceptable=False)
        self.assertEqual(failed_group['label'], 'Best')

    def test_pinned_pseudo_legal_recapture_does_not_increase_count(self):
        board = after_capture('3r2k1/8/8/8/1b6/2N5/1P1P4/3K4 b - - 0 1', 'b4c3')
        self.assertIn(chess.Move.from_uci('d2c3'), board.pseudo_legal_moves)
        self.assertNotIn(chess.Move.from_uci('d2c3'), board.legal_moves)
        result = self.classify(board, 'b2c3')
        self.assertEqual(result['greatDecision']['legalRecaptureCount'], 1)
        self.assertTrue(result['greatDecision']['recaptureFilterBlocked'])

    def test_negative_see_unique_recapture_can_still_be_great(self):
        board = after_capture('6k1/8/8/8/1b1p4/2N5/1Q6/6K1 b - - 0 1', 'b4c3')
        result = self.classify(board, 'b2c3')
        self.assertEqual(result['greatDecision']['legalRecaptureCount'], 1)
        self.assertEqual(result['greatDecision']['seeCp'], 330 - 900)
        self.assertFalse(result['greatDecision']['recaptureFilterBlocked'])
        self.assertEqual(result['label'], 'Great')

    def test_zero_see_is_inclusive_and_counts_the_loss_of_recapturing_rook(self):
        board = after_capture('2r3k1/8/8/8/3p4/1RN5/8/6K1 b - - 0 1', 'c8c3')
        result = self.classify(board, 'b3c3')
        self.assertEqual(result['greatDecision']['seeCp'], 0)
        self.assertTrue(result['greatDecision']['recaptureFilterBlocked'])
        self.assertEqual(result['label'], 'Best')

    def test_promotion_and_underpromotions_are_exempt(self):
        board = after_capture('Nr5k/1P6/8/8/8/8/8/6K1 b - - 0 1', 'b8a8')
        for promotion in ('q', 'r', 'b', 'n'):
            with self.subTest(promotion=promotion):
                result = self.classify(board, 'b7a8' + promotion)
                decision = result['greatDecision']
                self.assertTrue(decision['directRecapture'])
                self.assertGreaterEqual(decision['seeCp'], 0)
                self.assertFalse(decision['recaptureFilterBlocked'])
                self.assertEqual(decision['recaptureFilterReason'], 'promotionExempt')
                self.assertEqual(result['label'], 'Great')

    def test_identical_fen_without_history_does_not_imply_recapture(self):
        board = bishop_recapture()
        with_history = self.classify(board, 'b2c3')
        self.assertEqual(with_history['label'], 'Best')
        self.assertEqual(with_history['greatDecision']['qualifiedPaths'],
                         ['opportunity', 'criticalMove'])
        without_history = chess.Board(board.fen())
        result = self.classify(without_history, 'b2c3')
        self.assertEqual(result['label'], 'Great')
        decision = result['greatDecision']
        self.assertEqual(decision['qualifiedPaths'], ['criticalMove'])
        self.assertIsNone(decision['directRecapture'])
        self.assertIsNone(decision['legalRecaptureCount'])
        self.assertIsNone(decision['seeCp'])
        self.assertEqual(decision['recaptureFilterReason'], 'missingHistory')
        self.assertEqual(decision['opportunityGateReason'], 'missingHistory')

    def test_recapture_veto_also_blocks_critical_only_path(self):
        board = bishop_recapture()
        before = {'cp': 0, 'mate': None, 'best': 'b2c3'}
        result = app.classify(before, before, 'b2c3', 'w', board,
                              analysis_lookup=lambda *_: before,
                              great_analysis_lookup=stable_lookup(board, 'b2c3'))
        decision = result['greatDecision']
        self.assertEqual(result['label'], 'Best')
        self.assertEqual(decision['qualifiedPaths'], ['criticalMove'])
        self.assertTrue(decision['criticalMoveGatePassed'])
        self.assertFalse(decision['opportunityGatePassed'])
        self.assertEqual(decision['reason'], 'ordinaryRecapture')

    def test_unfinished_see_is_not_used_to_block(self):
        with patch.object(app, 'SEE_MAX_NODES', 0):
            result = self.classify(bishop_recapture(), 'b2c3')
        decision = result['greatDecision']
        self.assertIsNone(decision['seeCp'])
        self.assertEqual(decision['seeReason'], 'nodeBudgetExceeded')
        self.assertEqual(decision['recaptureFilterReason'], 'seeUnavailable')
        self.assertFalse(decision['recaptureFilterBlocked'])
        self.assertEqual(result['label'], 'Great')

    def test_live_classification_entrypoint_preserves_capture_history(self):
        board = bishop_recapture()
        data = {'start': board.root().fen(),
                'moves': [move.uci() for move in board.move_stack] + ['b2c3']}
        score = {'cp': 0, 'mate': None, 'best': 'b2c3'}
        lookup = stable_lookup(board, 'b2c3')
        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, 'analyse', return_value=score), \
                patch.object(app, 'great_analysis_snapshot',
                             side_effect=lambda position, nodes, **_: lookup(position, nodes)):
            result = app.classify_last_move(data)
        self.assertEqual(result['label'], 'Best')
        self.assertTrue(result['greatDecision']['recaptureFilterBlocked'])

    def test_corrupted_history_does_not_activate_filter(self):
        board = bishop_recapture()
        board.halfmove_clock += 1
        result = app.ordinary_recapture_filter(board, chess.Move.from_uci('b2c3'))
        self.assertIsNone(result['directRecapture'])
        self.assertFalse(result['recaptureFilterBlocked'])
        self.assertEqual(result['recaptureFilterReason'], 'unreliableHistory')

    def test_quiet_reply_to_capture_is_not_a_direct_recapture(self):
        board = bishop_recapture()
        decision = app.ordinary_recapture_filter(board, chess.Move.from_uci('a2a3'))
        self.assertFalse(decision['directRecapture'])
        self.assertFalse(decision['recaptureFilterBlocked'])

    def test_en_passant_recapture_targets_the_capturer_landing_square(self):
        board = after_capture('6k1/8/8/3pP3/8/8/6K1/3r4 w - d6 0 2', 'e5d6')
        prior = board.copy()
        previous = prior.pop()
        self.assertEqual(app.capture_square(prior, previous), chess.D5)
        self.assertEqual(previous.to_square, chess.D6)
        result = self.classify(board, 'd1d6')
        self.assertTrue(result['greatDecision']['directRecapture'])
        self.assertEqual(result['greatDecision']['legalRecaptureCount'], 1)
        self.assertEqual(result['greatDecision']['seeCp'], 100)
        self.assertTrue(result['greatDecision']['recaptureFilterBlocked'])

    def test_en_passant_after_double_push_is_not_a_recapture(self):
        board = after_capture('6k1/3p4/8/4P3/8/8/6K1/8 b - - 0 1', 'd7d5')
        result = self.classify(board, 'e5d6')
        self.assertEqual(result['label'], 'Great')
        decision = result['greatDecision']
        self.assertFalse(decision['directRecapture'])
        self.assertEqual(decision['recaptureFilterReason'], 'previousNotCapture')

    def test_higher_priority_badges_survive_recapture_veto(self):
        board = bishop_recapture()
        with patch.object(app, 'missed_mate_opportunity', return_value=True):
            result = self.classify(board, 'b2c3')
        self.assertEqual(result['label'], 'Miss')
        self.assertTrue(result['greatDecision']['recaptureFilterBlocked'])
        before = {'cp': 100, 'mate': None, 'best': 'b2c3', 'second': 'a2a3',
                  'secondCp': -100, 'secondMate': None}
        with patch.object(app, 'move_features', return_value={
                'forced': False, 'sacrifice': True,
                'sacrificeEvidence': {'qualified': True}}), \
                patch.object(app, 'brilliant_decision', return_value={
                    'awarded': True, 'reason': 'verifiedSacrifice'}):
            result = app.classify(before, before, 'b2c3', 'w', board,
                                  analysis_lookup=lambda *_: before)
        self.assertEqual(result['label'], 'Brilliant')
        self.assertTrue(result['greatDecision']['recaptureFilterBlocked'])
        result = app.classify({}, {}, 'b2c3', 'w', board, opening={'eco': 'E00'})
        self.assertEqual(result['label'], 'Book')


class StaticExchangeTests(unittest.TestCase):
    def test_multiple_continuations_include_material_recovered_later(self):
        board = chess.Board('3r2k1/8/8/R2p4/8/8/8/3Q2K1 w - - 0 1')
        result = app.static_exchange_evaluation(board, chess.Move.from_uci('d1d5'))
        # Qxd5 Rxd5 Rxd5: pawn - queen + rook, not just the captured pawn.
        self.assertTrue(result['reliable'])
        self.assertEqual(result['value'], 100 - 900 + 500)
        self.assertGreater(result['nodes'], 2)

    def test_pinned_defender_cannot_take_the_capturing_queen(self):
        board = chess.Board('3k4/8/3p4/2p5/8/8/8/2QR2K1 w - - 0 1')
        result = app.static_exchange_evaluation(board, chess.Move.from_uci('c1c5'))
        self.assertTrue(result['reliable'])
        self.assertEqual(result['value'], 100)

    def test_en_passant_removes_off_target_pawn_and_opens_rook_file(self):
        board = chess.Board('6k1/8/8/3pP3/8/8/6K1/3r4 w - d6 0 2')
        result = app.static_exchange_evaluation(board, chess.Move.from_uci('e5d6'))
        self.assertTrue(result['reliable'])
        self.assertEqual(result['value'], 0)  # exd6 e.p. Rxd6

    def test_invalid_capture_has_no_reliable_score(self):
        result = app.static_exchange_evaluation(chess.Board(), chess.Move.from_uci('e2e4'))
        self.assertFalse(result['reliable'])
        self.assertIsNone(result['value'])


if __name__ == '__main__':
    unittest.main()
