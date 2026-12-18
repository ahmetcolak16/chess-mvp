import threading
import unittest
from unittest.mock import patch

import chess
import chess.engine

import app


def _make_completed_snapshot(board, moves, cps, nodes=500000, depth=14):
    return {
        'completed': True,
        'budgetNodes': nodes,
        'depth': depth,
        'nodesReported': nodes,
        'candidates': [
            {'move': mv, 'cp': cp, 'mate': None, 'winner': None}
            for mv, cp in zip(moves, cps)
        ],
    }


class StockfishCallOptimizationTests(unittest.TestCase):
    def test_great_snapshot_reuses_completed_brilliant_multipv_without_engine_call(self):
        board = chess.Board()
        test_cache = app.BoundedLRUCache(max_entries=32, max_bytes=1024 * 1024)
        snap500k = _make_completed_snapshot(
            board, ['e2e4', 'd2d4', 'g1f3'], [35, 30, 25], nodes=app.BRILLIANT_ANALYSIS_NODES
        )
        key500k = app.candidate_cache_key(board, app.BRILLIANT_ANALYSIS_NODES, 3)
        test_cache[key500k] = snap500k

        class FailIfCalledEngine:
            def analyse(self, *args, **kwargs):
                raise AssertionError('Engine should not be called when 500k MultiPV=3 is cached')

        eng = FailIfCalledEngine()
        profile = {'cacheHits': 0, '_lock': threading.Lock()}
        with patch.object(app, 'CACHE', test_cache), \
                patch.object(app, 'ANALYSIS_ENGINE', eng), \
                patch.object(app, 'ANALYSIS_ENGINES', [eng]), \
                patch.object(app, 'ANALYSIS_ENGINE_LOCKS', [threading.Lock()]):
            s50 = app.great_analysis_snapshot(board, app.GREAT_ANALYSIS_NODES, profile=profile)
            s100 = app.great_analysis_snapshot(board, app.GREAT_VERIFICATION_NODES, profile=profile)

        self.assertTrue(s50['completed'])
        self.assertEqual(s50['budgetNodes'], app.GREAT_ANALYSIS_NODES)
        self.assertEqual(s50['reusedFromNodes'], app.BRILLIANT_ANALYSIS_NODES)
        self.assertTrue(s100['completed'])
        self.assertEqual(s100['budgetNodes'], app.GREAT_VERIFICATION_NODES)
        self.assertEqual(s100['reusedFromNodes'], app.BRILLIANT_ANALYSIS_NODES)
        self.assertEqual(profile['cacheHits'], 2)

    def test_great_snapshot_does_not_reuse_incomplete_or_different_history_snapshot(self):
        board_no_hist = chess.Board()
        board_with_hist = chess.Board()
        for uci in ('g1f3', 'g8f6', 'f3g1', 'f6g8'):
            board_with_hist.push_uci(uci)

        test_cache = app.BoundedLRUCache(max_entries=32, max_bytes=1024 * 1024)
        # Store completed 500k snapshot ONLY for board_no_hist
        snap500k = _make_completed_snapshot(
            board_no_hist, ['e2e4', 'd2d4', 'g1f3'], [35, 30, 25], nodes=app.BRILLIANT_ANALYSIS_NODES
        )
        test_cache[app.candidate_cache_key(board_no_hist, app.BRILLIANT_ANALYSIS_NODES, 3)] = snap500k

        called = {'n': 0}

        class CountingEngine:
            def analyse(self, b, limit, **options):
                called['n'] += 1
                moves = list(b.legal_moves)[:options.get('multipv', 1)]
                return [
                    {'depth': 10, 'multipv': idx + 1, 'nodes': limit.nodes,
                     'score': chess.engine.PovScore(chess.engine.Cp(20 - idx * 5), chess.WHITE),
                     'pv': [mv]}
                    for idx, mv in enumerate(moves)
                ]

        eng = CountingEngine()
        with patch.object(app, 'CACHE', test_cache), \
                patch.object(app, 'ANALYSIS_ENGINE', eng), \
                patch.object(app, 'ANALYSIS_ENGINES', [eng]), \
                patch.object(app, 'ANALYSIS_ENGINE_LOCKS', [threading.Lock()]):
            # Different move_stack must NOT reuse board_no_hist's 500k entry
            snap = app.great_analysis_snapshot(board_with_hist, app.GREAT_ANALYSIS_NODES)
            self.assertTrue(snap['completed'])
            self.assertEqual(called['n'], 1)
            self.assertNotIn('reusedFromNodes', snap)

    def test_recovery_skips_degenerate_self_comparison_search(self):
        # Position where the single recapture 'f1a6' IS the #1 best move in `free`
        board = chess.Board('4k3/8/r7/8/8/8/8/4KB2 w - - 0 1')
        capture = chess.Move.from_uci('f1a6')
        free_snap = _make_completed_snapshot(board, ['f1a6', 'e1d2', 'e1f2'], [500, 0, -10])
        calls = []

        def fake_cand(b, nodes, count, **kwargs):
            calls.append((count, kwargs.get('root_moves')))
            return free_snap

        recovery = app.RecoveryAnalysis()
        with patch.object(app, 'CACHE', {}), \
                patch.object(app, 'candidate_analysis_snapshot', side_effect=fake_cand):
            excluded = recovery.excluded(board, [capture])

        self.assertEqual(excluded, set())
        self.assertEqual(len(calls), 1)  # Only `free` ran; degenerate comparison skipped
        self.assertTrue(recovery.checks[0]['analyses'][1].get('reusedFromUnrestricted'))

    def test_completed_great_snapshot_falls_back_when_highest_depth_has_duplicate_move(self):
        updates = [
            # Depth 12: valid distinct moves
            {'depth': 12, 'multipv': 1, 'nodes': 400000,
             'score': chess.engine.PovScore(chess.engine.Cp(30), chess.WHITE),
             'pv': [chess.Move.from_uci('e2e4')]},
            {'depth': 12, 'multipv': 2, 'nodes': 400000,
             'score': chess.engine.PovScore(chess.engine.Cp(25), chess.WHITE),
             'pv': [chess.Move.from_uci('d2d4')]},
            {'depth': 12, 'multipv': 3, 'nodes': 400000,
             'score': chess.engine.PovScore(chess.engine.Cp(20), chess.WHITE),
             'pv': [chess.Move.from_uci('g1f3')]},
            # Depth 13: Stockfish MultiPV quirk emitted duplicate move 'd2d4'
            {'depth': 13, 'multipv': 1, 'nodes': 500000,
             'score': chess.engine.PovScore(chess.engine.Cp(32), chess.WHITE),
             'pv': [chess.Move.from_uci('e2e4')]},
            {'depth': 13, 'multipv': 2, 'nodes': 500000,
             'score': chess.engine.PovScore(chess.engine.Cp(26), chess.WHITE),
             'pv': [chess.Move.from_uci('d2d4')]},
            {'depth': 13, 'multipv': 3, 'nodes': 500000,
             'score': chess.engine.PovScore(chess.engine.Cp(26), chess.WHITE),
             'pv': [chess.Move.from_uci('d2d4')]},
        ]
        snap = app._completed_great_snapshot(updates, 3, 500000)
        self.assertTrue(snap['completed'])
        self.assertEqual(snap['depth'], 12)
        self.assertEqual([c['move'] for c in snap['candidates']], ['e2e4', 'd2d4', 'g1f3'])


if __name__ == '__main__':
    unittest.main()
