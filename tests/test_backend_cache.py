import threading
import time
import unittest
from unittest.mock import patch

import chess
import chess.engine

import app


class BoundedLRUCacheTests(unittest.TestCase):
    def test_lru_eviction_by_max_entries_and_stats(self):
        cache = app.BoundedLRUCache(max_entries=3, max_bytes=1024 * 1024)
        cache['a'] = {'cp': 10}
        cache['b'] = {'cp': 20}
        cache['c'] = {'cp': 30}
        # Touch 'a' so 'b' becomes LRU
        self.assertEqual(cache.get('a'), {'cp': 10})
        cache['d'] = {'cp': 40}

        self.assertIn('a', cache)
        self.assertNotIn('b', cache)
        self.assertIn('c', cache)
        self.assertIn('d', cache)
        stats = cache.stats()
        self.assertEqual(stats['entries'], 3)
        self.assertEqual(stats['evictions'], 1)
        self.assertEqual(stats['hits'], 1)
        self.assertEqual(cache.get('missing'), None)
        self.assertEqual(cache.stats()['misses'], 1)

    def test_eviction_by_max_bytes_and_oversized_rejection(self):
        cache = app.BoundedLRUCache(max_entries=100, max_bytes=2000)
        for i in range(50):
            cache[f'k{i}'] = {'payload': 'x' * 200}
        stats = cache.stats()
        self.assertLessEqual(stats['estimated_bytes'], 2000)
        self.assertGreater(stats['evictions'], 0)

        # Oversized single entry (> max_bytes) is safely skipped
        before_entries = len(cache)
        cache['huge'] = {'payload': 'y' * 5000}
        self.assertNotIn('huge', cache)
        self.assertEqual(cache.stats()['oversized_skips'], 1)
        self.assertLessEqual(len(cache), before_entries)

    def test_long_running_stress_bounds_and_thread_safety(self):
        cache = app.BoundedLRUCache(max_entries=128, max_bytes=256 * 1024)
        errors = []

        def worker(tid):
            try:
                for i in range(400):
                    key = f't{tid}-pos-{i % 180}'
                    cache[key] = {'cp': i, 'pv': ['e2e4', 'e7e5', 'g1f3'], 'tid': tid}
                    _ = cache.get(f't{tid}-pos-{(i - 5) % 180}')
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        stats = cache.stats()
        self.assertLessEqual(stats['entries'], 128)
        self.assertLessEqual(stats['estimated_bytes'], 256 * 1024)
        self.assertGreater(stats['evictions'], 0)
        # Internal byte accounting must stay exact
        self.assertEqual(stats['estimated_bytes'], sum(cache._entry_bytes.values()))


class CacheKeyAndIsolationTests(unittest.TestCase):
    def test_repetition_and_fifty_move_positions_get_distinct_keys(self):
        b1 = chess.Board()
        key_first = app._board_position_key(b1)
        self.assertEqual(key_first, b1.fen())

        # Play Nf3 Nf6 Ng1 Ng8 -> same piece placement, now 2nd occurrence (is_repetition(2) == True)
        b2 = chess.Board()
        for uci in ('g1f3', 'g8f6', 'f3g1', 'f6g8'):
            b2.push_uci(uci)
        self.assertTrue(b2.is_repetition(2))
        key_rep = app._board_position_key(b2)
        self.assertNotEqual(key_first, key_rep)
        self.assertIn('|rep=2|', key_rep)

    def test_single_analysis_key_separates_engine_and_version_and_params(self):
        board = chess.Board()
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19'), \
                patch.object(app, 'STOCKFISH_VERSION', '19'):
            k1 = app._single_analysis_key_prefix(board)
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19-lite'), \
                patch.object(app, 'STOCKFISH_VERSION', '19'):
            k2 = app._single_analysis_key_prefix(board)
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19'), \
                patch.object(app, 'STOCKFISH_VERSION', '18'):
            k3 = app._single_analysis_key_prefix(board)
        self.assertNotEqual(k1, k2)
        self.assertNotEqual(k1, k3)

    def test_analyse_cache_hit_does_not_block_on_engine_lock(self):
        board = chess.Board()
        test_cache = app.BoundedLRUCache(max_entries=32, max_bytes=1024 * 1024)
        with patch.object(app, 'CACHE', test_cache), \
                patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19'):
            prefix = app._single_analysis_key_prefix(board)
            expected = {'cp': 25, 'mate': None, 'best': 'e2e4', 'pv': ['e2e4']}
            test_cache[prefix + '|pv1'] = expected

            # Hold ANALYSIS_ENGINE_LOCK in another thread to prove cache hit doesn't wait on it
            acquired = threading.Event()
            release = threading.Event()

            def holder():
                with app.ANALYSIS_ENGINE_LOCK:
                    acquired.set()
                    release.wait(timeout=5.0)

            t = threading.Thread(target=holder)
            t.start()
            acquired.wait(timeout=2.0)
            try:
                t0 = time.perf_counter()
                res = app.analyse(board, multipv=1)
                elapsed_ms = (time.perf_counter() - t0) * 1000
                self.assertEqual(res, expected)
                self.assertLess(elapsed_ms, 500.0)
            finally:
                release.set()
                t.join()

    def test_incomplete_candidate_snapshot_is_never_cached(self):
        board = chess.Board()
        test_cache = app.BoundedLRUCache(max_entries=32, max_bytes=1024 * 1024)

        class IncompleteEngine:
            def analyse(self, b, limit, **options):
                # Only rank 1 returned for multipv=3 -> incompleteMultiPV
                return [{'depth': 5, 'multipv': 1, 'nodes': 100,
                         'score': chess.engine.PovScore(chess.engine.Cp(20), chess.WHITE),
                         'pv': [chess.Move.from_uci('e2e4')]}]

        eng = IncompleteEngine()
        with patch.object(app, 'CACHE', test_cache), \
                patch.object(app, 'ANALYSIS_ENGINE', eng), \
                patch.object(app, 'ANALYSIS_ENGINES', [eng]), \
                patch.object(app, 'ANALYSIS_ENGINE_LOCKS', [threading.Lock()]):
            snap = app.candidate_analysis_snapshot(board, 50000, 3)
            self.assertFalse(snap.get('completed'))
            self.assertEqual(len(test_cache), 0)

    def test_concurrent_candidate_snapshot_coalesces_inflight_calls(self):
        board = chess.Board()
        test_cache = app.BoundedLRUCache(max_entries=32, max_bytes=1024 * 1024)
        call_count = {'n': 0}
        call_lock = threading.Lock()

        class SlowEngine:
            def analyse(self, b, limit, **options):
                with call_lock:
                    call_count['n'] += 1
                time.sleep(0.12)
                moves = list(b.legal_moves)[:options.get('multipv', 1)]
                return [
                    {'depth': 10, 'multipv': idx + 1, 'nodes': 50000,
                     'score': chess.engine.PovScore(chess.engine.Cp(30 - idx * 10), chess.WHITE),
                     'pv': [mv]}
                    for idx, mv in enumerate(moves)
                ]

        eng1, eng2 = SlowEngine(), SlowEngine()
        results = []
        with patch.object(app, 'CACHE', test_cache), \
                patch.object(app, 'ANALYSIS_ENGINE', eng1), \
                patch.object(app, 'ANALYSIS_ENGINES', [eng1, eng2]), \
                patch.object(app, 'ANALYSIS_ENGINE_LOCKS', [threading.Lock(), threading.Lock()]):
            def run_one():
                results.append(app.candidate_analysis_snapshot(board, 50000, 3))

            t1 = threading.Thread(target=run_one)
            t2 = threading.Thread(target=run_one)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(len(results), 2)
        self.assertTrue(results[0]['completed'])
        self.assertEqual(results[0], results[1])
        self.assertEqual(call_count['n'], 1)


if __name__ == '__main__':
    unittest.main()
