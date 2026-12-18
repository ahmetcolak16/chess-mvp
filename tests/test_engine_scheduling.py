import http.server
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

import chess
import chess.engine

import app


def engine_info(move='e2e4', cp=30, depth=14, multipv=1):
    return {
        'score': chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
        'pv': [chess.Move.from_uci(move)],
        'depth': depth,
        'multipv': multipv,
    }


class BlockingLiveResult:
    def __init__(self):
        self.started = threading.Event()
        self.stopped = threading.Event()
        self.stop_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.stop()

    def __iter__(self):
        return self

    def __next__(self):
        self.started.set()
        if not self.stopped.wait(2):
            raise RuntimeError('live result was not cancelled')
        raise StopIteration

    def stop(self):
        self.stop_count += 1
        self.stopped.set()


class FiniteLiveResult:
    def __init__(self, infos=()):
        self.infos = list(infos)
        self.stop_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.stop()

    def __iter__(self):
        return iter(self.infos)

    def stop(self):
        self.stop_count += 1


class BlockingHelperResult(BlockingLiveResult):
    @property
    def multipv(self):
        return [engine_info()]

    def wait(self):
        self.started.set()
        if not self.stopped.wait(2):
            raise RuntimeError('helper result was not cancelled')


class FakeLiveEngine:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def analysis(self, board, limit, multipv):
        self.calls.append({'board': board.copy(), 'limit': limit, 'multipv': multipv})
        return self.results.pop(0)


class FakeHelperEngine:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def analysis(self, board, limit, **options):
        self.calls.append({'board': board.copy(), 'limit': limit, **options})
        return self.result


class BlockingAnalysisEngine:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def analyse(self, _board, _limit, *, multipv, root_moves=None):
        self.started.set()
        if not self.release.wait(2):
            raise RuntimeError('analysis test did not release the fake engine')
        return [engine_info()]


class UpgradeAnalysisEngine:
    def __init__(self):
        self.calls = []

    def analyse(self, _board, _limit, *, multipv, root_moves=None):
        roots = None if root_moves is None else tuple(move.uci() for move in root_moves)
        self.calls.append({'multipv': multipv, 'root_moves': roots})
        if roots is None:
            if multipv == 1:
                return [engine_info('e2e4', 30)]
            return [engine_info('e2e4', 30, multipv=1),
                    engine_info('d2d4', 20, multipv=2)]
        return [engine_info('d2d4', 20)]


class ParallelTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.calls = 0
        self.limits = []


class ParallelAnalysisEngine:
    def __init__(self, tracker):
        self.tracker = tracker

    def analyse(self, board, limit, *, multipv, root_moves=None):
        with self.tracker.lock:
            self.tracker.active += 1
            self.tracker.calls += 1
            self.tracker.limits.append(limit)
            self.tracker.max_active = max(
                self.tracker.max_active, self.tracker.active)
        try:
            time.sleep(0.02)
            moves = list(root_moves) if root_moves is not None else list(board.legal_moves)
            return [engine_info(moves[0].uci(), 0)]
        finally:
            with self.tracker.lock:
                self.tracker.active -= 1


class RootTrackingEngine:
    def __init__(self):
        self.calls = []

    def analyse(self, board, limit, *, multipv, root_moves=None):
        moves = list(root_moves) if root_moves is not None else list(board.legal_moves)
        self.calls.append((limit.nodes, tuple(move.uci() for move in moves)))
        return [engine_info(moves[0].uci(), 0)]


class BlockingVerificationEngine(RootTrackingEngine):
    def __init__(self):
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def analyse(self, board, limit, *, multipv, root_moves=None):
        if limit.nodes == 250000:
            self.started.set()
            if not self.release.wait(3):
                raise RuntimeError('verification was not released')
        return super().analyse(board, limit, multipv=multipv,
                               root_moves=root_moves)


class EngineSchedulingTests(unittest.TestCase):
    def setUp(self):
        self.previous = {
            'analysis_engine': app.ANALYSIS_ENGINE,
            'analysis_engines': app.ANALYSIS_ENGINES,
            'analysis_engine_locks': app.ANALYSIS_ENGINE_LOCKS,
            'live_engine': app.LIVE_ENGINE,
            'active_engine_id': app.ACTIVE_ENGINE_ID,
            'cache': app.CACHE,
            'latest_live': app.LATEST_LIVE_ID,
            'latest_game': app.LATEST_GAME_ID,
            'active_id': app.ACTIVE_LIVE_ID,
            'active_analysis': app.ACTIVE_LIVE_ANALYSIS,
            'active_helper_id': app.ACTIVE_HELPER_ID,
            'active_helper_analysis': app.ACTIVE_HELPER_ANALYSIS,
            'active_game_analyses': dict(app.ACTIVE_GAME_ANALYSES),
            'cancelled_game_ids': set(app.CANCELLED_GAME_IDS),
            'cancelled_game_id_order': list(app.CANCELLED_GAME_ID_ORDER),
            'reliability_log_path': app.RELIABILITY_LOG_PATH,
            'reliability_extra_nodes': app.RELIABILITY_EXTRA_NODES,
        }
        app.ANALYSIS_ENGINE = None
        app.ANALYSIS_ENGINES = []
        app.ANALYSIS_ENGINE_LOCKS = []
        app.LIVE_ENGINE = None
        app.ACTIVE_ENGINE_ID = None
        app.CACHE = {}
        app.LATEST_LIVE_ID = -1
        app.LATEST_GAME_ID = -1
        app.ACTIVE_LIVE_ID = None
        app.ACTIVE_LIVE_ANALYSIS = None
        app.ACTIVE_HELPER_ID = None
        app.ACTIVE_HELPER_ANALYSIS = None
        app.ACTIVE_GAME_ANALYSES = {}
        app.CANCELLED_GAME_IDS = set()
        app.CANCELLED_GAME_ID_ORDER.clear()
        app.RELIABILITY_LOG_PATH = None

    def tearDown(self):
        app.cancel_active_live()
        app.cancel_active_helper()
        app.cancel_all_game_requests()
        app.ANALYSIS_ENGINE = self.previous['analysis_engine']
        app.ANALYSIS_ENGINES = self.previous['analysis_engines']
        app.ANALYSIS_ENGINE_LOCKS = self.previous['analysis_engine_locks']
        app.LIVE_ENGINE = self.previous['live_engine']
        app.ACTIVE_ENGINE_ID = self.previous['active_engine_id']
        app.CACHE = self.previous['cache']
        app.LATEST_LIVE_ID = self.previous['latest_live']
        app.LATEST_GAME_ID = self.previous['latest_game']
        app.ACTIVE_LIVE_ID = self.previous['active_id']
        app.ACTIVE_LIVE_ANALYSIS = self.previous['active_analysis']
        app.ACTIVE_HELPER_ID = self.previous['active_helper_id']
        app.ACTIVE_HELPER_ANALYSIS = self.previous['active_helper_analysis']
        app.ACTIVE_GAME_ANALYSES = self.previous['active_game_analyses']
        app.CANCELLED_GAME_IDS = self.previous['cancelled_game_ids']
        app.CANCELLED_GAME_ID_ORDER.clear()
        app.CANCELLED_GAME_ID_ORDER.extend(self.previous['cancelled_game_id_order'])
        app.RELIABILITY_LOG_PATH = self.previous['reliability_log_path']
        app.RELIABILITY_EXTRA_NODES = self.previous['reliability_extra_nodes']

    def test_latest_request_wins_even_when_an_older_request_arrives_late(self):
        self.assertTrue(app.advance_request('live', 100))
        self.assertTrue(app.advance_request('live', 102))
        self.assertFalse(app.advance_request('live', 101))
        self.assertFalse(app.request_is_current('live', 101))
        self.assertTrue(app.request_is_current('live', 102))

    def test_connect_initializes_analysis_pool_and_dedicated_live_engine(self):
        live_engine = Mock(id={'name': 'Stockfish 19'})
        analysis_engines = [
            Mock(id={'name': 'Stockfish 19'})
            for _ in range(app.ANALYSIS_WORKERS)
        ]
        with patch.object(app, 'engine_available', return_value=(True, None)), \
                patch.object(app, 'create_engine',
                             side_effect=[live_engine, *analysis_engines]) as create:
            result = app.connect('stockfish-19')
            self.assertEqual(create.call_count, 1)
            self.assertIs(app.LIVE_ENGINE, live_engine)
            self.assertEqual(app.ANALYSIS_ENGINES, [])
            app._ensure_analysis_pool()

        self.assertEqual(create.call_count, app.ANALYSIS_WORKERS + 1)
        self.assertIs(app.ANALYSIS_ENGINE, analysis_engines[0])
        self.assertEqual(app.ANALYSIS_ENGINES, analysis_engines)
        self.assertIs(app.LIVE_ENGINE, live_engine)
        self.assertEqual(result['name'], 'Stockfish 19')

    def test_connect_cleans_up_first_candidate_if_second_start_fails(self):
        analysis_engine = Mock(id={'name': 'Stockfish 19'})
        failure = OSError('second worker failed')
        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.ANALYSIS_ENGINE = None
        app.ANALYSIS_ENGINES = []
        with patch.object(app, 'create_engine',
                             side_effect=[analysis_engine, failure]), \
                patch.object(app, 'quit_engine') as quit_engine:
            with self.assertRaises(OSError):
                app._ensure_analysis_pool(min_workers=2)

        quit_engine.assert_called_once_with(analysis_engine)
        self.assertIsNone(app.ANALYSIS_ENGINE)
        self.assertEqual(app.ANALYSIS_ENGINES, [])

    def test_failed_engine_switch_keeps_the_connected_engine_and_cache(self):
        previous_engine = Mock(id={'name': 'Stockfish 19'})
        previous_live = Mock(id={'name': 'Stockfish 19'})
        app.ANALYSIS_ENGINE = previous_engine
        app.ANALYSIS_ENGINES = [previous_engine]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.LIVE_ENGINE = previous_live
        app.ACTIVE_ENGINE_ID = 'stockfish-19'
        app.CACHE = {'existing-result': {'best': 'e2e4'}}
        with patch.object(app, 'engine_available', return_value=(False, 'lite failed')):
            with self.assertRaisesRegex(ValueError, 'lite failed'):
                app.connect('stockfish-19-lite')

        self.assertIs(app.ANALYSIS_ENGINE, previous_engine)
        self.assertIs(app.LIVE_ENGINE, previous_live)
        self.assertEqual(app.ACTIVE_ENGINE_ID, 'stockfish-19')
        self.assertEqual(app.CACHE, {'existing-result': {'best': 'e2e4'}})

    def test_supported_show_wdl_option_is_enabled_for_recording(self):
        candidate = Mock()
        candidate.id = {'name': 'Stockfish 19'}
        candidate.options = {'UCI_ShowWDL': object(), 'Threads': object(), 'Hash': object()}
        with patch.object(app, 'engine_command', return_value='stockfish.exe'), \
                patch.object(chess.engine.SimpleEngine, 'popen_uci',
                             return_value=candidate):
            app.create_engine('stockfish-19', app.ANALYSIS_ENGINE_CONFIG)
        settings = candidate.configure.call_args.args[0]
        self.assertTrue(settings['UCI_ShowWDL'])
        self.assertEqual(settings['Threads'], app.ANALYSIS_THREADS)
        self.assertEqual(settings['Hash'], 128)

    def test_lite_engine_uses_node_command_and_only_supported_options(self):
        candidate = Mock()
        candidate.id = {'name': 'Stockfish 19 Lite'}
        candidate.options = {'Hash': object(), 'MultiPV': object()}
        command = ['node.exe', 'stockfish-19-lite-single.js']
        with patch.object(app, 'engine_command', return_value=command), \
                patch.object(chess.engine.SimpleEngine, 'popen_uci',
                             return_value=candidate) as popen:
            app.create_engine('stockfish-19-lite', {'Threads': 2, 'Hash': 64})

        popen.assert_called_once_with(command, timeout=10)
        candidate.configure.assert_called_once_with({'Hash': 64})

    def test_engine_cache_fingerprint_separates_selected_engines(self):
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19'):
            full_cache_key = app._full_game_cache_key('position', 'pv1')
        with patch.object(app, 'ACTIVE_ENGINE_ID', 'stockfish-19-lite'):
            lite_cache_key = app._full_game_cache_key('position', 'pv1')
        self.assertNotEqual(full_cache_key, lite_cache_key)

    def test_connect_rejects_arbitrary_engine_paths(self):
        with self.assertRaisesRegex(ValueError, 'listed in settings'):
            app.connect('C:\\custom\\stockfish.exe')

    def test_new_generation_stops_the_active_server_side_search(self):
        result = BlockingLiveResult()
        app.LIVE_ENGINE = FakeLiveEngine([result])
        app.advance_request('live', 100)

        finished = []
        worker = threading.Thread(target=lambda: finished.append(
            app.stream_live_analysis(chess.Board(), 100, lambda _payload: None)))
        worker.start()
        self.assertTrue(result.started.wait(0.5))

        self.assertTrue(app.advance_request('live', 101))
        worker.join(0.5)
        self.assertFalse(worker.is_alive())
        self.assertGreaterEqual(result.stop_count, 1)
        self.assertEqual(finished, [False])
        self.assertIsNone(app.ACTIVE_LIVE_ANALYSIS)

    def test_new_generation_stops_an_active_live_scoped_helper_search(self):
        result = BlockingHelperResult()
        app.ANALYSIS_ENGINE = FakeHelperEngine(result)
        app.advance_request('live', 150)

        returned = []
        worker = threading.Thread(target=lambda: returned.append(
            app.analyse(chess.Board(), req_id=150, request_scope='live')))
        worker.start()
        self.assertTrue(result.started.wait(0.5))

        app.advance_request('live', 151)
        worker.join(0.5)
        self.assertFalse(worker.is_alive())
        self.assertGreaterEqual(result.stop_count, 1)
        self.assertEqual(returned, [{'stale': True}])
        self.assertIsNone(app.ACTIVE_HELPER_ANALYSIS)

    def test_stale_request_waiting_for_live_lock_never_starts_stockfish(self):
        app.LIVE_ENGINE = FakeLiveEngine([FiniteLiveResult()])
        app.advance_request('live', 200)
        entered = threading.Event()
        result = []

        def run_old_request():
            entered.set()
            result.append(app.stream_live_analysis(
                chess.Board(), 200, lambda _payload: None))

        app.LIVE_ENGINE_LOCK.acquire()
        try:
            worker = threading.Thread(target=run_old_request)
            worker.start()
            self.assertTrue(entered.wait(0.5))
            app.advance_request('live', 201)
        finally:
            app.LIVE_ENGINE_LOCK.release()

        worker.join(0.5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, [False])
        self.assertEqual(app.LIVE_ENGINE.calls, [])

    def test_old_cleanup_cannot_clear_or_stop_a_newer_search(self):
        old = FiniteLiveResult()
        new = FiniteLiveResult()
        app.advance_request('live', 300)
        self.assertTrue(app.register_active_live(300, old))
        app.advance_request('live', 301)
        self.assertTrue(app.register_active_live(301, new))

        app.clear_active_live(300, old)
        self.assertIs(app.ACTIVE_LIVE_ANALYSIS, new)
        self.assertEqual(new.stop_count, 0)

    def test_live_engine_does_not_wait_for_busy_analysis_engine(self):
        analysis_engine = BlockingAnalysisEngine()
        live_result = FiniteLiveResult([engine_info(depth=8)])
        live_engine = FakeLiveEngine([live_result])
        app.ANALYSIS_ENGINE = analysis_engine
        app.LIVE_ENGINE = live_engine

        errors = []
        analysis_worker = threading.Thread(
            target=lambda: self._run_analysis(errors))
        analysis_worker.start()
        self.assertTrue(analysis_engine.started.wait(0.5))

        app.advance_request('live', 400)
        started = time.perf_counter()
        emitted = []
        self.assertTrue(app.stream_live_analysis(
            chess.Board(), 400, emitted.append))
        elapsed = time.perf_counter() - started

        analysis_engine.release.set()
        analysis_worker.join(0.5)
        self.assertFalse(analysis_worker.is_alive())
        self.assertEqual(errors, [])
        self.assertLess(elapsed, 0.25)
        self.assertEqual(live_engine.calls[0]['multipv'], 3)
        self.assertAlmostEqual(
            live_engine.calls[0]['limit'].time,
            app.LIVE_ANALYSIS_MS / 1000,
        )
        self.assertTrue(emitted)

    def _run_analysis(self, errors):
        try:
            app.analyse(chess.Board())
        except Exception as exc:  # pragma: no cover - asserted by caller
            errors.append(exc)

    def test_cached_primary_is_upgraded_by_searching_only_other_root_moves(self):
        engine = UpgradeAnalysisEngine()
        app.ANALYSIS_ENGINE = engine
        board = chess.Board()

        primary = app.analyse(board, multipv=1)
        upgraded = app.analyse(board, multipv=2)

        self.assertEqual(primary['best'], 'e2e4')
        self.assertEqual(upgraded['best'], 'e2e4')
        self.assertEqual(upgraded['second'], 'd2d4')
        self.assertEqual(len(engine.calls), 2)
        self.assertEqual(engine.calls[1]['multipv'], 1)
        self.assertNotIn('e2e4', engine.calls[1]['root_moves'])

    def test_cached_multipv_two_satisfies_later_primary_request(self):
        engine = UpgradeAnalysisEngine()
        app.ANALYSIS_ENGINE = engine
        board = chess.Board()

        upgraded = app.analyse(board, multipv=2)
        primary = app.analyse(board, multipv=1)

        self.assertEqual(upgraded['best'], primary['best'])
        self.assertEqual(len(engine.calls), 1)

    def test_full_game_analysis_parallelizes_and_reuses_warm_cache(self):
        tracker = ParallelTracker()
        engines = [ParallelAnalysisEngine(tracker) for _ in range(2)]
        app.ANALYSIS_ENGINES = engines
        app.ANALYSIS_ENGINE = engines[0]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK, threading.Lock()]
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *'

        with patch.object(app, 'opening_for_move', return_value=None):
            first = app.analyse_full_game(pgn, reliability_mode='baseline')
            calls_after_first = tracker.calls
            second = app.analyse_full_game(pgn, reliability_mode='baseline')

        self.assertGreaterEqual(tracker.max_active, 2)
        self.assertGreater(calls_after_first, 0)
        self.assertTrue(all(
            limit.nodes in (app.FULL_GAME_ANALYSIS_NODES, app.BRILLIANT_ANALYSIS_NODES)
            and limit.depth is None
            for limit in tracker.limits
        ))
        self.assertEqual(tracker.calls, calls_after_first)
        self.assertEqual(second['profile']['engineCalls'], 0)
        self.assertGreater(second['profile']['cacheHits'], 0)
        self.assertEqual(
            [item['label'] for item in first['labels']],
            [item['label'] for item in second['labels']],
        )

    def test_full_game_cache_key_separates_budget_and_excluded_root(self):
        original_nodes = app.FULL_GAME_ANALYSIS_NODES
        primary = {'best': 'e2e4', 'cp': 20, 'mate': None}
        upgraded = dict(primary, second='d2d4')
        try:
            app._cache_store(chess.STARTING_FEN, primary, 1)
            app._cache_store(chess.STARTING_FEN, upgraded, 2)
            self.assertEqual(app._cache_get(chess.STARTING_FEN, 2), upgraded)
            keys = list(app.CACHE)
            self.assertTrue(any(
                f'nodes={original_nodes}' in key for key in keys))
            self.assertTrue(any('excluded=e2e4' in key for key in keys))

            app.FULL_GAME_ANALYSIS_NODES = original_nodes + 50000
            self.assertIsNone(app._cache_get(chess.STARTING_FEN, 1))
            self.assertIsNone(app._cache_get(chess.STARTING_FEN, 2))
        finally:
            app.FULL_GAME_ANALYSIS_NODES = original_nodes

    def test_full_game_writes_instrumentation_jsonl_without_extra_searches(self):
        tracker = ParallelTracker()
        engines = [ParallelAnalysisEngine(tracker) for _ in range(2)]
        app.ANALYSIS_ENGINES = engines
        app.ANALYSIS_ENGINE = engines[0]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK, threading.Lock()]
        pgn = '1. e4 e5 2. Nf3 Nc6 *'

        with tempfile.TemporaryDirectory() as temporary_directory:
            app.RELIABILITY_LOG_PATH = Path(temporary_directory) / 'records.jsonl'
            with patch.object(app, 'opening_for_move', return_value=None):
                result = app.analyse_full_game(pgn, reliability_mode='baseline')
            calls_after_analysis = tracker.calls
            records = [json.loads(line) for line in
                       app.RELIABILITY_LOG_PATH.read_text(encoding='utf-8').splitlines()]

        self.assertEqual(result['profile']['reliabilityRecords'], 4)
        self.assertEqual(len(records), 4)
        self.assertEqual(tracker.calls, calls_after_analysis)
        self.assertEqual(
            records[0]['analysisBudgetNodes'], app.FULL_GAME_ANALYSIS_NODES)
        self.assertIn('signedEpLoss', records[0])
        self.assertLessEqual(len(records[0]['before']['iterations']), 5)

    def test_deeper_cache_satisfies_shallower_request_but_not_reverse(self):
        fen = chess.STARTING_FEN
        shallow = {'best': 'e2e4', 'cp': 20, 'mate': None}
        medium = {'best': 'd2d4', 'cp': 30, 'mate': None}
        deep = {'best': 'g1f3', 'cp': 40, 'mate': None}
        app._cache_store(fen, shallow, nodes=50000)
        self.assertIsNone(app._cache_get(fen, nodes=100000))
        app._cache_store(fen, medium, nodes=100000)
        self.assertIs(app._cache_get(fen, nodes=50000), medium)
        self.assertIsNone(app._cache_get(fen, nodes=250000))
        app._cache_store(fen, deep, nodes=250000)
        self.assertIs(app._cache_get(fen, nodes=100000), deep)
        self.assertIs(app._cache_get(fen, nodes=50000, exact=True), shallow)

    def test_pv2_upgrade_uses_the_current_deep_best_move(self):
        board = chess.Board()
        fen = board.fen()
        shallow = {'best': 'e2e4', 'cp': 20, 'mate': None}
        deep = {'best': 'd2d4', 'cp': 30, 'mate': None}
        app._cache_store(fen, shallow, nodes=50000)
        app._cache_store(fen, dict(shallow, second='d2d4'), 2, nodes=50000)
        app._cache_store(fen, deep, nodes=250000)
        self.assertIsNone(app._cache_get(fen, 2, nodes=50000))

        engine = RootTrackingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        profile = app._new_game_profile()
        self.assertTrue(app._prefetch_game_jobs(
            [], [board], None, profile, verification=True))
        self.assertEqual(engine.calls[0][0], 250000)
        self.assertNotIn('d2d4', engine.calls[0][1])
        self.assertIn('e2e4', engine.calls[0][1])
        self.assertIsNotNone(app._cache_get(fen, 2, nodes=250000))

    def test_adjacent_risky_plies_share_the_middle_position(self):
        engine = RootTrackingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        risk = {'level': 'HIGH', 'reasons': ['test'], 'observedEpDrift': 0}
        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', return_value=risk):
            result = app.analyse_full_game('1. e4 e5 *')
        deep_primary = [entry for entry in result['profile']['callDurationsMs']
                        if entry['phase'] == 'pv1' and
                        entry['nodesLimit'] == 250000]
        self.assertEqual(len(deep_primary), 3)
        self.assertEqual(sorted(result['profile']['reliability']['selected250k']),
                         [1, 2])
        self.assertLessEqual(result['profile']['additionalNodesReserved'],
                             app.RELIABILITY_EXTRA_NODES)

    def test_budget_exhaustion_keeps_unverified_labels_at_50k(self):
        engine = RootTrackingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.RELIABILITY_EXTRA_NODES = 0
        risk = {'level': 'HIGH', 'reasons': ['test'], 'observedEpDrift': 0}
        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', return_value=risk):
            result = app.analyse_full_game('1. e4 e5 *')
        reliability = result['profile']['reliability']
        self.assertTrue(reliability['budgetExhausted'])
        self.assertEqual(sorted(reliability['skippedBudget']), [1, 2])
        self.assertEqual(result['profile']['additionalNodes'], 0)
        self.assertTrue(all(nodes == 50000 for nodes, _ in engine.calls))

    def test_100k_escalates_only_when_the_new_result_remains_unstable(self):
        for risk_after_100k, should_escalate in [('LOW', False), ('HIGH', True)]:
            with self.subTest(risk_after_100k=risk_after_100k):
                app.CACHE = {}
                engine = RootTrackingEngine()
                app.ANALYSIS_ENGINES = [engine]
                app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]

                def risk(record, _label):
                    level = (risk_after_100k if (app._cache_primary_budget(
                        record['before'].fen()) or 0) >= 100000 else 'MEDIUM')
                    return {'level': level, 'reasons': ['test'],
                            'observedEpDrift': 0}

                with patch.object(app, 'opening_for_move', return_value=None), \
                        patch.object(app, '_reliability_risk', side_effect=risk):
                    result = app.analyse_full_game('1. e4 *')
                reliability = result['profile']['reliability']
                self.assertEqual(reliability['selected100k'], [1])
                self.assertEqual(bool(reliability['selected250k']),
                                 should_escalate)
                self.assertEqual(any(nodes == 250000 for nodes, _ in
                                     engine.calls), should_escalate)

    def test_live_stream_runs_while_verification_worker_is_busy(self):
        engine = BlockingVerificationEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.LIVE_ENGINE = FakeLiveEngine([FiniteLiveResult([engine_info()])])
        risk = {'level': 'HIGH', 'reasons': ['test'], 'observedEpDrift': 0}
        results = []
        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', return_value=risk):
            worker = threading.Thread(target=lambda: results.append(
                app.analyse_full_game('1. e4 e5 *')))
            worker.start()
            try:
                self.assertTrue(engine.started.wait(1))
                app.advance_request('live', 700)
                emitted = []
                start = time.perf_counter()
                self.assertTrue(app.stream_live_analysis(
                    chess.Board(), 700, emitted.append))
                self.assertLess(time.perf_counter() - start, 0.25)
                self.assertTrue(emitted)
            finally:
                engine.release.set()
                worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(results), 1)


class _TestHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True


class _ControllableStream:
    def __init__(self, infos, *, wait_after_first=False):
        self.infos = list(infos)
        self.wait_after_first = wait_after_first
        self.started = threading.Event()
        self.release = threading.Event()
        self.stopped = threading.Event()
        self.stop_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def __iter__(self):
        for index, info in enumerate(self.infos):
            if index == 0:
                self.started.set()
            yield info
            if index == 0 and self.wait_after_first:
                while not self.stopped.is_set() and not self.release.wait(0.02):
                    pass
                if self.stopped.is_set():
                    return

    @property
    def multipv(self):
        return self.infos

    def stop(self):
        self.stop_count += 1
        self.stopped.set()
        self.release.set()


class GameCancellationAndStreamingTests(unittest.TestCase):
    def setUp(self):
        self.previous = {
            'analysis_engine': app.ANALYSIS_ENGINE,
            'analysis_engines': app.ANALYSIS_ENGINES,
            'analysis_engine_locks': app.ANALYSIS_ENGINE_LOCKS,
            'live_engine': app.LIVE_ENGINE,
            'active_engine_id': app.ACTIVE_ENGINE_ID,
            'cache': app.CACHE,
            'latest_game': app.LATEST_GAME_ID,
            'active_game_analyses': dict(app.ACTIVE_GAME_ANALYSES),
            'cancelled_game_ids': set(app.CANCELLED_GAME_IDS),
            'cancelled_game_id_order': list(app.CANCELLED_GAME_ID_ORDER),
            'reliability_log_path': app.RELIABILITY_LOG_PATH,
            'reliability_extra_nodes': app.RELIABILITY_EXTRA_NODES,
        }
        app.ANALYSIS_ENGINE = None
        app.ANALYSIS_ENGINES = []
        app.ANALYSIS_ENGINE_LOCKS = []
        app.LIVE_ENGINE = None
        app.ACTIVE_ENGINE_ID = None
        app.CACHE = {}
        app.LATEST_GAME_ID = -1
        app.ACTIVE_GAME_ANALYSES = {}
        app.CANCELLED_GAME_IDS = set()
        app.CANCELLED_GAME_ID_ORDER.clear()
        app.RELIABILITY_LOG_PATH = None

    def tearDown(self):
        app.cancel_all_game_requests()
        app.ANALYSIS_ENGINE = self.previous['analysis_engine']
        app.ANALYSIS_ENGINES = self.previous['analysis_engines']
        app.ANALYSIS_ENGINE_LOCKS = self.previous['analysis_engine_locks']
        app.LIVE_ENGINE = self.previous['live_engine']
        app.ACTIVE_ENGINE_ID = self.previous['active_engine_id']
        app.CACHE = self.previous['cache']
        app.LATEST_GAME_ID = self.previous['latest_game']
        app.ACTIVE_GAME_ANALYSES = self.previous['active_game_analyses']
        app.CANCELLED_GAME_IDS = self.previous['cancelled_game_ids']
        app.CANCELLED_GAME_ID_ORDER.clear()
        app.CANCELLED_GAME_ID_ORDER.extend(self.previous['cancelled_game_id_order'])
        app.RELIABILITY_LOG_PATH = self.previous['reliability_log_path']
        app.RELIABILITY_EXTRA_NODES = self.previous['reliability_extra_nodes']

    def _start_server(self):
        server = _TestHTTPServer(('127.0.0.1', 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(1)))
        return f'http://127.0.0.1:{server.server_port}'

    def _post_json(self, url, payload):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers.get('Content-Type', ''), resp.read().decode('utf-8')

    def test_delayed_cancel_of_analysis_a_does_not_stop_analysis_b(self):
        stream_b = _ControllableStream([engine_info('e2e4', 25, depth=12)], wait_after_first=True)

        class StreamingEngine:
            def analysis(self, board, limit, **options):
                legal = list(board.legal_moves)
                if options.get('multipv') == 3:
                    return _ControllableStream([
                        engine_info(m.uci(), 25 - i * 10, depth=12, multipv=i + 1)
                        for i, m in enumerate(legal[:3])
                    ])
                if board.fen() == chess.STARTING_FEN:
                    return stream_b
                return _ControllableStream([engine_info(legal[0].uci(), 20, depth=12)])

        engine = StreamingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        base_url = self._start_server()

        # Analysis A (id=100) superseded by Analysis B (id=101).
        self.assertTrue(app.advance_request('game', 100))
        self.assertTrue(app.advance_request('game', 101))

        results_b = []
        worker_b = threading.Thread(target=lambda: results_b.append(
            app.analyse_full_game('1. e4 *', req_id=101, reliability_mode='baseline')))
        with patch.object(app, 'opening_for_move', return_value=None):
            worker_b.start()
            self.assertTrue(stream_b.started.wait(1))

            # Delayed cancel for A arrives over HTTP while B is actively searching.
            status, _, body = self._post_json(f'{base_url}/api/game/cancel', {'targetId': 100})
            self.assertEqual(status, 200)
            payload = json.loads(body)
            self.assertFalse(payload['cancelled'])
            self.assertEqual(payload['stoppedCount'], 0)
            self.assertEqual(payload['latestGameId'], 101)
            self.assertEqual(stream_b.stop_count, 0)
            self.assertTrue(app.request_is_current('game', 101))

            stream_b.release.set()
            worker_b.join(2)

        self.assertFalse(worker_b.is_alive())
        self.assertEqual(len(results_b), 1)
        self.assertNotIn('stale', results_b[0])
        self.assertEqual(len(results_b[0]['labels']), 1)

    def test_early_cancel_before_start_rejects_only_target_id(self):
        result = app.cancel_game_request(200)
        self.assertEqual(result['targetId'], 200)
        self.assertFalse(app.advance_request('game', 200))
        self.assertTrue(app.advance_request('game', 201))
        self.assertFalse(app.request_is_current('game', 200))
        self.assertTrue(app.request_is_current('game', 201))

    def test_inner_loop_stops_game_search_immediately_without_caching(self):
        stream = _ControllableStream(
            [engine_info('e2e4', 20, depth=10), engine_info('e2e4', 30, depth=12)],
            wait_after_first=True,
        )

        class StreamEngine:
            def analysis(self, *_args, **_kwargs):
                return stream

        engine = StreamEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        app.advance_request('game', 300)

        results = []
        worker = threading.Thread(target=lambda: results.append(
            app._run_instrumented_game_search(
                engine, chess.Board(), chess.engine.Limit(nodes=50000),
                {'multipv': 1}, req_id=300)))
        worker.start()
        self.assertTrue(stream.started.wait(1))

        started = time.perf_counter()
        cancel_res = app.cancel_game_request(300)
        worker.join(1)
        elapsed = time.perf_counter() - started

        self.assertFalse(worker.is_alive())
        self.assertLess(elapsed, 0.25)
        self.assertTrue(cancel_res['cancelled'])
        self.assertEqual(cancel_res['stoppedCount'], 1)
        self.assertGreaterEqual(stream.stop_count, 1)
        self.assertEqual(results, [(None, [])])
        self.assertEqual(app.ACTIVE_GAME_ANALYSES, {})
        self.assertEqual(app.CACHE, {})

        # Also verify candidate_analysis_snapshot registers and stops game-scope searches.
        stream2 = _ControllableStream(
            [engine_info('e2e4', 20, depth=10, multipv=1),
             engine_info('d2d4', 15, depth=10, multipv=2),
             engine_info('c2c4', 10, depth=10, multipv=3)],
            wait_after_first=True,
        )
        app.ANALYSIS_ENGINE = Mock(analysis=Mock(return_value=stream2))
        app.advance_request('game', 301)
        snap_results = []
        worker2 = threading.Thread(target=lambda: snap_results.append(
            app.candidate_analysis_snapshot(
                chess.Board(), 500000, 3, req_id=301, request_scope='game')))
        worker2.start()
        self.assertTrue(stream2.started.wait(1))
        app.cancel_game_request(301)
        worker2.join(1)
        self.assertFalse(worker2.is_alive())
        self.assertEqual(snap_results[0]['reason'], 'stale')
        self.assertEqual(app.ACTIVE_GAME_ANALYSES, {})
        self.assertEqual(app.CACHE, {})

    def test_cancel_game_request_stops_all_parallel_workers_for_target_id_only(self):
        h1 = BlockingLiveResult()
        h2 = BlockingLiveResult()
        h3 = BlockingLiveResult()
        other = BlockingLiveResult()
        app.advance_request('game', 400)
        self.assertTrue(app.register_active_game(400, h1))
        self.assertTrue(app.register_active_game(400, h2))
        self.assertTrue(app.register_active_game(400, h3))
        with app.REQUEST_STATE_LOCK:
            app.LATEST_GAME_ID = 401
            app.ACTIVE_GAME_ANALYSES[id(other)] = (401, other)

        res = app.cancel_game_request(400)
        self.assertEqual(res['stoppedCount'], 3)
        self.assertEqual(h1.stop_count, 1)
        self.assertEqual(h2.stop_count, 1)
        self.assertEqual(h3.stop_count, 1)
        self.assertEqual(other.stop_count, 0)

    def test_game_endpoint_without_id_continues_to_work_after_numbered_and_cancelled_requests(self):
        engine = RootTrackingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        base_url = self._start_server()

        # Simulate prior numbered request that was cancelled.
        self.assertTrue(app.advance_request('game', 500))
        app.cancel_game_request(500)

        with patch.object(app, 'opening_for_move', return_value=None):
            status, content_type, body = self._post_json(
                f'{base_url}/api/game', {'pgn': '1. e4 e5 *'})
        self.assertEqual(status, 200)
        self.assertIn('application/json', content_type)
        data = json.loads(body)
        self.assertNotIn('stale', data)
        self.assertEqual(len(data['labels']), 2)
        self.assertIn('profile', data)

    def test_analyse_full_game_emits_stage_progress_baseline_and_verify_deltas(self):
        class DriftEngine:
            def analyse(self, board, limit, *, multipv, root_moves=None):
                moves = list(root_moves) if root_moves is not None else list(board.legal_moves)
                # Flip cp dramatically on 250k so ply 1 label changes during verification.
                cp = 350 if limit.nodes >= 250000 else 0
                return [{'score': chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                         'pv': [moves[0]], 'depth': 14, 'nodes': limit.nodes}]

        engine = DriftEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        events = []

        def fake_risk(record, _label):
            is_first = len(record['before'].move_stack) == 0
            return {'level': 'HIGH' if is_first else 'LOW',
                    'reasons': ['test'], 'observedEpDrift': 0}

        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', side_effect=fake_risk):
            self.assertTrue(app.advance_request('game', 600))
            result = app.analyse_full_game(
                '1. e4 e5 *', req_id=600, progress_callback=events.append)

        types = [evt['type'] for evt in events]
        self.assertIn('progress', types)
        self.assertIn('baseline', types)
        self.assertIn('updates', types)
        self.assertEqual(types[-1], 'complete')

        baseline_idx = types.index('baseline')
        updates_idx = types.index('updates')
        complete_idx = types.index('complete')
        self.assertLess(baseline_idx, updates_idx)
        self.assertLess(updates_idx, complete_idx)

        stages_before_baseline = [
            evt['stage'] for evt in events[:baseline_idx] if evt['type'] == 'progress'
        ]
        self.assertIn('positions', stages_before_baseline)
        self.assertIn('classify', stages_before_baseline)
        self.assertEqual(events[baseline_idx]['totalPlies'], 2)
        self.assertEqual(len(events[baseline_idx]['labels']), 2)
        # Only affected plies whose label changed are sent in updates.
        update_items = events[updates_idx]['updates']
        self.assertTrue(len(update_items) >= 1)
        self.assertTrue(all('index' in item and 'label' in item for item in update_items))
        self.assertEqual(events[complete_idx]['labels'], result['labels'])

    def test_game_stream_endpoint_sends_sse_and_preserves_json_game_endpoint(self):
        engine = RootTrackingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        base_url = self._start_server()

        with patch.object(app, 'opening_for_move', return_value=None):
            status_sse, ct_sse, body_sse = self._post_json(
                f'{base_url}/api/game/stream', {'pgn': '1. e4 e5 *', 'id': 700})
            status_json, ct_json, body_json = self._post_json(
                f'{base_url}/api/game', {'pgn': '1. e4 e5 *', 'id': 701})

        self.assertEqual(status_sse, 200)
        self.assertIn('text/event-stream', ct_sse)
        sse_events = [
            json.loads(line[6:])
            for line in body_sse.splitlines()
            if line.startswith('data: ')
        ]
        sse_types = [evt['type'] for evt in sse_events]
        self.assertIn('baseline', sse_types)
        self.assertEqual(sse_types[-1], 'complete')

        self.assertEqual(status_json, 200)
        self.assertIn('application/json', ct_json)
        json_data = json.loads(body_json)
        self.assertEqual(len(json_data['labels']), 2)
        self.assertIn('profile', json_data)

    def test_stream_disconnect_cancels_only_disconnected_analysis(self):
        stream_a = _ControllableStream([engine_info('e2e4', 20, depth=10)], wait_after_first=True)
        stream_b = _ControllableStream([engine_info('d2d4', 20, depth=10)], wait_after_first=True)
        streams = [stream_a, stream_b]

        class DisconnectingEngine:
            def analysis(self, *_args, **_kwargs):
                return streams.pop(0)

        engine = DisconnectingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]

        # Simulate B starting while A's stream handler hits BrokenPipeError on write.
        app.advance_request('game', 800)
        app.advance_request('game', 801)
        app.register_active_game(801, stream_b)

        with patch.object(app, 'cancel_game_request', wraps=app.cancel_game_request) as cancel_spy:
            handler = app.Handler.__new__(app.Handler)
            handler.wfile = Mock()
            handler.wfile.write.side_effect = BrokenPipeError('client closed')
            try:
                handler.wfile.write(b'data: {}\n\n')
            except BrokenPipeError:
                app.cancel_game_request(800)
            cancel_spy.assert_called_once_with(800)

        self.assertEqual(stream_b.stop_count, 0)
        self.assertTrue(app.request_is_current('game', 801))

        # Simulate an older stream (800) hitting BrokenPipeError on write while 801 is active.
        fake_wfile = Mock()
        fake_wfile.write.side_effect = BrokenPipeError('disconnect')
        handler = app.Handler.__new__(app.Handler)
        handler.path = '/api/game/stream'
        handler.headers = {'Content-Length': '34'}
        handler.rfile = io.BytesIO(json.dumps({'pgn': '1. e4 *', 'id': 800}).encode('utf-8'))
        handler.wfile = fake_wfile
        handler.server = Mock(server_port=8765)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        app.LATEST_GAME_ID = 801
        handler.do_POST()
        self.assertEqual(stream_b.stop_count, 0)
        self.assertTrue(app.request_is_current('game', 801))

        # Now verify active stream disconnect (802) cancels only 802 itself and not 801.
        app.LATEST_GAME_ID = 801
        handler2 = app.Handler.__new__(app.Handler)
        handler2.path = '/api/game/stream'
        handler2.headers = {'Content-Length': '34'}
        handler2.rfile = io.BytesIO(json.dumps({'pgn': '1. e4 *', 'id': 802}).encode('utf-8'))
        handler2.wfile = fake_wfile
        handler2.server = Mock(server_port=8765)
        handler2.send_response = Mock()
        handler2.send_header = Mock()
        handler2.end_headers = Mock()
        # Keep stream_b registered under 803 during 802's disconnect via advance_request mock.
        with app.REQUEST_STATE_LOCK:
            app.ACTIVE_GAME_ANALYSES[id(stream_b)] = (803, stream_b)
        with patch.object(app, 'advance_request', return_value=True):
            app.LATEST_GAME_ID = 802
            handler2.do_POST()
        self.assertIn(802, app.CANCELLED_GAME_IDS)
        self.assertEqual(stream_b.stop_count, 0)

    def test_cancel_endpoint_validates_target_id(self):
        base_url = self._start_server()
        for bad in (-1, 'abc', True, None):
            with self.subTest(bad=bad):
                req = urllib.request.Request(
                    f'{base_url}/api/game/cancel',
                    data=json.dumps({'targetId': bad}).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 400)

    def test_index_html_contract_no_depth_14_and_handles_stream_eof_and_cancel(self):
        html = (Path(__file__).resolve().parents[1] / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('depth 14', html)
        self.assertIn('/api/game/stream', html)
        self.assertIn('/api/game/cancel', html)
        self.assertIn('targetId', html)
        self.assertIn('Analiz akışı tamamlanmadan kesildi', html)
        # Ensure load handler parses PGN before cancelling active analysis.
        load_section = html.split("$('load').onclick", 1)[1].split("let changingEngine", 1)[0]
        self.assertLess(load_section.index("api('pgn'"), load_section.index('cancelActiveGameAnalysis'))

    def test_badge_classification_parallelizes_across_analysis_engine_pool(self):
        pv1_tracker = ParallelTracker()
        badge_tracker = ParallelTracker()

        class ParallelBadgeEngine:
            def analyse(self, board, limit, *, multipv, root_moves=None):
                tracker = badge_tracker if multipv > 1 else pv1_tracker
                with tracker.lock:
                    tracker.active += 1
                    tracker.calls += 1
                    tracker.max_active = max(tracker.max_active, tracker.active)
                try:
                    time.sleep(0.03)
                    moves = list(root_moves) if root_moves is not None else list(board.legal_moves)
                    return [
                        {
                            'score': chess.engine.PovScore(
                                chess.engine.Cp(100 - idx * 30), chess.WHITE),
                            'pv': [move],
                            'depth': 14,
                            'multipv': idx + 1,
                            'nodes': limit.nodes,
                        }
                        for idx, move in enumerate(moves[:multipv])
                    ]
                finally:
                    with tracker.lock:
                        tracker.active -= 1

        engines = [ParallelBadgeEngine() for _ in range(3)]
        app.ANALYSIS_ENGINES = engines
        app.ANALYSIS_ENGINE = engines[0]
        app.ANALYSIS_ENGINE_LOCKS = [
            app.ANALYSIS_ENGINE_LOCK, threading.Lock(), threading.Lock(),
        ]
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *'
        with patch.object(app, 'opening_for_move', return_value=None):
            result = app.analyse_full_game(pgn, reliability_mode='baseline')

        self.assertGreaterEqual(badge_tracker.max_active, 2)
        badge_calls = [
            call for call in result['profile']['callDurationsMs']
            if call['phase'] == 'great-group'
        ]
        self.assertGreaterEqual(len({call['worker'] for call in badge_calls}), 2)
        self.assertEqual(len(result['labels']), 6)
        reused_great = sum(
            1 for item in result['labels']
            if (item.get('greatDecision') or {}).get('analyses')
            and (item['greatDecision']['analyses'][0].get('reusedFromNodes') is not None)
        )
        self.assertEqual(
            result['profile']['greatSearchNodes'],
            (6 - reused_great) * app.GREAT_ANALYSIS_NODES,
        )
        self.assertEqual(
            result['profile']['cacheMisses'],
            pv1_tracker.calls + badge_tracker.calls,
        )

    def test_candidate_cache_hit_does_not_wait_for_busy_engine_lock(self):
        class MultiPVEngine:
            def analyse(self, board, limit, *, multipv, root_moves=None):
                moves = list(board.legal_moves)[:multipv]
                return [
                    engine_info(move.uci(), 20 - idx * 5, depth=14, multipv=idx + 1)
                    for idx, move in enumerate(moves)
                ]

        app.ANALYSIS_ENGINE = MultiPVEngine()
        board = chess.Board()
        first = app.candidate_analysis_snapshot(board, 50000, 3)
        self.assertTrue(first['completed'])
        profile = app._new_game_profile()
        app.ANALYSIS_ENGINE_LOCK.acquire()
        try:
            started = time.perf_counter()
            cached = app.candidate_analysis_snapshot(board, 50000, 3, profile=profile)
            elapsed = time.perf_counter() - started
        finally:
            app.ANALYSIS_ENGINE_LOCK.release()
        self.assertEqual(cached, first)
        self.assertLess(elapsed, 0.05)
        self.assertEqual(profile['cacheHits'], 1)

    def test_verification_wave_reclassifies_only_affected_plies_including_prior_neighbor(self):
        engine = RootTrackingEngine()
        app.ANALYSIS_ENGINES = [engine]
        app.ANALYSIS_ENGINE = engine
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK]
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *'
        classified_moves = []
        original_classify = app.classify

        def spy_classify(*args, **kwargs):
            classified_moves.append(args[2])
            return original_classify(*args, **kwargs)

        def risk_for_ply2(record, _label):
            return {
                'level': 'HIGH' if len(record['before'].move_stack) == 1 else 'LOW',
                'reasons': ['test'],
                'observedEpDrift': 0,
            }

        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', side_effect=risk_for_ply2), \
                patch.object(app, 'classify', side_effect=spy_classify):
            result = app.analyse_full_game(pgn, reliability_mode='selective')

        self.assertEqual(len(result['labels']), 6)
        # Baseline classifies all 6 plies; wave deepens pos[1] & pos[2], affecting
        # ply 1 (after), ply 2 (before/after), ply 3 (before/prior), ply 4 (prior).
        self.assertEqual(classified_moves.count('e2e4'), 2)
        self.assertEqual(classified_moves.count('e7e5'), 2)
        self.assertEqual(classified_moves.count('g1f3'), 2)
        self.assertEqual(classified_moves.count('b8c6'), 2)
        self.assertEqual(classified_moves.count('f1b5'), 1)
        self.assertEqual(classified_moves.count('a7a6'), 1)

    def test_incremental_wave_matches_full_reclassification_on_same_engine_data(self):
        class DeterministicDriftEngine:
            def analyse(self, board, limit, *, multipv, root_moves=None):
                moves = list(root_moves) if root_moves is not None else list(board.legal_moves)
                base_cp = 30 if board.turn else -30
                cp = base_cp + (180 if limit.nodes >= 250000 and len(board.move_stack) in (1, 2) else 0)
                return [
                    {
                        'score': chess.engine.PovScore(
                            chess.engine.Cp(cp - idx * 40), chess.WHITE),
                        'pv': [move],
                        'depth': 14,
                        'multipv': idx + 1,
                        'nodes': limit.nodes,
                    }
                    for idx, move in enumerate(moves[:multipv])
                ]

        engines = [DeterministicDriftEngine() for _ in range(3)]
        app.ANALYSIS_ENGINES = engines
        app.ANALYSIS_ENGINE = engines[0]
        app.ANALYSIS_ENGINE_LOCKS = [
            app.ANALYSIS_ENGINE_LOCK, threading.Lock(), threading.Lock(),
        ]
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *'

        def risk_ply2(record, _label):
            return {
                'level': 'HIGH' if len(record['before'].move_stack) in (1, 2) else 'LOW',
                'reasons': ['test'],
                'observedEpDrift': 0,
            }

        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', side_effect=risk_ply2):
            result = app.analyse_full_game(pgn, reliability_mode='selective')
            parsed = app.parse(pgn)
            board = chess.Board(parsed['positions'][0])
            records = []
            for move_data in parsed['moves']:
                before_board = board.copy()
                board.push_uci(move_data['uci'])
                records.append({
                    'move': move_data,
                    'opening': None,
                    'before': before_board,
                    'after': board.copy(),
                })
            full_labels = app._classify_game_records(
                records, None, app._new_game_profile())

        self.assertEqual(result['labels'], full_labels)


if __name__ == '__main__':
    unittest.main()
