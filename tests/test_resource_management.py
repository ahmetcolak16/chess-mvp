import threading
import time
import unittest
from unittest.mock import patch

import app


class FakeEngine:
    def __init__(self, label, events):
        self.label = label
        self.events = events
        self.quit_calls = 0

    def quit(self):
        self.quit_calls += 1
        self.events.append(('quit', self.label))


class EngineResourceManagementTests(unittest.TestCase):
    def setUp(self):
        self.saved = {
            'ANALYSIS_ENGINE': app.ANALYSIS_ENGINE,
            'ANALYSIS_ENGINES': list(app.ANALYSIS_ENGINES),
            'ANALYSIS_ENGINE_LOCKS': list(app.ANALYSIS_ENGINE_LOCKS),
            'LIVE_ENGINE': app.LIVE_ENGINE,
            'ACTIVE_ENGINE_ID': app.ACTIVE_ENGINE_ID,
            'CACHE': app.CACHE,
            'ANALYSIS_POOL_IDLE_SEC': app.ANALYSIS_POOL_IDLE_SEC,
        }
        app._cancel_analysis_pool_idle_timer()
        app.ANALYSIS_ENGINE = None
        app.ANALYSIS_ENGINES = []
        app.ANALYSIS_ENGINE_LOCKS = []
        app.LIVE_ENGINE = None
        app.ACTIVE_ENGINE_ID = None
        app.CACHE = app.BoundedLRUCache(max_entries=64, max_bytes=1024 * 1024)

    def tearDown(self):
        app._cancel_analysis_pool_idle_timer()
        app.ANALYSIS_ENGINE = self.saved['ANALYSIS_ENGINE']
        app.ANALYSIS_ENGINES = self.saved['ANALYSIS_ENGINES']
        app.ANALYSIS_ENGINE_LOCKS = self.saved['ANALYSIS_ENGINE_LOCKS']
        app.LIVE_ENGINE = self.saved['LIVE_ENGINE']
        app.ACTIVE_ENGINE_ID = self.saved['ACTIVE_ENGINE_ID']
        app.CACHE = self.saved['CACHE']
        app.ANALYSIS_POOL_IDLE_SEC = self.saved['ANALYSIS_POOL_IDLE_SEC']

    def test_connect_starts_only_live_engine_lazily(self):
        events = []

        def fake_create(engine_id, config=None):
            events.append(('create', engine_id))
            return FakeEngine(f'{engine_id}-{len(events)}', events)

        with patch.object(app, 'engine_available', return_value=(True, None)), \
                patch.object(app, 'create_engine', side_effect=fake_create):
            info = app.connect('stockfish-19')

        self.assertTrue(info['lazyAnalysisPool'])
        self.assertEqual(len([e for e in events if e[0] == 'create']), 1)
        self.assertIsNotNone(app.LIVE_ENGINE)
        self.assertEqual(app.ANALYSIS_ENGINES, [])
        self.assertIsNone(app.ANALYSIS_ENGINE)

    def test_engine_switch_quits_old_engines_before_creating_new(self):
        events = []
        old_a = FakeEngine('old-a', events)
        old_live = FakeEngine('old-live', events)
        app.ANALYSIS_ENGINES = [old_a]
        app.ANALYSIS_ENGINE = old_a
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.LIVE_ENGINE = old_live
        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.CACHE['stale-key'] = {'cp': 10}

        def fake_create(engine_id, config=None):
            events.append(('create', engine_id))
            return FakeEngine(f'new-{engine_id}', events)

        with patch.object(app, 'engine_available', return_value=(True, None)), \
                patch.object(app, 'create_engine', side_effect=fake_create):
            app.connect('stockfish-19-lite')

        # All old engines MUST quit before the new engine is created (no 2x overlap peak)
        quit_indices = [i for i, e in enumerate(events) if e[0] == 'quit']
        create_indices = [i for i, e in enumerate(events) if e[0] == 'create']
        self.assertEqual(len(quit_indices), 2)
        self.assertEqual(len(create_indices), 1)
        self.assertLess(max(quit_indices), min(create_indices))
        self.assertEqual(len(app.CACHE), 0)
        self.assertEqual(app.ACTIVE_ENGINE_ID, 'stockfish-19-lite')

    def test_lazy_pool_spawns_on_demand_and_releases_when_idle(self):
        events = []

        def fake_create(engine_id, config=None):
            events.append(('create', engine_id))
            return FakeEngine(f'w-{len(events)}', events)

        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.ANALYSIS_POOL_IDLE_SEC = 0.05
        with patch.object(app, 'create_engine', side_effect=fake_create):
            w1 = app._ensure_analysis_pool(min_workers=1)
            self.assertEqual(len(w1), 1)
            w3 = app._ensure_analysis_pool(min_workers=3)
            self.assertEqual(len(w3), 3)
            self.assertEqual(len(app.ANALYSIS_ENGINES), 3)

        app._schedule_analysis_pool_idle_shutdown()
        time.sleep(0.25)
        self.assertEqual(app.ANALYSIS_ENGINES, [])
        self.assertIsNone(app.ANALYSIS_ENGINE)
        self.assertEqual(len([e for e in events if e[0] == 'quit']), 3)

    def test_disconnect_engines_cleans_all_state_and_cache(self):
        events = []
        a1 = FakeEngine('a1', events)
        live = FakeEngine('live', events)
        app.ANALYSIS_ENGINES = [a1]
        app.ANALYSIS_ENGINE = a1
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.LIVE_ENGINE = live
        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.CACHE['k'] = {'cp': 0}

        app.disconnect_engines()
        self.assertEqual(app.ANALYSIS_ENGINES, [])
        self.assertIsNone(app.ANALYSIS_ENGINE)
        self.assertIsNone(app.LIVE_ENGINE)
        self.assertIsNone(app.ACTIVE_ENGINE_ID)
        self.assertEqual(len(app.CACHE), 0)
        self.assertEqual(a1.quit_calls, 1)
        self.assertEqual(live.quit_calls, 1)

    def test_idle_timer_does_not_release_pool_while_analysis_active(self):
        events = []
        a1 = FakeEngine('a1', events)
        app.ANALYSIS_ENGINES = [a1]
        app.ANALYSIS_ENGINE = a1
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.ANALYSIS_POOL_IDLE_SEC = 0.05

        with app._ANALYSIS_POOL_IDLE_LOCK:
            app._ANALYSIS_POOL_ACTIVE_USERS = 1
        try:
            app._schedule_analysis_pool_idle_shutdown()
            time.sleep(0.15)
            app._release_idle_analysis_pool()
            # Must NOT quit while active user count > 0
            self.assertEqual(app.ANALYSIS_ENGINES, [a1])
            self.assertEqual(a1.quit_calls, 0)
        finally:
            with app._ANALYSIS_POOL_IDLE_LOCK:
                app._ANALYSIS_POOL_ACTIVE_USERS = 0

        app._release_idle_analysis_pool()
        self.assertEqual(app.ANALYSIS_ENGINES, [])
        self.assertEqual(a1.quit_calls, 1)

    def test_concurrent_pool_ensure_release_and_disconnect_no_race(self):
        events = []
        errors = []

        def fake_create(engine_id, config=None):
            return FakeEngine(f'{engine_id}-{threading.get_ident()}', events)

        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.ANALYSIS_POOL_IDLE_SEC = 0.0
        with patch.object(app, 'create_engine', side_effect=fake_create):
            def worker(idx):
                try:
                    for _ in range(15):
                        if idx % 3 == 0:
                            app._ensure_analysis_pool(min_workers=2)
                        elif idx % 3 == 1:
                            app._release_idle_analysis_pool()
                        else:
                            app.cancel_all_game_requests()
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(9)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        app.disconnect_engines()
        self.assertEqual(errors, [])
        self.assertEqual(app.ANALYSIS_ENGINES, [])
        self.assertIsNone(app.LIVE_ENGINE)

    def test_failed_live_engine_start_recovers_cleanly(self):
        with patch.object(app, 'engine_available', return_value=(True, None)), \
                patch.object(app, 'create_engine', side_effect=OSError('spawn failed')):
            with self.assertRaises(OSError):
                app.connect('stockfish-19')
        self.assertIsNone(app.LIVE_ENGINE)
        self.assertIsNone(app.ANALYSIS_ENGINE)
        self.assertEqual(app.ANALYSIS_ENGINES, [])
        self.assertIsNone(app.ACTIVE_ENGINE_ID)

    def test_cache_keys_separate_hash_64_and_128(self):
        import chess
        board = chess.Board()
        orig_cfg = dict(app.ANALYSIS_ENGINE_CONFIG)
        try:
            with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19'):
                app.ANALYSIS_ENGINE_CONFIG = {**orig_cfg, 'Hash': 128}
                s128 = app._single_analysis_key_prefix(board)
                c128 = app.candidate_cache_key(board, 500000, 3)
                g128 = app._full_game_cache_key(board.fen(), 'pv1', nodes=50000)

                app.ANALYSIS_ENGINE_CONFIG = {**orig_cfg, 'Hash': 64}
                s64 = app._single_analysis_key_prefix(board)
                c64 = app.candidate_cache_key(board, 500000, 3)
                g64 = app._full_game_cache_key(board.fen(), 'pv1', nodes=50000)
        finally:
            app.ANALYSIS_ENGINE_CONFIG = orig_cfg

        self.assertIn(':h128:', s128)
        self.assertIn(':h64:', s64)
        self.assertNotEqual(s128, s64)
        self.assertNotEqual(c128, c64)
        self.assertNotEqual(g128, g64)


if __name__ == '__main__':
    unittest.main()
