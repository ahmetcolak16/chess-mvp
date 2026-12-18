import os
import threading
import time
import unittest
from unittest.mock import patch

import chess
import chess.engine

import app


def _make_info(move_uci, cp=None, mate=None, depth=14, multipv=1, nodes=None):
    score_obj = (
        chess.engine.Mate(mate)
        if mate is not None
        else chess.engine.Cp(cp if cp is not None else 0)
    )
    info = {
        'score': chess.engine.PovScore(score_obj, chess.WHITE),
        'pv': [chess.Move.from_uci(move_uci)],
        'depth': depth,
        'multipv': multipv,
    }
    if nodes is not None:
        info['nodes'] = nodes
    return info


class DeterministicBudgetEngine:
    """Fake multi-worker engine whose results depend only on position and limit."""

    def __init__(self, *, score_fn, delay_fn=None, omit_nodes=False):
        self.score_fn = score_fn
        self.delay_fn = delay_fn
        self.omit_nodes = omit_nodes
        self.calls = []
        self._lock = threading.Lock()

    def analyse(self, board, limit, *, multipv=1, root_moves=None):
        with self._lock:
            self.calls.append({
                'fen': board.fen(),
                'nodes': limit.nodes,
                'multipv': multipv,
                'root_moves': [m.uci() for m in root_moves] if root_moves else None,
            })
        if self.delay_fn is not None:
            delay = self.delay_fn(board, limit.nodes, multipv)
            if delay > 0:
                time.sleep(delay)
        candidates = list(root_moves) if root_moves is not None else list(board.legal_moves)
        candidates = sorted(candidates, key=lambda m: m.uci())[:multipv]
        spec = self.score_fn(board, limit.nodes, multipv, root_moves)
        infos = []
        for idx, move in enumerate(candidates):
            move_spec = spec.get(move.uci()) if isinstance(spec, dict) and move.uci() in spec else spec
            cp = None
            mate = None
            depth = 14
            reported = limit.nodes
            if isinstance(move_spec, dict):
                cp = move_spec.get('cp')
                mate = move_spec.get('mate')
                depth = move_spec.get('depth', 14)
                reported = move_spec.get('nodes', limit.nodes)
            if cp is None and mate is None:
                base_cp = 40 if board.turn == chess.WHITE else -40
                cp = base_cp - idx * 30 if board.turn == chess.WHITE else base_cp + idx * 30
            if self.omit_nodes:
                reported = None
            preferred_uci = move.uci()
            if idx == 0 and isinstance(spec, dict) and 'best' in spec:
                preferred_uci = spec['best']
            infos.append(_make_info(
                preferred_uci, cp=cp, mate=mate, depth=depth,
                multipv=idx + 1, nodes=reported,
            ))
        return infos


class BudgetControlTests(unittest.TestCase):
    def setUp(self):
        self.saved = {
            'CACHE': app.CACHE,
            'ANALYSIS_ENGINES': list(app.ANALYSIS_ENGINES),
            'ANALYSIS_ENGINE': app.ANALYSIS_ENGINE,
            'ANALYSIS_ENGINE_LOCKS': list(app.ANALYSIS_ENGINE_LOCKS),
            'ACTIVE_ID': app.ACTIVE_ENGINE_ID,
            'ACTIVE_GAME_ANALYSES': dict(app.ACTIVE_GAME_ANALYSES),
            'CANCELLED_GAME_IDS': set(app.CANCELLED_GAME_IDS),
            'LATEST_GAME_ID': app.LATEST_GAME_ID,
        }
        app.CACHE = {}
        app.ACTIVE_GAME_ANALYSES.clear()
        app.CANCELLED_GAME_IDS.clear()

    def tearDown(self):
        app.CACHE = self.saved['CACHE']
        app.ANALYSIS_ENGINES = self.saved['ANALYSIS_ENGINES']
        app.ANALYSIS_ENGINE = self.saved['ANALYSIS_ENGINE']
        app.ANALYSIS_ENGINE_LOCKS = self.saved['ANALYSIS_ENGINE_LOCKS']
        app.ACTIVE_ENGINE_ID = self.saved['ACTIVE_ID']
        app.ACTIVE_GAME_ANALYSES.clear()
        app.ACTIVE_GAME_ANALYSES.update(self.saved['ACTIVE_GAME_ANALYSES'])
        app.CANCELLED_GAME_IDS.clear()
        app.CANCELLED_GAME_IDS.update(self.saved['CANCELLED_GAME_IDS'])
        app.LATEST_GAME_ID = self.saved['LATEST_GAME_ID']

    def _install_pool(self, engines):
        app.ANALYSIS_ENGINES = list(engines)
        app.ANALYSIS_ENGINE = engines[0]
        app.ANALYSIS_ENGINE_LOCKS = [app.ANALYSIS_ENGINE_LOCK] + [
            threading.Lock() for _ in engines[1:]
        ]

    def test_default_budget_caps_are_disabled_none(self):
        self.assertIsNone(app.GAME_EXTRA_NODES_BUDGET)
        self.assertIsNone(app.GREAT_GAME_MAX_NODES)
        self.assertIsNone(app.BRILLIANT_GAME_MAX_NODES)
        self.assertIsNone(app.BRILLIANT_RECOVERY_GAME_MAX_NODES)
        self.assertIsNone(app.MATE_LOSS_GAME_MAX_NODES)

        budget = app.GameExtraBudget(
            total_limit=app.GAME_EXTRA_NODES_BUDGET,
            reliability_mode='selective',
        )
        self.assertFalse(budget.has_badge_caps())
        self.assertIsNone(budget.badge_pool_limit)
        self.assertEqual(budget.selective_reserved, app.RELIABILITY_EXTRA_NODES)
        summary = budget.summary()
        self.assertFalse(summary['enabled'])
        self.assertIsNone(summary['totalExtraNodesLimit'])
        self.assertIsNone(summary['badgePoolLimit'])

        with patch.dict(os.environ, {
            'CHESS_TEST_OPT_EMPTY': '',
            'CHESS_TEST_OPT_OFF': 'off',
            'CHESS_TEST_OPT_NONE': 'none',
            'CHESS_TEST_OPT_VAL': '12000000',
            'CHESS_TEST_OPT_BAD': '-5',
        }):
            self.assertIsNone(app._optional_nonnegative_int_env('CHESS_TEST_OPT_EMPTY'))
            self.assertIsNone(app._optional_nonnegative_int_env('CHESS_TEST_OPT_OFF'))
            self.assertIsNone(app._optional_nonnegative_int_env('CHESS_TEST_OPT_NONE'))
            self.assertEqual(app._optional_nonnegative_int_env('CHESS_TEST_OPT_VAL'), 12000000)
            with self.assertRaises(ValueError):
                app._optional_nonnegative_int_env('CHESS_TEST_OPT_BAD')

    def test_selective_2m_share_is_reserved_upfront_under_12m_cap(self):
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 7. Qf3+ Ke6 *'
        # Make several plies have >100k ep drift so selective runs while many sacrifices exist.
        def score_fn(board, nodes, multipv, root_moves):
            ply = len(board.move_stack)
            if multipv > 1:
                legal = sorted(
                    list(root_moves) if root_moves is not None else list(board.legal_moves),
                    key=lambda m: m.uci(),
                )
                return {
                    move.uci(): {
                        'cp': (220 - idx * 80) if board.turn else (-220 + idx * 80),
                        'nodes': nodes,
                    }
                    for idx, move in enumerate(legal)
                }
            # Cause significant drift at 100k/250k on ply 1 and 2 so selective fires.
            drift = 160 if (nodes >= 100000 and ply in (1, 2)) else 0
            cp = (15 if board.turn else -15) + drift
            return {'cp': cp, 'nodes': nodes}

        engines = [DeterministicBudgetEngine(score_fn=score_fn) for _ in range(3)]
        self._install_pool(engines)

        # Force generous sacrifices / high risk so badge checks want budget AND selective wants budget.
        def risk_for_ply1(record, _label):
            ply = len(record['before'].move_stack)
            if ply == 0:
                return {'level': 'HIGH', 'reasons': ['testDrift'], 'observedEpDrift': 0.25}
            return {'level': 'LOW', 'reasons': [], 'observedEpDrift': 0.0}

        budget = app.GameExtraBudget(total_limit=12_000_000, reliability_mode='selective')
        with patch.object(app, 'opening_for_move', return_value=None), \
                patch.object(app, '_reliability_risk', side_effect=risk_for_ply1):
            result = app.analyse_full_game(
                pgn, reliability_mode='selective', budget=budget)

        extra = result['profile']['extraBudget']
        self.assertTrue(extra['enabled'])
        self.assertEqual(extra['totalExtraNodesLimit'], 12_000_000)
        self.assertEqual(extra['selectiveReservedNodes'], 2_000_000)
        self.assertEqual(extra['badgePoolLimit'], 10_000_000)
        self.assertLessEqual(extra['badgeRequestedNodes'], 10_000_000)
        self.assertLessEqual(extra['totalExtraRequestedNodes'], 12_000_000)
        # Selective 2M share must remain available regardless of badge usage.
        self.assertGreater(extra['categories']['selective']['requestedNodes'], 0)
        self.assertEqual(result['profile']['reliability']['extraNodesBudget'], 2_000_000)
        self.assertEqual(result['profile']['reliability']['selected250k'], [1])

    def test_worker_completion_order_invariance_on_same_engine_data(self):
        pgn = (
            '1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 '
            '6. Nxf7 Kxf7 7. Qf3+ Ke6 8. Nc3 Nb4 *'
        )

        def score_fn(board, nodes, multipv, root_moves):
            ply = len(board.move_stack)
            legal = sorted(
                list(root_moves) if root_moves is not None else list(board.legal_moves),
                key=lambda m: m.uci(),
            )
            if multipv > 1:
                out = {}
                for idx, move in enumerate(legal):
                    if ply == 13 and move.uci() == 'f3e4':
                        out[move.uci()] = {'cp': 20, 'nodes': nodes}
                    elif ply == 13 and idx == 0:
                        out[move.uci()] = {'mate': -2, 'nodes': nodes}
                    else:
                        out[move.uci()] = {
                            'cp': (200 - idx * 90) if board.turn else (-200 + idx * 90),
                            'nodes': nodes,
                        }
                return out
            # Make ply 13 -> after ply 14 a new opponent mate (triggers mate-loss Tier 0).
            if ply == 14:
                return {'mate': -2, 'nodes': nodes}
            cp = (60 if ply % 2 == 0 else -60) + (180 if (nodes >= 100000 and ply in (2, 3)) else 0)
            return {'cp': cp, 'nodes': nodes}

        def make_delay(mode, worker_idx):
            def delay(board, nodes, multipv):
                ply = len(board.move_stack)
                if mode == 'fast-worker-0':
                    return 0.001 * (worker_idx + 1)
                if mode == 'fast-worker-2':
                    return 0.001 * (3 - worker_idx)
                return 0.006 if (ply + worker_idx) % 2 == 0 else 0.001
            return delay

        snapshots = []
        for mode in ('fast-worker-0', 'fast-worker-2', 'scrambled'):
            app.CACHE = {}
            engines = [
                DeterministicBudgetEngine(
                    score_fn=score_fn,
                    delay_fn=make_delay(mode, idx),
                )
                for idx in range(3)
            ]
            self._install_pool(engines)
            # Tight cap (2M selective + 2.2M badge = 4.2M) forces frontier exhaustion + skips!
            budget = app.GameExtraBudget(
                total_limit=4_200_000, reliability_mode='selective')
            with patch.object(app, 'opening_for_move', return_value=None):
                result = app.analyse_full_game(
                    pgn, reliability_mode='selective', budget=budget)
            snapshots.append({
                'labels': [lbl['label'] for lbl in result['labels']],
                'skippedChecks': result['profile']['extraBudget']['skippedChecks'],
                'categories': result['profile']['extraBudget']['categories'],
                'totalExtraRequestedNodes': result['profile']['totalExtraRequestedNodes'],
                'totalExtraReportedNodes': result['profile']['totalExtraReportedNodes'],
                'selected100k': result['profile']['reliability']['selected100k'],
                'selected250k': result['profile']['reliability']['selected250k'],
                'skippedBudget': result['profile']['reliability']['skippedBudget'],
                'classChanges': result['profile']['reliability']['classChanges'],
            })

        baseline = snapshots[0]
        self.assertGreater(len(baseline['skippedChecks']), 0)
        for idx, other in enumerate(snapshots[1:], 1):
            self.assertEqual(other, baseline, f'Schedule #{idx} diverged')

    def test_requested_and_reported_nodes_are_tracked_separately(self):
        pgn = '1. e4 e5 2. Nf3 Nc6 *'

        def custom_score_fn(board, nodes, multipv, root_moves):
            legal = sorted(
                list(root_moves) if root_moves is not None else list(board.legal_moves),
                key=lambda m: m.uci(),
            )
            return {
                move.uci(): {
                    'cp': (200 - idx * 80) if board.turn else (-200 + idx * 80),
                    'nodes': 12345 if nodes == 50000 else 67890,
                }
                for idx, move in enumerate(legal)
            }

        engine_with_nodes = DeterministicBudgetEngine(score_fn=custom_score_fn)
        self._install_pool([engine_with_nodes])
        with patch.object(app, 'opening_for_move', return_value=None):
            res_reported = app.analyse_full_game(pgn, reliability_mode='baseline')
        extra = res_reported['profile']['extraBudget']
        great_cat = extra['categories']['great']
        self.assertGreater(great_cat['calls'], 0)
        self.assertEqual(great_cat['requestedNodes'], res_reported['profile']['totalExtraRequestedNodes'])
        self.assertNotEqual(great_cat['requestedNodes'], great_cat['reportedNodes'])
        expected_reported = sum(
            c['nodesReported']
            for c in res_reported['profile']['callDurationsMs']
            if c['phase'].startswith('great')
        )
        self.assertEqual(great_cat['reportedNodes'], expected_reported)

        # Now verify engines that omit 'nodes' record reportedNodes=0 without fallback.
        app.CACHE = {}
        engine_no_nodes = DeterministicBudgetEngine(score_fn=custom_score_fn, omit_nodes=True)
        self._install_pool([engine_no_nodes])
        with patch.object(app, 'opening_for_move', return_value=None):
            res_omitted = app.analyse_full_game(pgn, reliability_mode='baseline')
        extra_omitted = res_omitted['profile']['extraBudget']
        self.assertGreater(extra_omitted['totalExtraRequestedNodes'], 0)
        self.assertEqual(extra_omitted['totalExtraReportedNodes'], 0)
        self.assertEqual(extra_omitted['categories']['great']['reportedNodes'], 0)

    def test_budget_exhaustion_fails_closed_reports_skips_and_never_caches_skipped(self):
        # Sacrifice on 6. Nxf7 requires 500k brilliant search; cap brilliant to 250k -> fail closed!
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 *'

        def score_fn(board, nodes, multipv, root_moves):
            legal = sorted(
                list(root_moves) if root_moves is not None else list(board.legal_moves),
                key=lambda m: m.uci(),
            )
            if multipv == 1:
                return {'cp': 20, 'nodes': nodes}
            return {
                move.uci(): {
                    'cp': (200 - idx * 100) if board.turn else (-200 + idx * 100),
                    'nodes': nodes,
                }
                for idx, move in enumerate(legal)
            }

        engine = DeterministicBudgetEngine(score_fn=score_fn)
        self._install_pool([engine])
        budget = app.GameExtraBudget(
            total_limit=12_000_000,
            category_limits={'brilliant': 250_000, 'great': 50_000},
            reliability_mode='baseline',
        )
        with patch.object(app, 'opening_for_move', return_value=None):
            res = app.analyse_full_game(
                pgn, reliability_mode='baseline', budget=budget)

        # Play 11 (index 10): 6. Nxf7 is a qualified sacrifice whose brilliant check needed 1M > 500k.
        sac_label = res['labels'][10]
        self.assertNotEqual(sac_label['label'], 'Brilliant')
        self.assertFalse(sac_label['brilliantDecision']['awarded'])
        self.assertEqual(sac_label['brilliantDecision']['reason'], 'categoryBudgetExhausted')

        # Any Great second verification needing 100k must fail closed on 50k cap.
        great_cats = res['profile']['extraBudget']['categories']['great']
        self.assertLessEqual(great_cats['requestedNodes'], 50_000)
        self.assertGreater(great_cats['skippedChecks'], 0)
        self.assertTrue(all(lbl['label'] != 'Great' for lbl in res['labels']))

        skipped = res['profile']['extraBudget']['skippedChecks']
        self.assertGreater(len(skipped), 0)
        self.assertTrue(any(
            s['category'] == 'brilliant' and s['reason'] == 'categoryBudgetExhausted'
            for s in skipped
        ))

        # Critically: skipped candidate searches MUST NOT be stored in CACHE!
        for key, value in app.CACHE.items():
            if '|candidate-multipv' in key:
                self.assertTrue(value.get('completed'), f'Skipped/incomplete result polluted cache: {key}')

    def test_priority_tier_order_under_tight_badge_pool(self):
        # Ply 1..10 contain ordinary moves, ply 11 (6. Nxf7) is Tier 1 qualified sacrifice,
        # ply 12 (6... Kxf7) -> suppose ply 13/14 creates a new opponent mate (Tier 0 mate-loss).
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 7. Qf3+ Ke6 *'

        def score_fn(board, nodes, multipv, root_moves):
            ply = len(board.move_stack)
            legal = sorted(
                list(root_moves) if root_moves is not None else list(board.legal_moves),
                key=lambda m: m.uci(),
            )
            if multipv > 1:
                out = {}
                for idx, move in enumerate(legal):
                    if ply == 13 and move.uci() == 'f7e6':
                        out[move.uci()] = {'mate': 2, 'nodes': nodes}
                    elif ply == 13:
                        out[move.uci()] = {'cp': 0, 'nodes': nodes}
                    else:
                        out[move.uci()] = {
                            'cp': (220 - idx * 90) if board.turn else (-220 + idx * 90),
                            'nodes': nodes,
                        }
                return out
            if ply == 14:
                return {'mate': 2, 'nodes': nodes}
            return {'cp': 0, 'nodes': nodes}

        engines = [DeterministicBudgetEngine(score_fn=score_fn) for _ in range(3)]
        self._install_pool(engines)
        # Allow 2,000,000 badge pool (enough for Tier 0 mate-loss at ply 14, NOT enough for
        # Tier 3 great checks at earlier plies 1..10 if they ran in chronological ply order!).
        budget = app.GameExtraBudget(
            total_limit=2_000_000,
            selective_limit=0,
            reliability_mode='baseline',
        )
        with patch.object(app, 'opening_for_move', return_value=None):
            res = app.analyse_full_game(
                pgn, reliability_mode='baseline', budget=budget)

        extra = res['profile']['extraBudget']
        # Tier 0 mate-loss (at ply 14, near end of game) ran and got full 2M budget BEFORE ply 1..10!
        self.assertGreater(extra['categories']['mate-loss']['requestedNodes'], 0)
        self.assertEqual(extra['categories']['mate-loss']['skippedChecks'], 0)
        self.assertTrue(res['labels'][13]['mateLossDecision']['applied'])
        # Tier 3 great checks at early plies were deferred and skipped because Tier 0 consumed the 2M pool.
        self.assertGreater(extra['categories']['great']['skippedChecks'], 0)

    def test_demand_gated_budget_runs_tier2_sacrifices_in_parallel_under_12m_cap(self):
        # ex9 sequence contains multiple Tier-2 recovery-candidate plies (4.65M worst-case each),
        # which previously serialized under 10M badge pool; demand-gated must run >=2 in parallel!
        pgn = '1. e3 e5 2. Nc3 d6 3. f4 Qf6 4. fxe5 dxe5 5. Nf3 c6 6. Bc4 b5 7. Bb3 a5 8. a3 Be6 *'

        tracker_lock = threading.Lock()
        state = {'active': 0, 'max_active': 0}

        class TrackingParallelEngine:
            def analyse(self, board, limit, *, multipv=1, root_moves=None):
                is_badge = multipv > 1
                if is_badge:
                    with tracker_lock:
                        state['active'] += 1
                        state['max_active'] = max(state['max_active'], state['active'])
                try:
                    if is_badge:
                        time.sleep(0.04)
                    legal = sorted(
                        list(root_moves) if root_moves is not None else list(board.legal_moves),
                        key=lambda m: m.uci(),
                    )
                    return [
                        _make_info(
                            m.uci(),
                            cp=(40 - i * 35) if board.turn else (-40 + i * 35),
                            depth=14, multipv=i + 1, nodes=limit.nodes,
                        )
                        for i, m in enumerate(legal[:multipv])
                    ]
                finally:
                    if is_badge:
                        with tracker_lock:
                            state['active'] -= 1

        engines = [TrackingParallelEngine() for _ in range(3)]
        self._install_pool(engines)
        budget = app.GameExtraBudget(total_limit=12_000_000, reliability_mode='selective')
        with patch.object(app, 'opening_for_move', return_value=None):
            res = app.analyse_full_game(pgn, reliability_mode='baseline', budget=budget)

        self.assertEqual(len(res['labels']), 16)
        self.assertGreaterEqual(state['max_active'], 2)
        self.assertEqual(budget.badge_reserved, 0)

    def test_warm_and_cold_candidate_cache_and_tight_category_cap_invariance(self):
        pgn = '1. e3 e5 2. Nc3 d6 3. f4 Qf6 4. fxe5 dxe5 5. Nf3 c6 6. Bc4 b5 7. Bb3 a5 8. a3 Be6 *'

        def score_fn(board, nodes, multipv, root_moves):
            legal = sorted(
                list(root_moves) if root_moves is not None else list(board.legal_moves),
                key=lambda m: m.uci(),
            )
            if multipv == 1:
                return {'cp': 25, 'nodes': nodes}
            return {
                m.uci(): {
                    'cp': (220 - idx * 80) if board.turn else (-220 + idx * 80),
                    'nodes': nodes,
                }
                for idx, m in enumerate(legal)
            }

        def make_delay(mode, widx):
            def delay(board, nodes, multipv):
                ply = len(board.move_stack)
                if mode == 'fast-0':
                    return 0.001 * (widx + 1)
                if mode == 'fast-2':
                    return 0.001 * (3 - widx)
                return 0.005 if (ply + widx) % 2 == 0 else 0.001
            return delay

        for warm_candidate in (False, True):
            snapshots = []
            for mode in ('fast-0', 'fast-2', 'scrambled'):
                app.CACHE = {}
                if warm_candidate:
                    # Warm one brilliant snapshot on ply 7 (fxe5)
                    b = chess.Board()
                    for u in ('e2e3', 'e7e5', 'b1c3', 'd7d6', 'f2f4', 'd8f6'):
                        b.push_uci(u)
                    warm_snap = {
                        'completed': True, 'budgetNodes': 500000, 'depth': 14,
                        'nodesReported': 500000,
                        'candidates': [
                            {'move': m.uci(), 'cp': 200 - idx * 90, 'mate': None, 'depth': 14}
                            for idx, m in enumerate(sorted(b.legal_moves, key=lambda mv: mv.uci())[:3])
                        ],
                    }
                    app.CACHE[app.candidate_cache_key(b, 500000, 3)] = warm_snap
                engines = [
                    DeterministicBudgetEngine(score_fn=score_fn, delay_fn=make_delay(mode, idx))
                    for idx in range(3)
                ]
                self._install_pool(engines)
                budget = app.GameExtraBudget(
                    total_limit=12_000_000,
                    category_limits={'brilliant': 1_500_000, 'great': 250_000},
                    reliability_mode='selective',
                )
                with patch.object(app, 'opening_for_move', return_value=None):
                    res = app.analyse_full_game(
                        pgn, reliability_mode='selective', budget=budget)
                extra = res['profile']['extraBudget']
                self.assertEqual(budget.badge_reserved, 0)
                self.assertTrue(all(v == 0 for v in budget.reserved_by_cat.values()))
                snapshots.append({
                    'labels': [l['label'] for l in res['labels']],
                    'skippedChecks': extra['skippedChecks'],
                    'categories': extra['categories'],
                    'selective': {
                        'selected100k': res['profile']['reliability']['selected100k'],
                        'selected250k': res['profile']['reliability']['selected250k'],
                        'skippedBudget': res['profile']['reliability']['skippedBudget'],
                    },
                })
            for idx, other in enumerate(snapshots[1:], 1):
                self.assertEqual(other, snapshots[0], f'warm={warm_candidate} sched={idx} diverged')

    def test_cancelled_and_failing_worker_releases_reservation_and_never_caches_incomplete(self):
        pgn = '1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 *'

        # Case A: Cancellation wakes waiting worker in try_spend immediately and releases reservations.
        started_event = threading.Event()
        release_event = threading.Event()

        class CancellableStream:
            def __init__(self, infos):
                self._infos = list(infos)

            @property
            def multipv(self):
                return self._infos

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.stop()

            def __iter__(self):
                started_event.set()
                release_event.wait(2.0)
                return iter(self._infos)

            def stop(self):
                release_event.set()

        def iter_stream(infos):
            class DoneStream:
                def __init__(self, items):
                    self._items = list(items)

                @property
                def multipv(self):
                    return self._items

                def __enter__(self):
                    return self

                def __exit__(self, *_):
                    pass

                def __iter__(self):
                    return iter(self._items)

                def stop(self):
                    pass

            return DoneStream(infos)

        class BlockingBadgeEngine:
            def __init__(self):
                self.first_badge_blocked = False
                self._lock = threading.Lock()

            def analysis(self, board, limit, **options):
                multipv = options.get('multipv', 1)
                legal = list(options.get('root_moves') or board.legal_moves)[:multipv]
                infos = [
                    _make_info(m.uci(), cp=200 - i * 80, depth=14, multipv=i + 1, nodes=limit.nodes)
                    for i, m in enumerate(legal)
                ]
                if multipv > 1:
                    with self._lock:
                        if not self.first_badge_blocked:
                            self.first_badge_blocked = True
                            return CancellableStream(infos)
                return iter_stream(infos)

        engines = [BlockingBadgeEngine() for _ in range(3)]
        self._install_pool(engines)
        req_id = 777
        app.advance_request('game', req_id)
        # 2,660,000 keeps Rank 1/2 genuinely waiting in try_spend while Rank 0 holds ~2.65M.
        budget = app.GameExtraBudget(total_limit=2_660_000, reliability_mode='baseline')
        results = []

        def run_game():
            with patch.object(app, 'opening_for_move', return_value=None):
                results.append(app.analyse_full_game(
                    pgn, req_id=req_id, reliability_mode='baseline', budget=budget))

        t = threading.Thread(target=run_game)
        t.start()
        self.assertTrue(started_event.wait(2.0))
        time.sleep(0.05)  # Allow waiting workers to block in try_spend
        t_cancel = time.perf_counter()
        app.cancel_game_request(req_id)
        t.join(2.0)
        elapsed = time.perf_counter() - t_cancel
        self.assertFalse(t.is_alive())
        self.assertLess(elapsed, 0.5)
        self.assertTrue(results[0].get('stale'))
        self.assertEqual(budget.badge_reserved, 0)
        self.assertTrue(all(v == 0 for v in budget.reserved_by_cat.values()))
        # Interrupted/cancelled candidate searches must not be cached.
        self.assertFalse(any('|candidate-multipv' in k for k in app.CACHE))

        # Case B: EngineError or budget exhaustion on rank 0 settles reservation and never caches incomplete!
        app.CACHE = {}
        app.advance_request('game', 778)

        class FlakyFirstBadgeEngine:
            def __init__(self, idx):
                self.idx = idx

            def analyse(self, board, limit, *, multipv=1, root_moves=None):
                legal = sorted(
                    list(root_moves) if root_moves is not None else list(board.legal_moves),
                    key=lambda m: m.uci(),
                )
                if multipv > 1 and len(board.move_stack) == 10:
                    raise chess.engine.EngineError('boom')
                return [
                    _make_info(m.uci(), cp=30 - i * 10, depth=14, multipv=i + 1, nodes=limit.nodes)
                    for i, m in enumerate(legal[:multipv])
                ]

        flaky = [FlakyFirstBadgeEngine(i) for i in range(3)]
        self._install_pool(flaky)
        budget_b = app.GameExtraBudget(total_limit=300_000, reliability_mode='baseline')
        with patch.object(app, 'opening_for_move', return_value=None):
            res_b = app.analyse_full_game(
                pgn, req_id=778, reliability_mode='baseline', budget=budget_b)
        self.assertEqual(len(res_b['labels']), 12)
        self.assertEqual(budget_b.badge_reserved, 0)
        errored_board = chess.Board()
        for uci in ('e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4', 'g8f6', 'f3g5', 'd7d5', 'e4d5', 'f6d5'):
            errored_board.push_uci(uci)
        self.assertNotIn(app.candidate_cache_key(errored_board, app.BRILLIANT_ANALYSIS_NODES, 3), app.CACHE)
        for key, value in app.CACHE.items():
            if '|candidate-multipv' in key:
                self.assertTrue(value.get('completed'), f'Incomplete snapshot cached: {key}')


if __name__ == '__main__':
    unittest.main()
