import gc
import io
import json
import os
import re
import sys
import threading
import csv
import math
import time
import queue
import hashlib
import heapq
import socket
import shutil
import urllib.parse
import urllib.request
import unicodedata
from html.parser import HTMLParser
from collections import OrderedDict, deque
from collections.abc import Mapping, MutableMapping
from contextlib import contextmanager
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import chess
import chess.pgn
import chess.engine

ROOT = Path(__file__).resolve().parent
ECO_DIR = ROOT / 'data' / 'eco'
ANALYSIS_ENGINE_LOCK = threading.Lock()
LIVE_ENGINE_LOCK = threading.Lock()
ENGINE_STATE_LOCK = threading.Lock()
FULL_GAME_ANALYSIS_LOCK = threading.Lock()
CACHE_LOCK = threading.Lock()
ANALYSIS_ENGINE = None
ANALYSIS_ENGINES = []
ANALYSIS_ENGINE_LOCKS = []
_THREAD_ANALYSIS_WORKER = threading.local()
LIVE_ENGINE = None
ACTIVE_ENGINE_ID = None
STOCKFISH_VERSION = 19
LIVE_ENGINE_CONFIG = {'Threads': 2, 'Hash': 128}
ANALYSIS_WORKERS = int(os.environ.get('CHESS_ANALYSIS_WORKERS', '3'))
ANALYSIS_THREADS = int(os.environ.get('CHESS_ANALYSIS_THREADS', '2'))
ANALYSIS_POOL_IDLE_SEC = float(os.environ.get('CHESS_ANALYSIS_POOL_IDLE_SEC', '60'))
if ANALYSIS_WORKERS <= 0 or ANALYSIS_THREADS <= 0:
    raise ValueError('CHESS_ANALYSIS_WORKERS and CHESS_ANALYSIS_THREADS must be positive integers')
if ANALYSIS_POOL_IDLE_SEC < 0:
    raise ValueError('CHESS_ANALYSIS_POOL_IDLE_SEC must be nonnegative')
_ANALYSIS_POOL_IDLE_TIMER = None
_ANALYSIS_POOL_IDLE_LOCK = threading.Lock()
_ANALYSIS_POOL_ACTIVE_USERS = 0
ANALYSIS_ENGINE_CONFIG = {'Threads': ANALYSIS_THREADS, 'Hash': 128}
# Backwards-compatible name used by integrations that inspect engine settings.
ENGINE_CONFIG = ANALYSIS_ENGINE_CONFIG
ENGINE_CATALOG_PATH = ROOT / 'engines' / 'catalog.json'
ENGINE_CATALOG = json.loads(ENGINE_CATALOG_PATH.read_text(encoding='utf-8'))
ENGINE_ROOT = (ROOT / 'engines').resolve()


def catalog_file_path(relative_path):
    path = (ROOT / relative_path).resolve()
    if ENGINE_ROOT not in path.parents:
        raise ValueError('Engine catalog paths must stay inside the engines folder.')
    return path


ENGINE_SPECS = {
    'stockfish-19': {
        'name': ENGINE_CATALOG['stockfish-19']['name'],
        'kind': 'native',
        'executable': catalog_file_path(ENGINE_CATALOG['stockfish-19']['path']),
        'source': ENGINE_CATALOG['stockfish-19']['release'],
        'license': ENGINE_CATALOG['stockfish-19']['license'],
    },
    'stockfish-19-lite': {
        'name': ENGINE_CATALOG['stockfish-19-lite']['name'],
        'kind': 'node',
        'script': catalog_file_path(ENGINE_CATALOG['stockfish-19-lite']['script']),
        'wasm': catalog_file_path(ENGINE_CATALOG['stockfish-19-lite']['wasm']),
        'source': ENGINE_CATALOG['stockfish-19-lite']['release'],
        'license': ENGINE_CATALOG['stockfish-19-lite']['license'],
    },
}
DEFAULT_ENGINE_ID = 'stockfish-19'
LITE_ENGINE_CONFIG = {'Hash': 64}
FULL_GAME_ANALYSIS_NODES = int(os.environ.get('CHESS_ANALYSIS_NODES', '50000'))
if FULL_GAME_ANALYSIS_NODES <= 0:
    raise ValueError('CHESS_ANALYSIS_NODES must be a positive integer')
EVALUATION_FORMULA_VERSION = 'ep-logistic-160-v1'
RELIABILITY_EXTRA_NODES = int(os.environ.get('CHESS_RELIABILITY_EXTRA_NODES', '2000000'))
if RELIABILITY_EXTRA_NODES < 0:
    raise ValueError('CHESS_RELIABILITY_EXTRA_NODES must be nonnegative')


def _optional_nonnegative_int_env(name):
    raw = os.environ.get(name, '').strip()
    if not raw or raw.lower() in ('none', 'off', 'disabled'):
        return None
    value = int(raw)
    if value < 0:
        raise ValueError(f'{name} must be nonnegative')
    return value


GAME_EXTRA_NODES_BUDGET = _optional_nonnegative_int_env('CHESS_GAME_EXTRA_NODES')
GREAT_GAME_MAX_NODES = _optional_nonnegative_int_env('CHESS_GREAT_GAME_MAX_NODES')
BRILLIANT_GAME_MAX_NODES = _optional_nonnegative_int_env('CHESS_BRILLIANT_GAME_MAX_NODES')
BRILLIANT_RECOVERY_GAME_MAX_NODES = _optional_nonnegative_int_env(
    'CHESS_BRILLIANT_RECOVERY_GAME_MAX_NODES')
MATE_LOSS_GAME_MAX_NODES = _optional_nonnegative_int_env('CHESS_MATE_LOSS_GAME_MAX_NODES')

EXTRA_BUDGET_CATEGORIES = (
    'selective',
    'mate-loss',
    'brilliant',
    'brilliant-recovery',
    'great',
)
EXTRA_BUDGET_PRIORITY_ORDER = (
    'mate-loss',
    'brilliant-qualified',
    'brilliant-recovery-candidate',
    'great',
)


class TaskBudgetHandle:
    """Per-ply reservation token held while a classification worker runs."""

    def __init__(self, rank, mode, reserved_by_cat):
        self.rank = rank
        self.mode = mode  # 'unbounded' | 'demand'
        self.remaining_reserved = dict(reserved_by_cat)


class GameExtraBudget:
    """Thread-safe game-level extra node cap, demand-gated reservation, and audit ledger."""

    def __init__(self, *, total_limit=None, selective_limit=None,
                 category_limits=None, reliability_mode='selective'):
        self.total_limit = total_limit
        base_selective = (RELIABILITY_EXTRA_NODES if selective_limit is None
                          else selective_limit)
        if reliability_mode == 'selective':
            self.selective_reserved = (
                min(total_limit, base_selective)
                if total_limit is not None else base_selective)
        else:
            self.selective_reserved = 0
        self.badge_pool_limit = (
            max(0, total_limit - self.selective_reserved)
            if total_limit is not None else None)
        defaults = {
            'selective': self.selective_reserved,
            'mate-loss': MATE_LOSS_GAME_MAX_NODES,
            'brilliant': BRILLIANT_GAME_MAX_NODES,
            'brilliant-recovery': BRILLIANT_RECOVERY_GAME_MAX_NODES,
            'great': GREAT_GAME_MAX_NODES,
        }
        if category_limits:
            for key, value in category_limits.items():
                if key in defaults:
                    defaults[key] = value
        self.category_limits = defaults
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._thread_local = threading.local()
        self.calls = {cat: 0 for cat in EXTRA_BUDGET_CATEGORIES}
        self.requested = {cat: 0 for cat in EXTRA_BUDGET_CATEGORIES}
        self.reported = {cat: 0 for cat in EXTRA_BUDGET_CATEGORIES}
        self.skipped_counts = {cat: 0 for cat in EXTRA_BUDGET_CATEGORIES}
        self.reserved_by_cat = {cat: 0 for cat in EXTRA_BUDGET_CATEGORIES}
        self.badge_reserved = 0
        self.badge_spent = 0
        self.skipped_checks = []
        self._unsettled = {}
        self._wave_aborted = False

    def has_badge_caps(self):
        return self.badge_pool_limit is not None or any(
            self.category_limits[cat] is not None
            for cat in ('mate-loss', 'brilliant', 'brilliant-recovery', 'great'))

    def selective_limit(self):
        return self.category_limits['selective']

    def _recompute_reserved_locked(self):
        totals = {cat: 0 for cat in EXTRA_BUDGET_CATEGORIES}
        for rem in self._unsettled.values():
            for cat, val in rem.items():
                if val > 0:
                    totals[cat] = totals.get(cat, 0) + val
        self.reserved_by_cat = totals
        self.badge_reserved = sum(
            totals[cat]
            for cat in ('mate-loss', 'brilliant', 'brilliant-recovery', 'great'))

    def begin_wave(self, ordered_tasks):
        with self._cond:
            self._wave_aborted = False
            self._unsettled = {
                rank: {cat: int(val) for cat, val in worst.items() if val > 0}
                for rank, _, worst in ordered_tasks
            }
            self._recompute_reserved_locked()
            self._cond.notify_all()

    def reset_wave_ranks(self):
        with self._cond:
            self._wave_aborted = False
            self._unsettled.clear()
            self._recompute_reserved_locked()
            self._cond.notify_all()

    def try_start_task(self, rank, worst_by_cat):
        with self._cond:
            if not self.has_badge_caps():
                return TaskBudgetHandle(rank, 'unbounded', {})
            if rank not in self._unsettled:
                self._unsettled[rank] = {
                    cat: int(val) for cat, val in worst_by_cat.items() if val > 0
                }
                self._recompute_reserved_locked()
            return TaskBudgetHandle(rank, 'demand', self._unsettled.get(rank, {}))

    def release_categories(self, categories):
        handle = getattr(self._thread_local, 'handle', None)
        if handle is None or handle.mode == 'unbounded':
            return
        with self._cond:
            rem = self._unsettled.get(handle.rank)
            if not rem:
                return
            changed = False
            for cat in categories:
                if rem.pop(cat, 0) > 0:
                    changed = True
            if changed:
                self._recompute_reserved_locked()
                self._cond.notify_all()

    def settle_task(self, handle):
        if handle is None or handle.mode == 'unbounded':
            return
        with self._cond:
            if handle.rank in self._unsettled:
                del self._unsettled[handle.rank]
                self._recompute_reserved_locked()
            handle.remaining_reserved.clear()
            self._cond.notify_all()

    def abort_wave(self):
        with self._cond:
            self._wave_aborted = True
            self._unsettled.clear()
            self._recompute_reserved_locked()
            self._cond.notify_all()

    def wake_waiters(self):
        with self._cond:
            self._cond.notify_all()

    @contextmanager
    def bind_handle(self, handle):
        previous = getattr(self._thread_local, 'handle', None)
        self._thread_local.handle = handle
        try:
            yield
        finally:
            if previous is None:
                if hasattr(self._thread_local, 'handle'):
                    del self._thread_local.handle
            else:
                self._thread_local.handle = previous

    def _record_skip_locked(self, category, reason, nodes, *, ply=None, fen=None):
        self.skipped_counts[category] += 1
        self.skipped_checks.append({
            'ply': ply,
            'category': category,
            'reason': reason,
            'nodesRequested': int(nodes),
            'fen': fen,
        })

    def try_spend(self, category, nodes, *, ply=None, fen=None,
                  req_id=None, request_scope='game'):
        with self._cond:
            while True:
                if (self._wave_aborted
                        or (req_id is not None
                            and not request_is_current(request_scope, req_id))):
                    return False, 'stale'

                handle = getattr(self._thread_local, 'handle', None)
                if handle is not None and handle.mode != 'unbounded':
                    rank = handle.rank
                    earlier_cat_rem = 0
                    earlier_badge_rem = 0
                    for other_rank, rem in self._unsettled.items():
                        if other_rank < rank:
                            earlier_cat_rem += rem.get(category, 0)
                            earlier_badge_rem += sum(rem.values())
                else:
                    earlier_cat_rem = 0
                    earlier_badge_rem = 0

                cat_cap = self.category_limits.get(category)
                if cat_cap is not None and self.requested[category] + nodes > cat_cap:
                    self._record_skip_locked(
                        category, 'categoryBudgetExhausted', nodes, ply=ply, fen=fen)
                    return False, 'categoryBudgetExhausted'

                if category != 'selective' and self.badge_pool_limit is not None:
                    if self.badge_spent + nodes > self.badge_pool_limit:
                        if (cat_cap is not None
                                and self.requested[category] + earlier_cat_rem + nodes > cat_cap):
                            self._cond.wait(timeout=0.02)
                            continue
                        self._record_skip_locked(
                            category, 'totalBudgetExhausted', nodes, ply=ply, fen=fen)
                        return False, 'totalBudgetExhausted'

                cat_ok = (cat_cap is None or
                          self.requested[category] + earlier_cat_rem + nodes <= cat_cap)
                total_ok = (category == 'selective' or
                            self.badge_pool_limit is None or
                            self.badge_spent + earlier_badge_rem + nodes <= self.badge_pool_limit)
                if cat_ok and total_ok:
                    if handle is not None and handle.rank in self._unsettled:
                        rem = self._unsettled[handle.rank]
                        cur = rem.get(category, 0)
                        if cur > 0:
                            nxt = cur - nodes
                            if nxt > 0:
                                rem[category] = nxt
                            else:
                                rem.pop(category, None)
                            self._recompute_reserved_locked()
                            self._cond.notify_all()
                    self.calls[category] += 1
                    self.requested[category] += nodes
                    if category != 'selective':
                        self.badge_spent += nodes
                    return True, None

                self._cond.wait(timeout=0.02)

    def record_reported(self, category, reported_nodes):
        if not reported_nodes:
            return
        with self._lock:
            self.reported[category] += int(reported_nodes)

    def record_selective_call(self, requested, reported):
        with self._lock:
            self.calls['selective'] += 1
            self.requested['selective'] += int(requested)
            if reported:
                self.reported['selective'] += int(reported)

    def record_selective_skip(self, *, ply=None, nodes=0, fen=None,
                              reason='selectiveBudgetExhausted'):
        with self._lock:
            self._record_skip_locked('selective', reason, nodes, ply=ply, fen=fen)

    def summary(self):
        with self._lock:
            badge_cats = ('mate-loss', 'brilliant', 'brilliant-recovery', 'great')
            total_req = sum(self.requested.values())
            total_rep = sum(self.reported.values())
            badge_req = sum(self.requested[c] for c in badge_cats)
            badge_rep = sum(self.reported[c] for c in badge_cats)
            skipped = sorted(
                self.skipped_checks,
                key=lambda item: (
                    item['ply'] if item['ply'] is not None else -1,
                    item['category'],
                    item['nodesRequested'],
                    item['reason'],
                    item['fen'] or '',
                ),
            )
            return {
                'enabled': self.has_badge_caps() or self.total_limit is not None,
                'totalExtraNodesLimit': self.total_limit,
                'selectiveReservedNodes': self.selective_reserved,
                'badgePoolLimit': self.badge_pool_limit,
                'priorityOrder': list(EXTRA_BUDGET_PRIORITY_ORDER),
                'totalExtraRequestedNodes': total_req,
                'totalExtraReportedNodes': total_rep,
                'badgeRequestedNodes': badge_req,
                'badgeReportedNodes': badge_rep,
                'categories': {
                    cat: {
                        'limitNodes': self.category_limits[cat],
                        'calls': self.calls[cat],
                        'requestedNodes': self.requested[cat],
                        'reportedNodes': self.reported[cat],
                        'skippedChecks': self.skipped_counts[cat],
                    }
                    for cat in EXTRA_BUDGET_CATEGORIES
                },
                'skippedChecks': skipped,
            }
VERIFICATION_BUDGETS = (100000, 250000)
RELIABILITY_ITERATIONS = 5
_reliability_log_setting = os.environ.get(
    'CHESS_RELIABILITY_LOG', '')
RELIABILITY_LOG_PATH = (Path(_reliability_log_setting)
                        if _reliability_log_setting else None)
RELIABILITY_LOG_LOCK = threading.Lock()
LIVE_ANALYSIS_MS = int(os.environ.get('CHESS_LIVE_ANALYSIS_MS', '900'))
if LIVE_ANALYSIS_MS <= 0:
    raise ValueError('CHESS_LIVE_ANALYSIS_MS must be a positive integer')
CACHE_MAX_ENTRIES = int(os.environ.get('CHESS_CACHE_MAX_ENTRIES', '4096'))
CACHE_MAX_BYTES = int(os.environ.get('CHESS_CACHE_MAX_BYTES', str(32 * 1024 * 1024)))
if CACHE_MAX_ENTRIES <= 0:
    raise ValueError('CHESS_CACHE_MAX_ENTRIES must be a positive integer')
if CACHE_MAX_BYTES <= 0:
    raise ValueError('CHESS_CACHE_MAX_BYTES must be a positive integer')


def _estimate_cache_bytes(obj, _depth=0):
    """Fast recursive memory estimator for JSON-like cache entries."""
    if _depth > 8:
        return sys.getsizeof(obj)
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        next_depth = _depth + 1
        for k, v in obj.items():
            size += _estimate_cache_bytes(k, next_depth)
            size += _estimate_cache_bytes(v, next_depth)
    elif isinstance(obj, (list, tuple, set)):
        next_depth = _depth + 1
        for item in obj:
            size += _estimate_cache_bytes(item, next_depth)
    return size


class BoundedLRUCache(MutableMapping):
    """Thread-safe LRU cache bounded by both entry count and estimated bytes."""

    def __init__(self, max_entries=4096, max_bytes=32 * 1024 * 1024):
        self._max_entries = int(max_entries)
        self._max_bytes = int(max_bytes)
        self._lock = threading.RLock()
        self._data = OrderedDict()
        self._entry_bytes = {}
        self._total_bytes = 0
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._sets = 0
        self._oversized_skips = 0

    def __getitem__(self, key):
        with self._lock:
            if key not in self._data:
                self._misses += 1
                raise KeyError(key)
            self._hits += 1
            self._data.move_to_end(key)
            return self._data[key]

    def get(self, key, default=None):
        with self._lock:
            if key not in self._data:
                self._misses += 1
                return default
            self._hits += 1
            self._data.move_to_end(key)
            return self._data[key]

    def __setitem__(self, key, value):
        est = _estimate_cache_bytes(key) + _estimate_cache_bytes(value)
        with self._lock:
            if est > self._max_bytes:
                self._oversized_skips += 1
                if key in self._data:
                    self._total_bytes -= self._entry_bytes.pop(key, 0)
                    del self._data[key]
                return
            if key in self._data:
                self._total_bytes -= self._entry_bytes.pop(key, 0)
                self._data.move_to_end(key)
            self._data[key] = value
            self._entry_bytes[key] = est
            self._total_bytes += est
            self._sets += 1
            while (len(self._data) > self._max_entries
                   or (self._total_bytes > self._max_bytes and len(self._data) > 1)):
                evicted_key, _ = self._data.popitem(last=False)
                self._total_bytes -= self._entry_bytes.pop(evicted_key, 0)
                self._evictions += 1

    def __delitem__(self, key):
        with self._lock:
            if key not in self._data:
                raise KeyError(key)
            del self._data[key]
            self._total_bytes -= self._entry_bytes.pop(key, 0)

    def __contains__(self, key):
        with self._lock:
            return key in self._data

    def __iter__(self):
        with self._lock:
            return iter(list(self._data.keys()))

    def __len__(self):
        with self._lock:
            return len(self._data)

    def clear(self):
        with self._lock:
            self._data.clear()
            self._entry_bytes.clear()
            self._total_bytes = 0

    def reset_stats(self):
        with self._lock:
            self._hits = 0
            self._misses = 0
            self._evictions = 0
            self._sets = 0
            self._oversized_skips = 0

    def stats(self):
        with self._lock:
            lookups = self._hits + self._misses
            return {
                'entries': len(self._data),
                'max_entries': self._max_entries,
                'estimated_bytes': self._total_bytes,
                'max_bytes': self._max_bytes,
                'hits': self._hits,
                'misses': self._misses,
                'evictions': self._evictions,
                'sets': self._sets,
                'oversized_skips': self._oversized_skips,
                'hit_rate': round(self._hits / lookups, 4) if lookups else 0.0,
            }


def cache_stats():
    """Return runtime statistics for the active analysis cache."""
    if hasattr(CACHE, 'stats'):
        return CACHE.stats()
    with CACHE_LOCK:
        entries = len(CACHE)
        est_bytes = _estimate_cache_bytes(CACHE)
    return {
        'entries': entries,
        'max_entries': None,
        'estimated_bytes': est_bytes,
        'max_bytes': None,
        'hits': None,
        'misses': None,
        'evictions': 0,
        'sets': None,
        'oversized_skips': 0,
        'hit_rate': None,
    }


def _board_position_key(board):
    """Return FEN, appending draw/repetition state when repetition or 50-move rule applies."""
    fen = board.fen()
    if board.move_stack:
        rep2 = board.is_repetition(2)
        fifty = board.can_claim_fifty_moves()
        if rep2 or fifty:
            return f'{fen}|rep={2 if rep2 else 1}|fifty={int(fifty)}'
    return fen


CACHE = BoundedLRUCache(max_entries=CACHE_MAX_ENTRIES, max_bytes=CACHE_MAX_BYTES)
_CANDIDATE_INFLIGHT_LOCK = threading.Lock()
_CANDIDATE_INFLIGHT = {}
CHESSCOM_AVATAR_CACHE = {}
CHESSCOM_AVATAR_CACHE_LOCK = threading.Lock()
CHESSCOM_AVATAR_REQUEST_LOCK = threading.Lock()
CHESSCOM_GAME_CACHE = {}
CHESSCOM_GAME_CACHE_LOCK = threading.Lock()
CHESSCOM_GAME_REQUEST_LOCK = threading.Lock()
CHESSCOM_MASTER_PLAYER_CACHE = {}
CHESSCOM_MASTER_PLAYER_CACHE_LOCK = threading.Lock()
CHESSCOM_MASTER_PLAYER_REQUEST_LOCK = threading.Lock()
BOOK_MOVES = None
SHUTDOWN_COMPLETE = False
REQUEST_STATE_LOCK = threading.Lock()
LATEST_LIVE_ID = -1
LATEST_GAME_ID = -1
ACTIVE_LIVE_ID = None
ACTIVE_LIVE_ANALYSIS = None
ACTIVE_HELPER_ID = None
ACTIVE_HELPER_ANALYSIS = None
ACTIVE_GAME_ANALYSES = {}
ACTIVE_GAME_BUDGETS = set()
CANCELLED_GAME_IDS = set()
CANCELLED_GAME_ID_ORDER = deque()
MAX_CANCELLED_GAME_IDS = 512

def enable_ansi_terminal():
    """Enable ANSI escape processing in the classic Windows console when possible."""
    if os.name != 'nt':
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        stdout_handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(stdout_handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(stdout_handle, mode.value | 0x0004)
    except (AttributeError, OSError):
        pass


def clear_terminal():
    enable_ansi_terminal()
    print('\033[2J\033[H', end='', flush=True)


def cleanup_runtime(server):
    """Close HTTP and engine resources once, tolerating an already-dead engine."""
    global SHUTDOWN_COMPLETE, ANALYSIS_ENGINE, ANALYSIS_ENGINES
    global ANALYSIS_ENGINE_LOCKS, LIVE_ENGINE
    if SHUTDOWN_COMPLETE:
        return
    SHUTDOWN_COMPLETE = True
    _cancel_analysis_pool_idle_timer()
    try:
        server.shutdown()
    finally:
        try:
            server.server_close()
        finally:
            cancel_active_live()
            cancel_active_helper()
            cancel_all_game_requests()
            with FULL_GAME_ANALYSIS_LOCK:
                with ANALYSIS_ENGINE_LOCK:
                    with LIVE_ENGINE_LOCK:
                        with ENGINE_STATE_LOCK:
                            analysis_engines = list(ANALYSIS_ENGINES)
                            if not analysis_engines and ANALYSIS_ENGINE:
                                analysis_engines = [ANALYSIS_ENGINE]
                            engines = (*analysis_engines, LIVE_ENGINE)
                            ANALYSIS_ENGINE = None
                            ANALYSIS_ENGINES = []
                            ANALYSIS_ENGINE_LOCKS = []
                            LIVE_ENGINE = None
            for engine in engines:
                quit_engine(engine)


def render_startup_status(engine_name, address):
    try:
        print()
        print('\033[1;38;2;238;243;239mchess-mvp\033[0m  Local Chess Analysis')
        print('\033[38;2;120;140;126m────────────────────────────────────\033[0m')
        print(f'\033[38;2;154;205;50mEngine \033[0m  {engine_name}')
        print(f'\033[38;2;99;179;237mServer \033[0m  {address}')
        print('\033[38;2;96;201;126mStatus \033[0m  ● Ready', flush=True)
    except (UnicodeEncodeError, OSError):
        print()
        print('chess-mvp  Local Chess Analysis')
        print('------------------------------------')
        print(f'Engine   {engine_name}')
        print(f'Server   {address}')
        print('Status   Ready', flush=True)

def render_startup_terminal(engine_name, address):
    render_startup_status(engine_name, address)


# Custom Great policy, derived from the user's examples, not a Chess.com algorithm.
GREAT_GROUP_TOLERANCE_EP = 0.05
GREAT_GROUP_MIN_GAP_EP = 0.05
GREAT_GROUP_MAX_SIZE = 2
GREAT_ANALYSIS_NODES = 50000
GREAT_VERIFICATION_NODES = 100000
GREAT_MIN_OPPORTUNITY_GAIN_EP = 0.10
GREAT_CRITICAL_MIN_GAP_EP = 0.10
GREAT_RULE = 'custom-ep-dual-gate-group-v3'
SEE_MAX_NODES = 10000
BRILLIANT_SEE_MAX_NODES = 50000
BRILLIANT_ANALYSIS_NODES = 500000
BRILLIANT_RULE = 'custom-quality-aware-sacrifice-v4'
BRILLIANT_RECOVERY_MAX_NODES = 2000000
MATE_LOSS_RULE = 'custom-position-mate-loss-v1'
MATE_LOSS_SEARCH_NODES = 500000
MATE_LOSS_VERIFY_NODES = 1000000
MATE_LOSS_MAX_NODES = 2000000

# Expected-points losses are rating-independent.
CLASSIFICATION = {
    'ep_k': 160.0,
    'best_ep_loss': 0.005,
    'excellent_ep_loss': 0.02,
    'good_ep_loss': 0.05,
    'inaccuracy_ep_loss': 0.10,
    'mistake_ep_loss': 0.20,
    'near_best_ep_loss': 0.02,
    'best_consistency_tolerance': 0.02,
    'brilliant_max_ep_loss': 0.01,
    'brilliant_min_after_ep': 0.42,
    'sacrifice_min_value': 100,
    'miss_min_before_ep': 0.70,
    'miss_min_ep_loss': 0.10,
    'miss_max_after_ep': 0.65,
    'miss_min_opportunity_gain': 0.15,
    'great_min_opportunity_gain': GREAT_MIN_OPPORTUNITY_GAIN_EP,
    'mate_loss_min_severity': 0.10,
    'mate_loss_distance_weight': 0.50,
    'mate_crushing_after_ep': 0.85,
}
PIECE_VALUE = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}

def position_key(board):
    return (board.board_fen(), board.turn, board.castling_rights,
            board.ep_square if board.has_legal_en_passant() else None)

ECO_INDEX_SCHEMA_VERSION = 1

def eco_source_hashes(eco_dir=None):
    target_dir = Path(eco_dir) if eco_dir is not None else ECO_DIR
    hashes = {}
    for path in sorted(target_dir.glob('*.tsv')):
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes

def load_book_moves_from_tsv(eco_dir=None):
    """Index the CC0 Lichess ECO lines by position and next UCI move from raw TSV files."""
    target_dir = Path(eco_dir) if eco_dir is not None else ECO_DIR
    book = {}
    for path in sorted(target_dir.glob('*.tsv')):
        with path.open(encoding='utf-8', newline='') as source:
            for row in csv.DictReader(source, delimiter='\t'):
                game = chess.pgn.read_game(io.StringIO(row['pgn']))
                if not game:
                    continue
                board = game.board()
                for move in game.mainline_moves():
                    key, uci = position_key(board), move.uci()
                    entry = {'eco': row['eco'], 'name': row['name'], 'ply': board.ply() + 1}
                    choices = book.setdefault(key, {})
                    # Prefer the shortest line: at transposition points this is the generic opening name.
                    if (uci not in choices or entry['ply'] < choices[uci]['ply']
                            or (entry['ply'] == choices[uci]['ply'] and len(entry['name']) < len(choices[uci]['name']))):
                        choices[uci] = entry
                    board.push(move)
    return book

def load_book_moves_from_index(eco_dir=None, index_path=None):
    """Load precompiled CC0 ECO JSON index after verifying schema version and TSV SHA-256 hashes."""
    target_dir = Path(eco_dir) if eco_dir is not None else ECO_DIR
    target_index = Path(index_path) if index_path is not None else (target_dir / 'book_index.json')
    if not target_index.is_file():
        return None
    try:
        payload = json.loads(target_index.read_bytes())
        if not isinstance(payload, dict):
            return None
        if payload.get('schema_version') != ECO_INDEX_SCHEMA_VERSION:
            return None
        expected_hashes = payload.get('source_sha256')
        if not isinstance(expected_hashes, dict) or expected_hashes != eco_source_hashes(target_dir):
            return None
        labels = payload['labels']
        entries = payload['entries']
        if not isinstance(labels, list) or not isinstance(entries, list):
            return None
        book = {}
        for fen, turn, castling, ep, moves in entries:
            choices = {}
            for uci, label_idx, ply in moves:
                eco_code, opening_name = labels[label_idx]
                choices[uci] = {'eco': eco_code, 'name': opening_name, 'ply': ply}
            book[(fen, bool(turn), castling, ep)] = choices
        return book
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None

def load_book_moves(eco_dir=None, index_path=None):
    """Load precompiled ECO index if valid, safely falling back to TSV parsing."""
    indexed = load_book_moves_from_index(eco_dir=eco_dir, index_path=index_path)
    if indexed is not None:
        return indexed
    return load_book_moves_from_tsv(eco_dir=eco_dir)

def opening_for_move(board, move_uci):
    global BOOK_MOVES
    if BOOK_MOVES is None:
        BOOK_MOVES = load_book_moves()
    entry = BOOK_MOVES.get(position_key(board), {}).get(move_uci)
    return {'eco': entry['eco'], 'name': entry['name']} if entry else None

def engine_config(engine_id, role='analysis'):
    if engine_id == 'stockfish-19-lite':
        return dict(LITE_ENGINE_CONFIG)
    if engine_id == 'stockfish-19':
        return dict(LIVE_ENGINE_CONFIG if role == 'live' else ANALYSIS_ENGINE_CONFIG)
    raise ValueError('Unknown engine selection.')


def engine_available(engine_id):
    spec = ENGINE_SPECS.get(engine_id)
    if not spec:
        return False, 'Unknown engine selection.'
    if spec['kind'] == 'native':
        if spec['executable'].is_file():
            return True, None
        return False, 'Install the engine files into the project engines folder.'
    if not spec['script'].is_file() or not spec['wasm'].is_file():
        return False, 'Install the engine files into the project engines folder.'
    if not shutil.which('node'):
        return False, 'Node.js is required to run Stockfish 19 Lite.'
    return True, None


def engine_catalog_status():
    status = []
    for engine_id, spec in ENGINE_SPECS.items():
        available, reason = engine_available(engine_id)
        status.append({
            'id': engine_id,
            'name': spec['name'],
            'available': available,
            'reason': reason,
            'selected': engine_id == ACTIVE_ENGINE_ID,
        })
    return status


def engine_command(engine_id):
    spec = ENGINE_SPECS.get(engine_id)
    if spec is None:
        raise ValueError('Unknown engine selection.')
    available, reason = engine_available(engine_id)
    if not available:
        raise ValueError(reason)
    if spec['kind'] == 'native':
        return str(spec['executable'])
    return [shutil.which('node'), str(spec['script'])]


def create_engine(engine_id, config=None):
    if engine_id not in ENGINE_SPECS:
        raise ValueError('Unknown engine selection.')
    candidate = chess.engine.SimpleEngine.popen_uci(
        engine_command(engine_id), timeout=10)
    if not re.search(rf'\bStockfish {STOCKFISH_VERSION}\b', candidate.id.get('name', '')):
        candidate.quit()
        raise ValueError(f'Engine must identify as Stockfish {STOCKFISH_VERSION}.')
    settings = dict(config if config is not None else engine_config(engine_id))
    if isinstance(candidate.options, Mapping):
        if 'UCI_ShowWDL' in candidate.options:
            settings['UCI_ShowWDL'] = True
        settings = {key: value for key, value in settings.items()
                    if key in candidate.options}
    candidate.configure(settings)
    return candidate


def quit_engine(engine):
    if engine is None:
        return
    try:
        engine.quit()
    except chess.engine.EngineTerminatedError:
        # The engine event loop may already have ended during cancellation/shutdown.
        pass


def _cancel_analysis_pool_idle_timer():
    global _ANALYSIS_POOL_IDLE_TIMER
    with _ANALYSIS_POOL_IDLE_LOCK:
        if _ANALYSIS_POOL_IDLE_TIMER is not None:
            _ANALYSIS_POOL_IDLE_TIMER.cancel()
            _ANALYSIS_POOL_IDLE_TIMER = None


def _release_idle_analysis_pool():
    """Shut down idle analysis worker processes while keeping LIVE_ENGINE warm."""
    global ANALYSIS_ENGINE, ANALYSIS_ENGINES, ANALYSIS_ENGINE_LOCKS
    with _ANALYSIS_POOL_IDLE_LOCK:
        if _ANALYSIS_POOL_ACTIVE_USERS > 0:
            return
    if not ANALYSIS_ENGINE_LOCK.acquire(blocking=False):
        _schedule_analysis_pool_idle_shutdown()
        return
    try:
        with ENGINE_STATE_LOCK:
            if _ANALYSIS_POOL_ACTIVE_USERS > 0 or not ANALYSIS_ENGINES:
                return
            if not ACTIVE_ENGINE_ID:
                return
            old_engines = list(ANALYSIS_ENGINES)
            ANALYSIS_ENGINES = []
            ANALYSIS_ENGINE = None
            ANALYSIS_ENGINE_LOCKS = []
    finally:
        ANALYSIS_ENGINE_LOCK.release()
    for engine in old_engines:
        quit_engine(engine)
    gc.collect()


def _schedule_analysis_pool_idle_shutdown():
    global _ANALYSIS_POOL_IDLE_TIMER
    if ANALYSIS_POOL_IDLE_SEC <= 0:
        return
    with _ANALYSIS_POOL_IDLE_LOCK:
        if _ANALYSIS_POOL_IDLE_TIMER is not None:
            _ANALYSIS_POOL_IDLE_TIMER.cancel()
        if _ANALYSIS_POOL_ACTIVE_USERS > 0:
            return
        timer = threading.Timer(ANALYSIS_POOL_IDLE_SEC, _release_idle_analysis_pool)
        timer.daemon = True
        _ANALYSIS_POOL_IDLE_TIMER = timer
        timer.start()


def _ensure_analysis_pool(min_workers=None):
    """Lazily spawn analysis worker processes up to min_workers (default ANALYSIS_WORKERS)."""
    global ANALYSIS_ENGINE, ANALYSIS_ENGINES, ANALYSIS_ENGINE_LOCKS
    target = ANALYSIS_WORKERS if min_workers is None else max(1, min(int(min_workers), ANALYSIS_WORKERS))
    _cancel_analysis_pool_idle_timer()
    with ENGINE_STATE_LOCK:
        engine_id = ACTIVE_ENGINE_ID
        if not engine_id:
            return []
        # Do not override a single engine injected directly by unit tests.
        if ANALYSIS_ENGINE is not None and not ANALYSIS_ENGINES:
            return [ANALYSIS_ENGINE]
        existing = list(ANALYSIS_ENGINES)
        if len(existing) >= target:
            return existing
        needed = target - len(existing)
    cfg = engine_config(engine_id, 'analysis')
    new_candidates = []
    try:
        for _ in range(needed):
            new_candidates.append(create_engine(engine_id, cfg))
    except Exception:
        for candidate in new_candidates:
            quit_engine(candidate)
        raise
    with ENGINE_STATE_LOCK:
        if ACTIVE_ENGINE_ID != engine_id:
            for candidate in new_candidates:
                quit_engine(candidate)
            return list(ANALYSIS_ENGINES)
        if ANALYSIS_ENGINE is not None and not ANALYSIS_ENGINES:
            for candidate in new_candidates:
                quit_engine(candidate)
            return [ANALYSIS_ENGINE]
        ANALYSIS_ENGINES.extend(new_candidates)
        if ANALYSIS_ENGINE is None and ANALYSIS_ENGINES:
            ANALYSIS_ENGINE = ANALYSIS_ENGINES[0]
        while len(ANALYSIS_ENGINE_LOCKS) < len(ANALYSIS_ENGINES):
            ANALYSIS_ENGINE_LOCKS.append(
                ANALYSIS_ENGINE_LOCK if not ANALYSIS_ENGINE_LOCKS else threading.Lock()
            )
        return list(ANALYSIS_ENGINES)


def disconnect_engines():
    """Cancel active work, stop all engine processes, clear cache, and collect garbage."""
    global ANALYSIS_ENGINE, ANALYSIS_ENGINES, ANALYSIS_ENGINE_LOCKS
    global LIVE_ENGINE, ACTIVE_ENGINE_ID
    _cancel_analysis_pool_idle_timer()
    cancel_active_live()
    cancel_active_helper()
    cancel_all_game_requests()
    with FULL_GAME_ANALYSIS_LOCK:
        with ANALYSIS_ENGINE_LOCK:
            with LIVE_ENGINE_LOCK:
                with ENGINE_STATE_LOCK:
                    old_analysis = list(ANALYSIS_ENGINES)
                    if not old_analysis and ANALYSIS_ENGINE:
                        old_analysis = [ANALYSIS_ENGINE]
                    old_engines = (*old_analysis, LIVE_ENGINE)
                    ANALYSIS_ENGINES = []
                    ANALYSIS_ENGINE = None
                    ANALYSIS_ENGINE_LOCKS = []
                    LIVE_ENGINE = None
                    ACTIVE_ENGINE_ID = None
                    with CACHE_LOCK:
                        CACHE.clear()
    for engine in old_engines:
        quit_engine(engine)
    gc.collect()


def connect(engine_id):
    """Switch engines cleanly with zero overlap peak and lazy analysis worker startup."""
    global ANALYSIS_ENGINE, ANALYSIS_ENGINES, ANALYSIS_ENGINE_LOCKS
    global LIVE_ENGINE, ACTIVE_ENGINE_ID
    if engine_id not in ENGINE_SPECS:
        raise ValueError('Choose one of the engines listed in settings.')
    available, reason = engine_available(engine_id)
    if not available:
        raise ValueError(reason)

    _cancel_analysis_pool_idle_timer()
    cancel_active_live()
    cancel_active_helper()
    cancel_all_game_requests()

    # Release old engine processes FIRST so switching never holds 2x engines in RAM.
    with FULL_GAME_ANALYSIS_LOCK:
        with ANALYSIS_ENGINE_LOCK:
            with LIVE_ENGINE_LOCK:
                with ENGINE_STATE_LOCK:
                    old_analysis_engines = list(ANALYSIS_ENGINES)
                    if not old_analysis_engines and ANALYSIS_ENGINE:
                        old_analysis_engines = [ANALYSIS_ENGINE]
                    old_engines = (*old_analysis_engines, LIVE_ENGINE)
                    ANALYSIS_ENGINES = []
                    ANALYSIS_ENGINE = None
                    ANALYSIS_ENGINE_LOCKS = []
                    LIVE_ENGINE = None
                    ACTIVE_ENGINE_ID = None
                    with CACHE_LOCK:
                        CACHE.clear()
    for engine in old_engines:
        quit_engine(engine)
    gc.collect()

    live_candidate = create_engine(engine_id, engine_config(engine_id, 'live'))
    with ENGINE_STATE_LOCK:
        LIVE_ENGINE = live_candidate
        ACTIVE_ENGINE_ID = engine_id
    return {
        'id': engine_id,
        'name': ENGINE_SPECS[engine_id]['name'],
        'analysisWorkers': ANALYSIS_WORKERS,
        'analysisThreads': engine_config(engine_id).get('Threads', 1),
        'lazyAnalysisPool': True,
    }

def chesscom_avatar_url(value):
    """Accept only trusted Chess.com CDN HTTPS image URLs with strict validation."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or '\\' in value or any(ord(ch) < 32 for ch in value):
        return None
    try:
        url = urllib.parse.urlsplit(value)
        port = url.port
    except ValueError:
        return None
    if (url.scheme != 'https'
            or (url.hostname or '').lower() != 'images.chesscomfiles.com'
            or url.username or url.password
            or port not in (None, 443)
            or '..' in urllib.parse.unquote(url.path).split('/')
            or not any(url.path.startswith(f'/uploads/v1/{kind}/')
                       for kind in ('user', 'master_player'))
            or Path(url.path).suffix.lower() not in {'.jpg', '.jpeg', '.png', '.webp'}):
        return None
    return value

def chesscom_link(value):
    if not isinstance(value, str):
        return None
    try:
        url = urllib.parse.urlsplit(value.strip())
        port = url.port
    except ValueError:
        return None
    return url if (url.scheme == 'https' and url.hostname in {'chess.com', 'www.chess.com'}
                   and not url.username and not url.password and port in (None, 443)) else None

def chesscom_master_game_id(value):
    link = chesscom_link(value)
    if not link:
        return None
    match = re.fullmatch(r'/(?:[a-z]{2}/)?games/view/([1-9][0-9]{0,18})/?', link.path, re.I)
    return int(match.group(1)) if match else None

def chesscom_pgn_profile_username(value):
    if not isinstance(value, str):
        return None
    url = chesscom_link(value)
    if not url:
        return None
    parts = url.path.strip('/').split('/')
    if len(parts) != 2 or parts[0].lower() not in {'member', 'profile'}:
        return None
    username = urllib.parse.unquote(parts[1])
    return username if re.fullmatch(r'[A-Za-z0-9_-]{1,30}', username) else None

def parse(pgn):
    game = chess.pgn.read_game(io.StringIO(pgn))
    if not game or game.errors:
        raise ValueError('Invalid PGN: ' + str(game.errors[0] if game and game.errors else 'empty input'))
    site = (game.headers.get('Site', '') or '').strip()
    link = (game.headers.get('Link', '') or '').strip()
    master_game_id = chesscom_master_game_id(link)
    players = {}
    chesscom_player_data = False
    for color, name_key, rating_key, avatar_keys, url_key, fallback in (
            ('white', 'White', 'WhiteElo', ('WhiteAvatar', 'WhiteImage', 'WhitePhoto', 'WhitePicture'), 'WhiteUrl', 'Beyaz'),
            ('black', 'Black', 'BlackElo', ('BlackAvatar', 'BlackImage', 'BlackPhoto', 'BlackPicture'), 'BlackUrl', 'Siyah')):
        name = (game.headers.get(name_key, '') or '').strip()
        rating = (game.headers.get(rating_key, '') or '').strip()
        player_url = (game.headers.get(url_key, '') or '').strip()
        embedded_avatar = chesscom_avatar_url(player_url)
        profile_username = chesscom_pgn_profile_username(player_url)
        chesscom_player_data |= bool(embedded_avatar or profile_username)
        avatar = next(
            (validated for key in avatar_keys
             if (validated := chesscom_avatar_url(game.headers.get(key, '')))),
            None,
        ) or embedded_avatar
        players[color] = {
            'name': fallback if name in ('', '?', '*') else name,
            'rating': rating if rating.isdigit() else None,
            'avatar': avatar,
            'username': profile_username or name,
        }
    board = game.board()
    if not board.is_valid():
        raise ValueError('Invalid starting position')
    positions, moves = [board.fen()], []
    for move in game.mainline_moves():
        moves.append({'san': board.san(move), 'uci': move.uci(), 'color': 'w' if board.turn else 'b', 'number': board.fullmove_number})
        board.push(move)
        positions.append(board.fen())
    source = 'chess.com' if 'chess.com' in site.casefold() or chesscom_link(link) or chesscom_player_data else None
    return {'positions': positions, 'moves': moves, 'players': players, 'source': source,
            'chesscomGameId': master_game_id}

def chesscom_player_avatar(username):
    username = (username or '').strip()
    if (not re.fullmatch(r'[A-Za-z0-9_-]{1,30}', username)
            or username.casefold() in {'anonymous', 'player', 'user', 'computer'}):
        return None

    cache_key = username.casefold()
    now = time.monotonic()
    with CHESSCOM_AVATAR_CACHE_LOCK:
        cached = CHESSCOM_AVATAR_CACHE.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]

    with CHESSCOM_AVATAR_REQUEST_LOCK:
        now = time.monotonic()
        with CHESSCOM_AVATAR_CACHE_LOCK:
            cached = CHESSCOM_AVATAR_CACHE.get(cache_key)
            if cached and cached[0] > now:
                return cached[1]

        ttl = 60
        avatar = None
        try:
            encoded_username = urllib.parse.quote(username, safe='')
            request = urllib.request.Request(
                f'https://api.chess.com/pub/player/{encoded_username}',
                headers={
                    'Accept': 'application/json',
                    'User-Agent': 'ChessMVP/1.0 (local PGN analysis app)',
                },
            )
            with urllib.request.urlopen(request, timeout=2.5) as response:
                final_url = urllib.parse.urlsplit(response.geturl())
                if final_url.scheme != 'https' or (final_url.hostname or '').lower() != 'api.chess.com':
                    raise ValueError('Unexpected Chess.com API redirect')
                profile = json.loads(response.read(256_000).decode('utf-8'))
            raw_avatar = profile.get('avatar') if isinstance(profile, dict) else None
            avatar = chesscom_avatar_url(raw_avatar)
            if avatar:
                ttl = 12 * 60 * 60
            else:
                ttl = 10 * 60
        except Exception:
            ttl = 60

        with CHESSCOM_AVATAR_CACHE_LOCK:
            if len(CHESSCOM_AVATAR_CACHE) >= 512:
                expired = [key for key, value in CHESSCOM_AVATAR_CACHE.items()
                           if value[0] <= time.monotonic()]
                for key in expired:
                    CHESSCOM_AVATAR_CACHE.pop(key, None)
                if len(CHESSCOM_AVATAR_CACHE) >= 512:
                    CHESSCOM_AVATAR_CACHE.pop(next(iter(CHESSCOM_AVATAR_CACHE)))
            CHESSCOM_AVATAR_CACHE[cache_key] = (time.monotonic() + ttl, avatar)
        return avatar

def chesscom_normalized_player_name(value):
    if not isinstance(value, str):
        return ''
    value = re.sub(r'^(?:GM|WGM|IM|WIM|FM|WFM|CM|WCM|NM|WNM)\s+', '', value.strip(), flags=re.I)
    value = re.sub(r'\s+(?:GM|WGM|IM|WIM|FM|WFM|CM|WCM|NM|WNM)$', '', value, flags=re.I)
    value = unicodedata.normalize('NFKD', value.replace(',', ' ')).encode('ascii', 'ignore').decode('ascii')
    return ' '.join(re.findall(r'[a-z0-9]+', value.casefold()))

class ChessComMasterPlayerPageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading = []
        self._in_h1 = False
        self.profile_image = None
        self.named_images = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'h1':
            self._in_h1 = True
        elif tag == 'meta' and attrs.get('property', '').casefold() == 'og:image':
            self.profile_image = chesscom_avatar_url(attrs.get('content')) or self.profile_image
        elif tag == 'img':
            candidates = [attrs.get('src'), attrs.get('data-src')]
            candidates.extend(part.strip().split()[0] for part in (attrs.get('srcset') or '').split(',')
                              if part.strip())
            for candidate in candidates:
                image = chesscom_avatar_url(candidate)
                if image:
                    self.named_images.append((attrs.get('alt', ''), image))

    def handle_endtag(self, tag):
        if tag == 'h1':
            self._in_h1 = False

    def handle_data(self, data):
        if self._in_h1:
            self.heading.append(data)

def chesscom_master_player_slug(name):
    if not isinstance(name, str):
        return None
    name = re.sub(r'^(?:GM|WGM|IM|WIM|FM|WFM|CM|WCM|NM|WNM)\s+', '', name.strip(), flags=re.I)
    name = re.sub(r'\s+(?:GM|WGM|IM|WIM|FM|WFM|CM|WCM|NM|WNM)$', '', name, flags=re.I)
    if ',' in name:
        last, first = name.split(',', 1)
        name = f'{first} {last}'
    normalized = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode('ascii')
    words = re.findall(r'[A-Za-z0-9]+', normalized)
    if not words or len(words) > 8:
        return None
    return '-'.join(word.casefold() for word in words)

def chesscom_master_player_avatar(name):
    """Resolve FIDE-style PGN names through Chess.com's master-player profile pages."""
    slug = chesscom_master_player_slug(name)
    normalized_name = chesscom_normalized_player_name(name)
    if not slug or not normalized_name:
        return None

    now = time.monotonic()
    with CHESSCOM_MASTER_PLAYER_CACHE_LOCK:
        cached = CHESSCOM_MASTER_PLAYER_CACHE.get(slug)
        if cached and cached[0] > now:
            return cached[1]

    with CHESSCOM_MASTER_PLAYER_REQUEST_LOCK:
        now = time.monotonic()
        with CHESSCOM_MASTER_PLAYER_CACHE_LOCK:
            cached = CHESSCOM_MASTER_PLAYER_CACHE.get(slug)
            if cached and cached[0] > now:
                return cached[1]

        avatar, ttl = None, 10 * 60
        try:
            request = urllib.request.Request(
                f'https://www.chess.com/players/{urllib.parse.quote(slug, safe="-")}',
                headers={'User-Agent': 'Mozilla/5.0 (compatible; ChessMVP/1.0)'},
            )
            with urllib.request.urlopen(request, timeout=4) as response:
                if not chesscom_link(response.geturl()):
                    raise ValueError('Unexpected master-player page redirect')
                page = response.read(1_000_001)
            if len(page) > 1_000_000:
                raise ValueError('Master-player page is too large')
            parser = ChessComMasterPlayerPageParser()
            parser.feed(page.decode('utf-8', 'replace'))
            page_name = chesscom_normalized_player_name(''.join(parser.heading))
            if page_name and sorted(page_name.split()) == sorted(normalized_name.split()):
                avatar = next((image for alt, image in parser.named_images
                               if chesscom_normalized_player_name(alt) == page_name), None)
                avatar = avatar or parser.profile_image
                if avatar:
                    ttl = 12 * 60 * 60
        except Exception:
            pass

        with CHESSCOM_MASTER_PLAYER_CACHE_LOCK:
            if len(CHESSCOM_MASTER_PLAYER_CACHE) >= 256:
                expired = [key for key, value in CHESSCOM_MASTER_PLAYER_CACHE.items()
                           if value[0] <= time.monotonic()]
                for key in expired:
                    CHESSCOM_MASTER_PLAYER_CACHE.pop(key, None)
                if len(CHESSCOM_MASTER_PLAYER_CACHE) >= 256:
                    CHESSCOM_MASTER_PLAYER_CACHE.pop(next(iter(CHESSCOM_MASTER_PLAYER_CACHE)))
            CHESSCOM_MASTER_PLAYER_CACHE[slug] = (time.monotonic() + ttl, avatar)
        return avatar

def chesscom_master_game_players(game_id):
    """Read the players attached to one Chess.com master game, with a short cache."""
    if isinstance(game_id, bool) or not isinstance(game_id, int) or not 0 < game_id < 10**19:
        return {}

    now = time.monotonic()
    with CHESSCOM_GAME_CACHE_LOCK:
        cached = CHESSCOM_GAME_CACHE.get(game_id)
        if cached and cached[0] > now:
            return cached[1]

    with CHESSCOM_GAME_REQUEST_LOCK:
        now = time.monotonic()
        with CHESSCOM_GAME_CACHE_LOCK:
            cached = CHESSCOM_GAME_CACHE.get(game_id)
            if cached and cached[0] > now:
                return cached[1]

        result, ttl = {}, 60
        try:
            request = urllib.request.Request(
                f'https://www.chess.com/games/view/{game_id}',
                headers={'User-Agent': 'Mozilla/5.0'},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                if not chesscom_link(response.geturl()):
                    raise ValueError('Unexpected game page redirect')
                page = response.read(1_000_001)
            if len(page) > 1_000_000:
                raise ValueError('Game page is too large')
            html = page.decode('utf-8', 'replace')
            assignment = re.search(r'window\.chesscom\.dailyGame\s*=\s*JSON\.parse\(\s*', html)
            if not assignment:
                raise ValueError('Game details not found')
            encoded, _ = json.JSONDecoder().raw_decode(html[assignment.end():])
            details = json.loads(encoded)
            if not isinstance(details, dict) or details.get('game', {}).get('id') != game_id:
                raise ValueError('Game ID mismatch')
            for side in ('top', 'bottom'):
                player = details.get('players', {}).get(side, {})
                if not isinstance(player, dict):
                    continue
                color = player.get('color')
                avatar = chesscom_avatar_url(player.get('avatarUrl'))
                name = player.get('username')
                if color in ('white', 'black') and avatar and isinstance(name, str):
                    result[color] = {'name': name, 'avatar': avatar}
            ttl = 12 * 60 * 60 if result else 10 * 60
        except Exception:
            result = {}

        with CHESSCOM_GAME_CACHE_LOCK:
            if len(CHESSCOM_GAME_CACHE) >= 256:
                CHESSCOM_GAME_CACHE.pop(next(iter(CHESSCOM_GAME_CACHE)))
            CHESSCOM_GAME_CACHE[game_id] = (time.monotonic() + ttl, result)
        return result

def resolve_chesscom_avatars(players, game_id=None):
    if not isinstance(players, dict):
        players = {}
    missing_avatar = any(not (players.get(color) or {}).get('avatar')
                         for color in ('white', 'black') if isinstance(players.get(color), dict))
    game_players = chesscom_master_game_players(game_id) if missing_avatar else {}
    resolved = {}
    for color in ('white', 'black'):
        player = players.get(color, {})
        player = player if isinstance(player, dict) else {}
        existing_avatar = player.get('avatar')
        game_player = game_players.get(color, {})
        name = player.get('name')
        matching_game_avatar = (game_player.get('avatar') if isinstance(name, str)
                                and ' '.join(name.casefold().split()) ==
                                ' '.join(game_player.get('name', '').casefold().split()) else None)
        resolved[color] = {
            'avatar': existing_avatar or matching_game_avatar or chesscom_player_avatar(
                player.get('username') or name) or chesscom_master_player_avatar(name)
        }
    return {'players': resolved}

def position(data):
    board = chess.Board(data.get('start', chess.STARTING_FEN))
    if not board.is_valid():
        raise ValueError('Invalid position')
    for uci in data.get('moves', []):
        board.push_uci(uci)
    return board

def snapshot(board):
    last_san = None
    last_opening = None
    if len(board.move_stack) > 0:
        move = board.pop()
        last_san = board.san(move)
        last_opening = opening_for_move(board, move.uci())
        board.push(move)
    return {'fen': board.fen(), 'pieces': {chess.square_name(s): p.symbol() for s,p in board.piece_map().items()}, 'legal': [m.uci() for m in board.legal_moves], 'turn': 'White' if board.turn else 'Black', 'check': board.is_check(), 'last_san': last_san, 'last_opening': last_opening}

def request_id_from(data):
    """Return a validated, monotonic request id supplied by the browser."""
    req_id = data.get('id')
    if req_id is None:
        return None
    if isinstance(req_id, bool) or not isinstance(req_id, int) or req_id < 0:
        raise ValueError('Request id must be a non-negative integer')
    return req_id


def _record_cancelled_game_id(req_id):
    """Record an explicitly cancelled game request id while bounding memory."""
    if req_id is None or req_id in CANCELLED_GAME_IDS:
        return
    CANCELLED_GAME_IDS.add(req_id)
    CANCELLED_GAME_ID_ORDER.append(req_id)
    while len(CANCELLED_GAME_ID_ORDER) > MAX_CANCELLED_GAME_IDS:
        oldest = CANCELLED_GAME_ID_ORDER.popleft()
        CANCELLED_GAME_IDS.discard(oldest)


def advance_request(scope, req_id):
    """Make req_id current for scope. Older, out-of-order requests stay stale."""
    global LATEST_LIVE_ID, LATEST_GAME_ID
    if req_id is None:
        return True
    analysis_to_stop = None
    helper_to_stop = None
    games_to_stop = []
    with REQUEST_STATE_LOCK:
        if scope == 'live':
            if req_id < LATEST_LIVE_ID:
                return False
            LATEST_LIVE_ID = req_id
            if ACTIVE_LIVE_ANALYSIS is not None and ACTIVE_LIVE_ID != req_id:
                analysis_to_stop = ACTIVE_LIVE_ANALYSIS
            if ACTIVE_HELPER_ANALYSIS is not None and ACTIVE_HELPER_ID != req_id:
                helper_to_stop = ACTIVE_HELPER_ANALYSIS
        else:
            if req_id < LATEST_GAME_ID or req_id in CANCELLED_GAME_IDS:
                return False
            LATEST_GAME_ID = req_id
            games_to_stop = [
                analysis for rid, analysis in ACTIVE_GAME_ANALYSES.values()
                if rid != req_id
            ]
    if analysis_to_stop is not None:
        try:
            analysis_to_stop.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass
    if helper_to_stop is not None:
        try:
            helper_to_stop.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass
    for game_analysis in games_to_stop:
        try:
            game_analysis.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass
    if scope == 'game':
        _wake_active_game_budgets()
    return True


def request_is_current(scope, req_id):
    if req_id is None:
        return True
    with REQUEST_STATE_LOCK:
        if scope == 'live':
            return req_id == LATEST_LIVE_ID
        return req_id == LATEST_GAME_ID and req_id not in CANCELLED_GAME_IDS


def register_active_live(req_id, analysis):
    """Publish one live search only if it still belongs to the latest request."""
    global ACTIVE_LIVE_ID, ACTIVE_LIVE_ANALYSIS
    with REQUEST_STATE_LOCK:
        if req_id is not None and req_id != LATEST_LIVE_ID:
            return False
        ACTIVE_LIVE_ID = req_id
        ACTIVE_LIVE_ANALYSIS = analysis
        return True


def clear_active_live(req_id, analysis):
    """Clear only the exact search that is finishing; never clear its successor."""
    global ACTIVE_LIVE_ID, ACTIVE_LIVE_ANALYSIS
    with REQUEST_STATE_LOCK:
        if ACTIVE_LIVE_ID == req_id and ACTIVE_LIVE_ANALYSIS is analysis:
            ACTIVE_LIVE_ID = None
            ACTIVE_LIVE_ANALYSIS = None


def cancel_active_live():
    """Stop the currently published live search, if any."""
    with REQUEST_STATE_LOCK:
        analysis = ACTIVE_LIVE_ANALYSIS
    if analysis is not None:
        try:
            analysis.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass


def register_active_helper(req_id, analysis):
    """Publish one live-scoped helper search if its generation is current."""
    global ACTIVE_HELPER_ID, ACTIVE_HELPER_ANALYSIS
    with REQUEST_STATE_LOCK:
        if req_id is not None and req_id != LATEST_LIVE_ID:
            return False
        ACTIVE_HELPER_ID = req_id
        ACTIVE_HELPER_ANALYSIS = analysis
        return True


def clear_active_helper(req_id, analysis):
    global ACTIVE_HELPER_ID, ACTIVE_HELPER_ANALYSIS
    with REQUEST_STATE_LOCK:
        if ACTIVE_HELPER_ID == req_id and ACTIVE_HELPER_ANALYSIS is analysis:
            ACTIVE_HELPER_ID = None
            ACTIVE_HELPER_ANALYSIS = None


def cancel_active_helper():
    with REQUEST_STATE_LOCK:
        analysis = ACTIVE_HELPER_ANALYSIS
    if analysis is not None:
        try:
            analysis.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass


def register_active_game(req_id, analysis):
    """Publish one active game search handle if its generation is current."""
    with REQUEST_STATE_LOCK:
        if req_id is not None and (req_id != LATEST_GAME_ID or req_id in CANCELLED_GAME_IDS):
            return False
        ACTIVE_GAME_ANALYSES[id(analysis)] = (req_id, analysis)
        return True


def clear_active_game(req_id, analysis):
    with REQUEST_STATE_LOCK:
        entry = ACTIVE_GAME_ANALYSES.get(id(analysis))
        if entry is not None and entry[1] is analysis:
            del ACTIVE_GAME_ANALYSES[id(analysis)]


def register_active_game_budget(budget):
    if budget is None:
        return
    with REQUEST_STATE_LOCK:
        ACTIVE_GAME_BUDGETS.add(budget)


def unregister_active_game_budget(budget):
    if budget is None:
        return
    with REQUEST_STATE_LOCK:
        ACTIVE_GAME_BUDGETS.discard(budget)


def _wake_active_game_budgets():
    with REQUEST_STATE_LOCK:
        budgets = list(ACTIVE_GAME_BUDGETS)
    for active_budget in budgets:
        active_budget.wake_waiters()


def cancel_game_request(target_id):
    """Cancel only game searches belonging to target_id without disturbing newer requests."""
    if isinstance(target_id, bool) or not isinstance(target_id, int) or target_id < 0:
        raise ValueError('Cancel targetId must be a non-negative integer')
    with REQUEST_STATE_LOCK:
        _record_cancelled_game_id(target_id)
        to_stop = [
            analysis for rid, analysis in ACTIVE_GAME_ANALYSES.values()
            if rid == target_id
        ]
        latest = LATEST_GAME_ID
        was_current = (target_id == latest)
    for analysis in to_stop:
        try:
            analysis.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass
    _wake_active_game_budgets()
    return {
        'cancelled': bool(was_current or to_stop),
        'stoppedCount': len(to_stop),
        'targetId': target_id,
        'latestGameId': latest,
    }


def cancel_all_game_requests():
    """Stop every currently registered game search handle (for engine switch / shutdown)."""
    with REQUEST_STATE_LOCK:
        if LATEST_GAME_ID >= 0:
            _record_cancelled_game_id(LATEST_GAME_ID)
        to_stop = [analysis for _, analysis in ACTIVE_GAME_ANALYSES.values()]
    for analysis in to_stop:
        try:
            analysis.stop()
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            pass
    _wake_active_game_budgets()
    return len(to_stop)


def live_payload(board, info):
    payload = {}
    if 'depth' in info:
        payload['depth'] = info['depth']
    if 'score' in info:
        score = info['score'].white()
        payload['cp'] = score.score()
        payload['mate'] = score.mate()
    if 'multipv' in info:
        payload['multipv'] = info['multipv']
    if 'pv' in info:
        pvboard = board.copy(stack=False)
        pv_sans = []
        for move in info['pv'][:5]:
            pv_sans.append(pvboard.san(move))
            pvboard.push(move)
        payload['pv'] = ' '.join(pv_sans)
    return payload


def stream_live_analysis(board, req_id, emit):
    """Run one cancellable live search and emit parsed engine updates."""
    if not request_is_current('live', req_id):
        return False
    with LIVE_ENGINE_LOCK:
        if not request_is_current('live', req_id):
            return False
        if not LIVE_ENGINE:
            return False
        with LIVE_ENGINE.analysis(
                board, chess.engine.Limit(time=LIVE_ANALYSIS_MS / 1000),
                multipv=3) as analysis:
            if not register_active_live(req_id, analysis):
                return False
            try:
                for info in analysis:
                    if not request_is_current('live', req_id):
                        analysis.stop()
                        return False
                    payload = live_payload(board, info)
                    if payload:
                        emit(payload)
            finally:
                clear_active_live(req_id, analysis)
    return request_is_current('live', req_id)


def info_snapshot(info):
    """Serialize one completed UCI iteration without retaining chess objects."""
    score = info.get('score')
    white_score = score.white() if score else None
    wdl = info.get('wdl')
    white_wdl = wdl.white() if wdl else None
    pv = info.get('pv', [])
    return {
        'depth': info.get('depth'),
        'seldepth': info.get('seldepth'),
        'nodes': info.get('nodes'),
        'scoreCp': white_score.score() if white_score else None,
        'mate': white_score.mate() if white_score else None,
        'wdl': ([white_wdl.wins, white_wdl.draws, white_wdl.losses]
                if white_wdl else None),
        'lowerbound': bool(info.get('lowerbound')),
        'upperbound': bool(info.get('upperbound')),
        'pvFirstMove': pv[0].uci() if pv else None,
        'pvPrefix': [move.uci() for move in pv[:4]],
        'hashfull': info.get('hashfull'),
        'tbhits': info.get('tbhits'),
    }


def completed_iteration_snapshots(infos):
    """Keep the newest update for each completed depth, capped to the tail."""
    by_depth = {}
    for info in infos:
        depth = info.get('depth')
        if depth is not None and info.get('score') is not None:
            by_depth[depth] = info_snapshot(info)
    return [by_depth[depth] for depth in sorted(by_depth)[-RELIABILITY_ITERATIONS:]]


def result_from_info(board, info, iterations=None):
    score = info['score'].white()
    pvboard = board.copy()
    pv = []
    for move in info.get('pv', [])[:8]:
        pv.append(pvboard.san(move))
        pvboard.push(move)
    return {
        'cp': score.score(),
        'mate': score.mate(),
        'best': info['pv'][0].uci() if info.get('pv') else None,
        'bestSan': pv[0] if pv else '—',
        'pv': ' '.join(pv),
        'depth': info.get('depth', 14),
        'second': None,
        'secondCp': None,
        'secondMate': None,
        'iterations': iterations or [],
        'searchMeta': info_snapshot(info),
    }


def with_second_line(result, info, iterations=None):
    upgraded = dict(result)
    score = info['score'].white() if info else None
    upgraded.update(
        second=info['pv'][0].uci() if info and info.get('pv') else None,
        secondCp=score.score() if score else None,
        secondMate=score.mate() if score else None,
        secondIterations=iterations or [],
        secondSearchMeta=info_snapshot(info) if info else None,
    )
    return upgraded


def terminal_analysis_result(board):
    outcome = board.outcome(claim_draw=True)
    if not outcome:
        return None
    score = ({'cp': None, 'mate': 0,
              'winner': 'w' if outcome.winner else 'b'}
             if outcome.winner is not None else {'cp': 0, 'mate': None})
    result = dict(score, best=None, bestSan='—', pv='', depth=0,
                  terminal=outcome.termination.name)
    result.update(second=None, secondCp=None, secondMate=None)
    return result


def run_analysis_search(board, multipv, root_moves, req_id, request_scope):
    """Run depth-14 work, making live-scoped helper searches cancellable."""
    limit = chess.engine.Limit(depth=14)
    options = {'multipv': multipv}
    if root_moves is not None:
        options['root_moves'] = root_moves

    if request_scope != 'live' or req_id is None:
        return ANALYSIS_ENGINE.analyse(board, limit, **options)

    with ANALYSIS_ENGINE.analysis(board, limit, **options) as analysis:
        if not register_active_helper(req_id, analysis):
            return None
        try:
            analysis.wait()
            if not request_is_current('live', req_id):
                return None
            return analysis.multipv
        finally:
            clear_active_helper(req_id, analysis)


def _single_analysis_key_prefix(board):
    selected_id = ACTIVE_ENGINE_ID or 'unselected'
    selected_config = (engine_config(selected_id)
                       if selected_id in ENGINE_SPECS else ANALYSIS_ENGINE_CONFIG)
    fingerprint = (
        f'engine={selected_id}:sf{STOCKFISH_VERSION}:'
        f't{selected_config.get("Threads", 1)}:'
        f'h{selected_config.get("Hash", 128)}:'
        f'd14:{EVALUATION_FORMULA_VERSION}')
    return f'{fingerprint}|{_board_position_key(board)}'


def analyse(board, multipv=1, req_id=None, request_scope='live'):
    if not request_is_current(request_scope, req_id):
        return {'stale': True}
        
    position_key = _single_analysis_key_prefix(board)
    key = position_key + f'|pv{multipv}'
    primary_key = position_key + '|pv1'
    # Fast-path cache lookup without acquiring ANALYSIS_ENGINE_LOCK.
    with CACHE_LOCK:
        cached = CACHE.get(key)
        if cached is not None:
            return cached
        if multipv == 1:
            cached_pv2 = CACHE.get(position_key + '|pv2')
            if cached_pv2 is not None:
                return cached_pv2
    with ANALYSIS_ENGINE_LOCK:
        if not request_is_current(request_scope, req_id):
            return {'stale': True}
            
        if not ANALYSIS_ENGINE and ACTIVE_ENGINE_ID:
            _ensure_analysis_pool(min_workers=1)
        if not ANALYSIS_ENGINE:
            raise ValueError('Choose an installed engine in Settings before analysing.')
        with CACHE_LOCK:
            cached = CACHE.get(key)
            if cached is not None:
                return cached
            if multipv == 1:
                cached_pv2 = CACHE.get(position_key + '|pv2')
                if cached_pv2 is not None:
                    return cached_pv2
            primary = CACHE.get(primary_key)
            
        result = terminal_analysis_result(board)
        if result:
            pass
        else:
            if multipv >= 2 and primary and primary.get('best'):
                # The primary line is already known. Search only the remaining
                # legal root moves instead of recalculating it with MultiPV=2.
                root_moves = [move for move in board.legal_moves
                              if move.uci() != primary['best']]
                if root_moves:
                    second_infos = run_analysis_search(
                        board, 1, root_moves, req_id, request_scope)
                    if second_infos is None or not request_is_current(
                            request_scope, req_id):
                        return {'stale': True}
                    second = second_infos[0] if second_infos else None
                else:
                    second = None
                result = with_second_line(primary, second)
            else:
                infos = run_analysis_search(
                    board, multipv, None, req_id, request_scope)
                if infos is None or not request_is_current(
                        request_scope, req_id):
                    return {'stale': True}
                result = result_from_info(board, infos[0])
                if multipv >= 2:
                    result = with_second_line(
                        result, infos[1] if len(infos) > 1 else None)

        if result and not result.get('stale'):
            with CACHE_LOCK:
                CACHE[key] = result
                if multipv >= 2:
                    CACHE[primary_key] = result
        return result

def expected_points(score, color):
    """Continuous 0..1 expected points from the mover's perspective."""
    if score.get('mate') is not None:
        winner = score.get('winner') or ('w' if score['mate'] > 0 else 'b')
        return 1.0 if winner == color else 0.0
    cp = score.get('cp')
    if cp is None:
        return 0.5
    mover_cp = cp if color == 'w' else -cp
    scaled = max(-60.0, min(60.0, mover_cp / CLASSIFICATION['ep_k']))
    return 1.0 / (1.0 + math.exp(-scaled))

def centipawn_loss(before, after, color):
    """Legacy display metadata only; classification uses expected-points loss."""
    if before.get('cp') is None or after.get('cp') is None:
        return None
    before_cp = before['cp'] if color == 'w' else -before['cp']
    after_cp = after['cp'] if color == 'w' else -after['cp']
    return max(0, before_cp - after_cp)

def second_ep_gap(before, color):
    if before.get('second') is None:
        return 0.0, None
    second = {'cp': before.get('secondCp'), 'mate': before.get('secondMate')}
    second_ep = expected_points(second, color)
    return max(0.0, expected_points(before, color) - second_ep), second_ep


def _completed_great_snapshot(updates, count, nodes):
    """Use one complete, exact MultiPV depth; never mix partial depths."""
    depths = {}
    for info in updates:
        depth, rank = info.get('depth'), info.get('multipv', 1)
        if depth is None or not 1 <= rank <= count:
            continue
        depths.setdefault(depth, {})[rank] = info
    for depth in sorted(depths, reverse=True):
        lines = depths[depth]
        if any(rank not in lines for rank in range(1, count + 1)):
            continue
        infos = [lines[rank] for rank in range(1, count + 1)]
        if any(info.get('score') is None or not info.get('pv')
               or info.get('lowerbound') or info.get('upperbound')
               for info in infos):
            continue
        if len({info['pv'][0].uci() for info in infos}) != count:
            continue
        candidates = []
        for info in infos:
            score = info['score'].white()
            mate = score.mate()
            candidates.append({
                'move': info['pv'][0].uci(), 'cp': score.score(), 'mate': mate,
                'winner': ('w' if score > chess.engine.Cp(0) else 'b')
                          if mate is not None else None,
            })
        return {'completed': True, 'budgetNodes': nodes, 'depth': depth,
                'nodesReported': max(info.get('nodes', 0) for info in infos),
                'candidates': candidates}
    return {'completed': False, 'budgetNodes': nodes, 'candidates': [],
            'reason': 'incompleteMultiPV'}


def great_analysis_snapshot(board, nodes, req_id=None, request_scope='live',
                            profile=None, budget=None, ply=None):
    # Reuse an already-completed higher-budget exact MultiPV snapshot (same
    # board, move_stack, root_moves=None, count, engine & parameters) such as
    # a 500k-node brilliant-verify search instead of repeating a shallower 50k/100k search.
    count = min(3, board.legal_moves.count())
    if count >= 1 and nodes < BRILLIANT_ANALYSIS_NODES:
        higher_key = candidate_cache_key(board, BRILLIANT_ANALYSIS_NODES, count)
        with CACHE_LOCK:
            higher_cached = CACHE.get(higher_key)
        if (higher_cached is not None and higher_cached.get('completed')
                and len(higher_cached.get('candidates', [])) == count):
            if profile is not None:
                with profile['_lock']:
                    profile['cacheHits'] += 1
            return {**higher_cached, 'budgetNodes': nodes,
                    'reusedFromNodes': BRILLIANT_ANALYSIS_NODES}
    return candidate_analysis_snapshot(board, nodes, 3, req_id, request_scope,
                                       profile, purpose='great',
                                       budget=budget, ply=ply)


def candidate_cache_key(board, nodes, count, root_moves=None):
    history_key = hashlib.sha256((board.root().fen() + '|' + ' '.join(
        move.uci() for move in board.move_stack)).encode()).hexdigest()
    roots = '' if root_moves is None else '|roots=' + ','.join(sorted(m.uci() for m in root_moves))
    return _full_game_cache_key(
        board.fen() + '|' + history_key + roots, f'candidate-multipv{count}-v2', nodes=nodes)


def _analysis_pool_entries():
    if not ANALYSIS_ENGINES and ANALYSIS_ENGINE is None and ACTIVE_ENGINE_ID:
        _ensure_analysis_pool(min_workers=1)
    if ANALYSIS_ENGINES and (ANALYSIS_ENGINE is None or ANALYSIS_ENGINE is ANALYSIS_ENGINES[0]):
        locks = ANALYSIS_ENGINE_LOCKS
        if len(locks) != len(ANALYSIS_ENGINES):
            locks = [ANALYSIS_ENGINE_LOCK] + [
                threading.Lock() for _ in ANALYSIS_ENGINES[1:]
            ]
        return [(idx, eng, locks[idx]) for idx, eng in enumerate(ANALYSIS_ENGINES)]
    if ANALYSIS_ENGINE is not None:
        return [(0, ANALYSIS_ENGINE, ANALYSIS_ENGINE_LOCK)]
    return []


@contextmanager
def _bind_analysis_worker(worker, engine, engine_lock):
    previous = getattr(_THREAD_ANALYSIS_WORKER, 'slot', None)
    _THREAD_ANALYSIS_WORKER.slot = (worker, engine, engine_lock)
    try:
        yield
    finally:
        if previous is None:
            if hasattr(_THREAD_ANALYSIS_WORKER, 'slot'):
                del _THREAD_ANALYSIS_WORKER.slot
        else:
            _THREAD_ANALYSIS_WORKER.slot = previous


@contextmanager
def _acquire_analysis_worker():
    slot = getattr(_THREAD_ANALYSIS_WORKER, 'slot', None)
    if slot is not None:
        worker, engine, engine_lock = slot
        waiting_since = time.perf_counter()
        engine_lock.acquire()
        lock_wait = time.perf_counter() - waiting_since
        try:
            yield worker, engine, lock_wait
        finally:
            engine_lock.release()
        return

    entries = _analysis_pool_entries()
    if not entries:
        yield 0, None, 0.0
        return
    waiting_since = time.perf_counter()
    chosen = None
    if len(entries) > 1:
        for entry in entries:
            if entry[2].acquire(blocking=False):
                chosen = entry
                break
    if chosen is None:
        chosen = entries[0]
        chosen[2].acquire()
    lock_wait = time.perf_counter() - waiting_since
    worker, engine, engine_lock = chosen
    try:
        yield worker, engine, lock_wait
    finally:
        engine_lock.release()


def candidate_analysis_snapshot(board, nodes, count, req_id=None,
                                request_scope='live', profile=None,
                                purpose='brilliant', root_moves=None,
                                budget=None, ply=None):
    """Bounded true MultiPV search, isolated from legacy PV1/PV2 caches."""
    if not request_is_current(request_scope, req_id):
        return {'completed': False, 'reason': 'stale'}
    if root_moves is not None:
        root_moves = sorted(set(root_moves), key=lambda move: move.uci())
        if any(move not in board.legal_moves for move in root_moves):
            return {'completed': False, 'reason': 'invalidRootMoves'}
    count = min(count, len(root_moves) if root_moves is not None else board.legal_moves.count())
    cache_key = candidate_cache_key(board, nodes, count, root_moves)
    with CACHE_LOCK:
        cached = CACHE.get(cache_key)
    if cached is not None:
        if profile is not None:
            with profile['_lock']:
                profile['cacheHits'] += 1
        return cached
    # Coalesce concurrent identical candidate searches without holding CACHE_LOCK.
    inflight_event = None
    is_owner = False
    while True:
        with _CANDIDATE_INFLIGHT_LOCK:
            existing = _CANDIDATE_INFLIGHT.get(cache_key)
            if existing is None:
                inflight_event = threading.Event()
                _CANDIDATE_INFLIGHT[cache_key] = inflight_event
                is_owner = True
                break
        existing.wait(timeout=30.0)
        if not request_is_current(request_scope, req_id):
            return {'completed': False, 'reason': 'stale'}
        with CACHE_LOCK:
            cached = CACHE.get(cache_key)
        if cached is not None:
            if profile is not None:
                with profile['_lock']:
                    profile['cacheHits'] += 1
            return cached
    try:
        budget_cat = (
            'brilliant-recovery' if purpose == 'recovery' else
            'brilliant' if purpose == 'brilliant' else
            'mate-loss' if purpose == 'mate-loss' else
            'great'
        )
        if budget is not None:
            allowed, skip_reason = budget.try_spend(
                budget_cat, nodes, ply=ply, fen=board.fen(),
                req_id=req_id, request_scope=request_scope)
            if not allowed:
                if skip_reason == 'stale':
                    return {'completed': False, 'reason': 'stale'}
                return {
                    'completed': False,
                    'reason': skip_reason,
                    'budgetExhausted': True,
                }
        with _acquire_analysis_worker() as (worker, engine, lock_wait):
            if not request_is_current(request_scope, req_id):
                return {'completed': False, 'reason': 'stale'}
            with CACHE_LOCK:
                cached = CACHE.get(cache_key)
            if cached is not None:
                if profile is not None:
                    with profile['_lock']:
                        profile['cacheHits'] += 1
                return cached
            if not engine or count < 1:
                return {'completed': False, 'reason': 'analysisUnavailable'}
            if profile is not None:
                with profile['_lock']:
                    profile['cacheMisses'] += 1
            started = time.perf_counter()
            updates = []
            snapshot = {}
            try:
                limit = chess.engine.Limit(nodes=nodes)
                options = {'multipv': count}
                if root_moves is not None:
                    options['root_moves'] = root_moves
                if callable(getattr(engine, 'analysis', None)):
                    with engine.analysis(board, limit, **options) as analysis:
                        live = request_scope == 'live' and req_id is not None
                        game = request_scope == 'game'
                        if live and not register_active_helper(req_id, analysis):
                            analysis.stop()
                            return {'completed': False, 'reason': 'stale'}
                        if game and not register_active_game(req_id, analysis):
                            analysis.stop()
                            return {'completed': False, 'reason': 'stale'}
                        try:
                            for info in analysis:
                                if not request_is_current(request_scope, req_id):
                                    analysis.stop()
                                    return {'completed': False, 'reason': 'stale'}
                                if info.get('score') is not None and info.get('pv'):
                                    updates.append(info)
                        finally:
                            if live:
                                clear_active_helper(req_id, analysis)
                            if game:
                                clear_active_game(req_id, analysis)
                else:
                    updates = engine.analyse(board, limit, **options)
                if not request_is_current(request_scope, req_id):
                    return {'completed': False, 'reason': 'stale'}
                snapshot = _completed_great_snapshot(updates, count, nodes)
            except (chess.engine.EngineError, TimeoutError, OSError):
                return {'completed': False, 'reason': 'analysisUnavailable'}
            finally:
                # Count actual mate searches, including failed/cancelled work; cache
                # hits return above and consume neither requested nodes nor time.
                if purpose == 'mate-loss':
                    elapsed = time.perf_counter() - started
                    reported = max((info.get('nodes') or 0 for info in updates), default=0)
                    if budget is not None:
                        budget.record_reported(budget_cat, reported)
                    if profile is not None:
                        _record_game_call(
                            profile, phase='mate-loss', worker=worker, elapsed=elapsed,
                            lock_wait=lock_wait, depth=snapshot.get('depth', 0),
                            nodes_limit=nodes, nodes_reported=reported)
                        with profile['_lock']:
                            profile['mateLossCalls'] += 1
                            profile['mateLossRequestedNodes'] += nodes
                            profile['mateLossReportedNodes'] += reported
                            profile['mateLossMs'] += elapsed * 1000
            if purpose != 'mate-loss':
                reported = max((info.get('nodes') or 0 for info in updates), default=0)
                if budget is not None:
                    budget.record_reported(budget_cat, reported)
                if profile is not None:
                    verification = nodes > GREAT_ANALYSIS_NODES
                    _record_game_call(
                        profile, phase=('brilliant-recovery' if purpose == 'recovery' else
                                        'brilliant-verify' if purpose == 'brilliant' else
                                        'great-verify' if verification else 'great-group'),
                        worker=worker, elapsed=time.perf_counter() - started, lock_wait=lock_wait,
                        depth=snapshot.get('depth', 0), nodes_limit=nodes,
                        nodes_reported=reported)
                    field = ('brilliantRecoveryNodes' if purpose == 'recovery' else
                             'brilliantVerificationNodes' if purpose == 'brilliant' else
                             'greatVerificationNodes' if verification else 'greatSearchNodes')
                    with profile['_lock']:
                        profile[field] = profile.get(field, 0) + (reported or nodes)
            if snapshot.get('completed'):
                with CACHE_LOCK:
                    CACHE[cache_key] = snapshot
            return snapshot
    finally:
        if is_owner and inflight_event is not None:
            with _CANDIDATE_INFLIGHT_LOCK:
                if _CANDIDATE_INFLIGHT.get(cache_key) is inflight_event:
                    del _CANDIDATE_INFLIGHT[cache_key]
            inflight_event.set()


def great_group(snapshot, board, color, played_move):
    """Evaluate only same-position candidate EPs, without after-position loss."""
    result = {'eligible': False, 'reason': 'insufficientCandidates',
              'budgetNodes': snapshot.get('budgetNodes'),
              'depth': snapshot.get('depth'), 'candidates': [], 'group': [],
              'groupGapEp': None, 'outsideMove': None,
              'criticalMoveGapPassed': None}
    if snapshot.get('reusedFromNodes') is not None:
        result['reusedFromNodes'] = snapshot['reusedFromNodes']
    legal = {move.uci() for move in board.legal_moves}
    if len(legal) <= 1:
        return dict(result, reason='forced')
    if not snapshot.get('completed'):
        return dict(result, reason=snapshot.get('reason', 'incompleteMultiPV'))
    candidates = snapshot.get('candidates', [])
    if len(candidates) != min(3, len(legal)):
        return result
    seen = set()
    for candidate in candidates:
        move = candidate.get('move')
        cp, mate = candidate.get('cp'), candidate.get('mate')
        if (move not in legal or move in seen
                or (mate is None and (not isinstance(cp, (int, float))
                                      or not math.isfinite(cp)))
                or (mate is not None and (not isinstance(mate, (int, float))
                                          or not math.isfinite(mate)))
                or (mate == 0 and candidate.get('winner') not in ('w', 'b'))):
            return result
        seen.add(move)
        result['candidates'].append({
            **candidate, 'ep': expected_points(candidate, color),
            'moverCp': cp if color == 'w' or cp is None else -cp,
        })
    ranked = sorted(result['candidates'], key=lambda item: (-item['ep'], item['move']))
    result['candidates'] = ranked
    # Small arithmetic tolerance preserves inclusive decimal boundaries.
    group = [item for item in ranked
             if ranked[0]['ep'] - item['ep'] <= GREAT_GROUP_TOLERANCE_EP + 1e-12]
    result['group'] = [item['move'] for item in group]
    if len(group) > GREAT_GROUP_MAX_SIZE:
        return dict(result, reason='groupTooLarge')
    if len(group) == len(ranked):
        return dict(result, reason='noOutsideAlternative')
    outside = ranked[len(group)]
    result['outsideMove'] = outside['move']
    result['groupGapEp'] = group[-1]['ep'] - outside['ep']
    result['criticalMoveGapPassed'] = (
        result['groupGapEp'] + 1e-12 >= GREAT_CRITICAL_MIN_GAP_EP)
    if played_move not in result['group']:
        return dict(result, reason='playedOutsideGroup')
    if result['groupGapEp'] + 1e-12 < GREAT_GROUP_MIN_GAP_EP:
        return dict(result, reason='insufficientGroupGap')
    return dict(result, eligible=True, reason='groupSeparated')


def capture_square(board, move):
    """Square of the removed piece, which differs from the target for en passant."""
    if not board.is_capture(move):
        return None
    if board.is_en_passant(move):
        return move.to_square - 8 if board.turn == chess.WHITE else move.to_square + 8
    return move.to_square


def static_exchange_evaluation(board, move, max_nodes=None, *, is_current=None):
    """Exact material minimax of legal exchanges on the initial target square.

    Each side may stop by playing elsewhere. Pins, king safety, x-rays and
    promotions follow legal board moves. Unrelated tactics are outside SEE.
    If the bounded search cannot finish, no partial score is returned.
    """
    max_nodes = SEE_MAX_NODES if max_nodes is None else max_nodes
    if not board.is_valid() or move not in board.legal_moves or not board.is_capture(move):
        return {'value': None, 'reliable': False, 'reason': 'invalidCapture', 'nodes': 0}
    position = board.copy(stack=False)
    target = move.to_square
    nodes = 0
    cache = {}

    def gain(capture):
        piece = position.piece_at(capture_square(position, capture))
        value = PIECE_VALUE[piece.piece_type]
        if capture.promotion:
            value += PIECE_VALUE[capture.promotion] - PIECE_VALUE[chess.PAWN]
        return value

    def continuation():
        nonlocal nodes
        if is_current is not None and not is_current():
            raise InterruptedError
        if nodes >= max_nodes:
            raise OverflowError('SEE node budget exhausted')
        nodes += 1
        key = position.fen()
        if key in cache:
            return cache[key]
        legal = list(position.legal_moves)
        captures = [reply for reply in legal
                    if reply.to_square == target
                    and capture_square(position, reply) == target]
        # Stopping is allowed unless every legal move continues this exchange.
        best = 0 if not legal or len(captures) < len(legal) else -math.inf
        for reply in captures:
            immediate = gain(reply)
            position.push(reply)
            try:
                value = immediate - continuation()
            finally:
                position.pop()
            best = max(best, value)
        cache[key] = best
        return best

    initial = gain(move)
    position.push(move)
    try:
        value = initial - continuation()
    except OverflowError:
        return {'value': None, 'reliable': False, 'reason': 'nodeBudgetExceeded',
                'nodes': nodes}
    except InterruptedError:
        return {'value': None, 'reliable': False, 'reason': 'stale', 'nodes': nodes}
    return {'value': value, 'reliable': True, 'reason': 'completed', 'nodes': nodes}


def ordinary_recapture_filter(board, move):
    """History-dependent Great veto, recomputed independently of engine caches."""
    result = {
        'directRecapture': None, 'legalRecaptureCount': None, 'seeCp': None,
        'recaptureFilterBlocked': False, 'recaptureFilterReason': 'missingHistory',
        'seeReason': 'notRequired',
    }
    if not board.move_stack:
        return result
    prior = board.copy(stack=1)
    previous = prior.pop()
    if not previous:
        return dict(result, directRecapture=False, recaptureFilterReason='previousNotCapture')
    if not board.is_valid() or not prior.is_valid() or previous not in prior.legal_moves:
        return dict(result, recaptureFilterReason='unreliableHistory')
    reconstructed = prior.copy(stack=False)
    reconstructed.push(previous)
    if reconstructed.fen() != board.fen():
        return dict(result, recaptureFilterReason='unreliableHistory')
    if not prior.is_capture(previous):
        return dict(result, directRecapture=False, recaptureFilterReason='previousNotCapture')
    # Recapture the piece that just moved, at its landing square. A preceding
    # en-passant capture removed its victim on a DIFFERENT square.
    target = previous.to_square
    capturer = board.piece_at(target)
    if (capturer is None or capturer.color == board.turn
            or move not in board.legal_moves
            or move.to_square != target or capture_square(board, move) != target):
        return dict(result, directRecapture=False, recaptureFilterReason='notDirectRecapture')
    recaptures = [candidate for candidate in board.legal_moves
                  if candidate.to_square == target
                  and capture_square(board, candidate) == target]
    see = static_exchange_evaluation(board, move)
    result.update(directRecapture=True, legalRecaptureCount=len(recaptures),
                  seeCp=see['value'], seeReason=see['reason'])
    if move.promotion:
        reason = 'promotionExempt'
    elif len(recaptures) != 1:
        reason = 'multipleLegalRecaptures'
    elif not see['reliable']:
        reason = 'seeUnavailable'
    elif see['value'] < 0:
        reason = 'negativeSee'
    else:
        reason = 'ordinaryRecapture'
        result['recaptureFilterBlocked'] = True
    result['recaptureFilterReason'] = reason
    return result


def previous_move_position(board):
    """Return the verified position immediately before the last move."""
    if not board.move_stack:
        return None, 'missingHistory'
    if not board.is_valid():
        return None, 'unreliableHistory'
    prior = board.copy(stack=True)
    previous = prior.pop()
    if (previous is None or not prior.is_valid()
            or previous not in prior.legal_moves):
        return None, 'unreliableHistory'
    reconstructed = prior.copy(stack=False)
    reconstructed.push(previous)
    if reconstructed.fen() != board.fen():
        return None, 'unreliableHistory'
    return prior, 'available'


def score_has_evaluation(score):
    if not isinstance(score, dict) or score.get('stale'):
        return False
    cp, mate = score.get('cp'), score.get('mate')
    return ((isinstance(cp, (int, float)) and math.isfinite(cp))
            or (isinstance(mate, (int, float)) and math.isfinite(mate)))


def great_opportunity(board, color, current_score, prior_score_lookup):
    """History-based evidence only; unavailable evidence does not veto other paths."""
    prior, history_reason = previous_move_position(board)
    opportunity = {
        'opportunityEpGain': None,
        'opportunityGatePassed': False,
        'opportunityGateReason': history_reason,
    }
    if prior is None:
        return opportunity
    if not score_has_evaluation(current_score):
        return dict(opportunity, opportunityGateReason='currentAnalysisUnavailable')
    if prior_score_lookup is None:
        return dict(opportunity, opportunityGateReason='priorAnalysisUnavailable')
    try:
        prior_score = prior_score_lookup(prior)
    except (chess.engine.EngineError, TimeoutError, OSError,
            RuntimeError, ValueError):
        prior_score = None
    if not score_has_evaluation(prior_score):
        return dict(opportunity, opportunityGateReason='priorAnalysisUnavailable')

    opportunity_gain = (expected_points(current_score, color)
                        - expected_points(prior_score, color))
    opportunity.update(
        opportunityEpGain=round(opportunity_gain, 6),
        opportunityGatePassed=(opportunity_gain + 1e-12
                               >= CLASSIFICATION['great_min_opportunity_gain']),
        opportunityGateReason=(
            'opportunityGatePassed'
            if opportunity_gain + 1e-12
            >= CLASSIFICATION['great_min_opportunity_gain']
            else 'insufficientOpportunityGain'),
    )
    return opportunity


def great_decision(board, color, played_move, lookup, recapture_filter=None,
                   *, current_score=None, prior_score_lookup=None):
    recapture = (ordinary_recapture_filter(board, chess.Move.from_uci(played_move))
                 if recapture_filter is None else recapture_filter)
    decision = {
        'rule': GREAT_RULE, 'awarded': False,
        'reason': 'notEvaluated', 'candidates': [], 'group': [],
        'groupGapEp': None, 'outsideMove': None, 'analyses': [],
        'stability': {'confirmed': False, 'reason': 'notCandidate'},
        'opportunityEpGain': None, 'opportunityGatePassed': None,
        'opportunityGateReason': 'notEvaluated',
        'criticalMoveGatePassed': None, 'criticalMoveGateReason': 'notEvaluated',
        'qualifiedPaths': [], **recapture,
    }
    if not board.is_valid() or board.legal_moves.count() <= 1:
        reason = 'invalidPosition' if not board.is_valid() else 'forced'
        return dict(decision, reason=reason, criticalMoveGateReason=reason)
    opportunity = great_opportunity(board, color, current_score, prior_score_lookup)
    decision.update(opportunity)

    def evaluate_group(nodes):
        try:
            snapshot = lookup(board, nodes)
        except (chess.engine.EngineError, TimeoutError, OSError, RuntimeError, ValueError):
            snapshot = {'completed': False, 'reason': 'analysisUnavailable'}
        return great_group(snapshot, board, color, played_move)

    first = evaluate_group(GREAT_ANALYSIS_NODES)
    decision.update(first, analyses=[first])
    if not first['eligible']:
        return dict(decision, criticalMoveGatePassed=False,
                    criticalMoveGateReason=first['reason'])
    if not (opportunity['opportunityGatePassed'] or first['criticalMoveGapPassed']):
        return dict(decision, reason='noQualifiedPath', criticalMoveGatePassed=False,
                    criticalMoveGateReason='insufficientCriticalGap')
    second = evaluate_group(GREAT_VERIFICATION_NODES)
    decision['analyses'].append(second)
    budgets_valid = (first['budgetNodes'] == GREAT_ANALYSIS_NODES
                     and second['budgetNodes'] == GREAT_VERIFICATION_NODES)
    stable = (second['eligible'] and budgets_valid
              and set(first['group']) == set(second['group']))
    if stable:
        reason = 'confirmed'
    elif not budgets_valid:
        reason = 'verificationUnavailable'
    elif not second['eligible']:
        reason = second['reason']
    else:
        reason = 'groupChanged'
    critical = bool(stable and first['criticalMoveGapPassed']
                    and second['criticalMoveGapPassed'])
    paths = []
    if stable and opportunity['opportunityGatePassed']:
        paths.append('opportunity')
    if critical:
        paths.append('criticalMove')
    blocked = recapture['recaptureFilterBlocked']
    decision.update(awarded=bool(paths) and not blocked,
                    reason=(('ordinaryRecapture' if blocked else 'stableGroup')
                            if paths else ('noQualifiedPath' if stable else 'unstableGroup')),
                    qualifiedPaths=paths, criticalMoveGatePassed=critical,
                    criticalMoveGateReason=('confirmed' if critical else
                                            'insufficientCriticalGap' if stable else reason),
                    stability={'confirmed': stable, 'reason': reason})
    return decision


def material_balance(board, color):
    return sum((1 if piece.color == color else -1) * PIECE_VALUE[piece.piece_type]
               for piece in board.piece_map().values())

def sacrifice_evidence(board, move):
    """Find a legal, profitable non-pawn capture after accounting for move gain.

    SEE measures only material exchanges, not compensation from mating attacks.
    One reliable witness suffices; uncertain exchanges never prove a sacrifice.
    """
    color = board.turn
    after = board.copy(stack=False)
    after.push(move)
    gain = material_balance(after, color) - material_balance(board, color)
    evidence = {'qualified': False, 'reason': 'noProfitableOffer',
                'moveMaterialGain': gain, 'minimumNetSacrifice': CLASSIFICATION['sacrifice_min_value'],
                'seeNodes': 0, 'witness': None, 'captures': []}
    for reply in sorted(after.generate_legal_captures(), key=lambda item: item.uci()):
        square = capture_square(after, reply)
        victim = after.piece_at(square)
        if victim is None or victim.color != color or victim.piece_type in (chess.PAWN, chess.KING):
            continue
        remaining = BRILLIANT_SEE_MAX_NODES - evidence['seeNodes']
        if remaining <= 0:
            evidence['reason'] = 'seeBudgetExhausted'
            break
        see = static_exchange_evaluation(after, reply, min(SEE_MAX_NODES, remaining))
        evidence['seeNodes'] += see['nodes']
        net = see['value'] - gain if see['reliable'] else None
        capture = {'capture': reply.uci(), 'victim': victim.symbol(),
                   'victimSquare': chess.square_name(square),
                   'seeGain': see['value'], 'netSacrifice': net,
                   'reliable': see['reliable'], 'reason': see['reason']}
        immediate = PIECE_VALUE[victim.piece_type]
        if reply.promotion:
            immediate += PIECE_VALUE[reply.promotion] - PIECE_VALUE[chess.PAWN]
        capture['recoveryCandidate'] = (
            see['reliable'] and immediate - gain >= CLASSIFICATION['sacrifice_min_value'])
        evidence['captures'].append(capture)
        if not see['reliable']:
            evidence['reason'] = 'incompleteSEE'
        elif see['value'] > 0 and net >= CLASSIFICATION['sacrifice_min_value']:
            evidence.update(qualified=True, reason='netSacrifice', witness=capture)
            break
    return evidence


def recovery_candidate_scores(snapshot, board, count, roots=None):
    """Fail closed on incomplete, duplicate, illegal or non-finite evidence."""
    candidates = snapshot.get('candidates', [])
    if not snapshot.get('completed') or len(candidates) != count:
        return None
    allowed = {m.uci() for m in (board.legal_moves if roots is None else roots)}
    seen = set()
    color = 'w' if board.turn else 'b'
    for candidate in candidates:
        move, mate = candidate.get('move'), candidate.get('mate')
        score = candidate.get('cp') if mate is None else mate
        if (move not in allowed or move in seen or not isinstance(score, (int, float))
                or not math.isfinite(score) or candidate.get('lowerbound')
                or candidate.get('upperbound')
                or (mate == 0 and candidate.get('winner') not in ('w', 'b'))):
            return None
        seen.add(move)
    return sorted(({**item, 'ep': expected_points(item, color)} for item in candidates),
                  key=lambda item: -item['ep'])


def recovery_quality_observation(ranked, move, color):
    """An absent move is no better than the last returned candidate.

    This bound can prove a bad move, but cannot prove an absent move is good.
    """
    candidate = next((item for item in ranked if item['move'] == move), None)
    bound = candidate if candidate is not None else ranked[-1]
    loss = max(0.0, ranked[0]['ep'] - bound['ep'])
    mate_lost = (mate_distance_for_color(ranked[0], color) is not None
                 and mate_distance_for_color(bound, color) is None)
    bad = loss > CLASSIFICATION['brilliant_max_ep_loss'] + 1e-12 or mate_lost
    return {'bad': bad if candidate is not None or bad else None,
            'reason': 'mateLost' if mate_lost else 'epLoss' if bad else
                      'qualityPreserved' if candidate is not None else 'notProven',
            'epLoss': loss if candidate is not None else None,
            'epLossLowerBound': loss, 'present': candidate is not None,
            'mateLost': mate_lost}


class RecoveryAnalysis:
    """Per-move recovery budget. Unknown moves remain in the exchange tree."""
    def __init__(self, req_id=None, request_scope='live', profile=None,
                 budget=None, ply=None):
        self.req_id, self.scope, self.profile = req_id, request_scope, profile
        self.budget, self.ply = budget, ply
        self.nodes = 0
        self.calls = 0
        self.checks = []
        self.stale = False
        self.memo = {}
        self.observations = {}

    def cached(self, board, count, roots=None):
        key = candidate_cache_key(board, BRILLIANT_ANALYSIS_NODES, count, roots)
        with CACHE_LOCK:
            return CACHE.get(key)

    def search(self, board, count, roots=None):
        if not request_is_current(self.scope, self.req_id):
            self.stale = True
            return {'completed': False, 'reason': 'stale'}
        was_cached = self.cached(board, count, roots) is not None
        if not was_cached and self.nodes + BRILLIANT_ANALYSIS_NODES > BRILLIANT_RECOVERY_MAX_NODES:
            return {'completed': False, 'reason': 'recoveryBudgetExhausted'}
        try:
            result = candidate_analysis_snapshot(
                board, BRILLIANT_ANALYSIS_NODES, count, req_id=self.req_id,
                request_scope=self.scope, profile=self.profile, purpose='recovery',
                root_moves=roots, budget=self.budget, ply=self.ply)
        except (chess.engine.EngineError, TimeoutError, OSError, RuntimeError, ValueError):
            result = {'completed': False, 'reason': 'analysisUnavailable'}
        if not was_cached and not result.get('budgetExhausted'):
            self.nodes += BRILLIANT_ANALYSIS_NODES
            self.calls += 1
            if self.profile is not None:
                with self.profile['_lock']:
                    self.profile['brilliantRecoveryCalls'] = self.profile.get('brilliantRecoveryCalls', 0) + 1
                    self.profile['brilliantRecoveryRequestedNodes'] = self.profile.get('brilliantRecoveryRequestedNodes', 0) + BRILLIANT_ANALYSIS_NODES
        self.stale = self.stale or result.get('reason') == 'stale'
        return result

    def check_key(self, board, captures):
        return (candidate_cache_key(board, BRILLIANT_ANALYSIS_NODES,
                                    min(3, board.legal_moves.count())),
                tuple(sorted(m.uci() for m in captures)))

    def excluded(self, board, captures):
        """Assess direct and off-target captures together using one search pair."""
        count = min(3, board.legal_moves.count())
        key = self.check_key(board, captures)
        if key in self.memo:
            return self.memo[key]
        check = {'fen': board.fen(), 'analyses': [], 'recaptures': [], 'reason': 'completed'}
        self.checks.append(check)
        excluded = set()
        self.memo[key] = excluded
        # Reserve the worst-case cost of both searches before starting a new pair.
        if (self.cached(board, count) is None and
                self.nodes + 2 * BRILLIANT_ANALYSIS_NODES > BRILLIANT_RECOVERY_MAX_NODES):
            check['reason'] = 'recoveryBudgetExhausted'
        else:
            free = self.search(board, count)
            check['analyses'].append({'kind': 'unrestricted', **free})
            ranked = recovery_candidate_scores(free, board, count)
            if ranked is None:
                check['reason'] = free.get('reason', 'incompleteMultiPV')
            else:
                roots = sorted({chess.Move.from_uci(ranked[0]['move']), *captures},
                               key=lambda item: item.uci())
                legal_count = board.legal_moves.count()
                if len(roots) == 1 or (len(roots) == legal_count and len(roots) == count):
                    # Degenerate comparison: either the only capture IS the #1
                    # best move (self-comparison loss is identically 0.0) or the
                    # restricted root set equals the full unrestricted legal set
                    # already evaluated in `free`.
                    comparison = {**free, 'reusedFromUnrestricted': True}
                    check['analyses'].append({'kind': 'comparison', **comparison})
                    paired = ranked
                else:
                    comparison = self.search(board, len(roots), roots)
                    check['analyses'].append({'kind': 'comparison', **comparison})
                    paired = recovery_candidate_scores(comparison, board, len(roots), roots)
                if paired is None:
                    check['reason'] = comparison.get('reason', 'incompleteMultiPV')
                else:
                    color = 'w' if board.turn else 'b'
                    for move in captures:
                        first = recovery_quality_observation(ranked, move.uci(), color)
                        second = recovery_quality_observation(paired, move.uci(), color)
                        remove = first['bad'] is True and second['bad'] is True
                        status = ('excluded' if remove else 'kept' if
                                  first['bad'] is False and second['bad'] is False else 'uncertain')
                        check['recaptures'].append({'move': move.uci(), 'status': status,
                                                   'unrestricted': first, 'comparison': second})
                        if remove:
                            excluded.add(move)
        if not check['recaptures']:
            check['recaptures'] = [{'move': m.uci(), 'status': 'uncertain',
                                    'reason': check['reason']} for m in captures]
        self.observations[key] = {item['move']: item for item in check['recaptures']}
        return excluded


def quality_aware_exchange(board, move, sacrificing_color, recovery, max_nodes):
    """Brilliant-only minimax with quality-verified off-target capture exits.

    Opponent choices remain unrestricted. Full history is retained for searches.
    An exit's SEE replaces the rest of this exchange; it is never added to it.
    """
    position = board.copy()
    target = move.to_square
    nodes = 0
    alternatives = []

    class UncertainRecovery(Exception):
        pass

    def current():
        recovery.stale = recovery.stale or not request_is_current(recovery.scope, recovery.req_id)
        return not recovery.stale

    def gain(capture):
        victim = position.piece_at(capture_square(position, capture))
        value = PIECE_VALUE[victim.piece_type]
        if capture.promotion:
            value += PIECE_VALUE[capture.promotion] - PIECE_VALUE[chess.PAWN]
        return value

    def continuation():
        nonlocal nodes
        if nodes >= max_nodes:
            raise OverflowError
        nodes += 1
        if not current():
            raise InterruptedError
        legal = list(position.legal_moves)
        captures = sorted((m for m in legal if m.to_square == target
                           and capture_square(position, m) == target), key=lambda m: m.uci())
        stop_allowed = not legal or len(captures) < len(legal)
        exits = []
        if position.turn == sacrificing_color:
            for other in sorted((m for m in legal if position.is_capture(m)
                                 and m not in captures), key=lambda m: m.uci()):
                if not current():
                    raise InterruptedError
                see = static_exchange_evaluation(
                    position, other, min(SEE_MAX_NODES, max_nodes - nodes),
                    is_current=current)
                nodes += see['nodes']
                item = {'fen': position.fen(), 'move': other.uci(),
                        'targetSquare': chess.square_name(other.to_square),
                        'captureSquare': chess.square_name(capture_square(position, other)),
                        'seeGain': see['value'], 'reliable': see['reliable'],
                        'seeReason': see['reason'], 'status': 'uncertain',
                        'unrestricted': None, 'comparison': None,
                        'usedInMaterial': False, 'selectedAtNode': False}
                alternatives.append(item)
                if see['reason'] == 'stale':
                    recovery.stale = True
                    raise InterruptedError
                if see['reliable'] and see['value'] <= 0:
                    item.update(status='nonPositiveSee', reason='nonPositiveSee')
                else:
                    exits.append((other, item))
        candidates = sorted({*captures, *(m for m, item in exits if item['reliable'])},
                            key=lambda m: m.uci())
        excluded = (recovery.excluded(position, candidates)
                    if candidates and position.turn == sacrificing_color
                    and (len(legal) > 1 or exits) else set())
        if recovery.stale:
            raise InterruptedError
        observations = recovery.observations.get(recovery.check_key(position, candidates), {})
        uncertain = None
        for other, item in exits:
            observation = observations.get(other.uci(), {})
            status = observation.get('status', 'uncertain')
            item.update(status=status, unrestricted=observation.get('unrestricted'),
                        comparison=observation.get('comparison'))
            if not item['reliable']:
                item['reason'] = 'alternativeSeeUnavailable'
                uncertain = item['reason']
            elif status == 'kept':
                item['reason'] = 'qualityPreserved'
            elif status == 'excluded':
                item['reason'] = 'qualityRejected'
            else:
                item['reason'] = observation.get('reason', 'alternativeQualityUncertain')
                uncertain = 'alternativeQualityUncertain'
        if uncertain:
            # This acceptance cannot prove a sacrifice. Other independent
            # acceptance witnesses may still be examined by the caller.
            raise UncertainRecovery(uncertain)
        remaining = [m for m in captures if m not in excluded]
        # Inconsistent evidence must never make a forced exchange disappear.
        if not stop_allowed and not remaining:
            remaining = captures
        best = 0 if stop_allowed else -math.inf
        for _, item in exits:
            if item['status'] == 'kept':
                item['usedInMaterial'] = True
                best = max(best, item['seeGain'])
        for reply in remaining:
            immediate = gain(reply)
            position.push(reply)
            try:
                value = immediate - continuation()
            finally:
                position.pop()
            best = max(best, value)
        for _, item in exits:
            item['selectedAtNode'] = item['usedInMaterial'] and item['seeGain'] == best
        return best

    initial = gain(move)
    position.push(move)
    try:
        value = initial - continuation()
    except OverflowError:
        reason, value = 'nodeBudgetExceeded', None
    except InterruptedError:
        reason, value = 'stale', None
    except UncertainRecovery as error:
        reason, value = str(error), None
    else:
        reason = 'completed'
    return {'reliable': value is not None, 'value': value, 'nodes': nodes,
            'reason': reason, 'alternativeCaptures': alternatives}


def refine_sacrifice_evidence(board, move, evidence, recovery):
    """Return fresh engine-dependent evidence; never mutate cached raw features."""
    refined = {**evidence, 'captures': [dict(item) for item in evidence['captures']],
               'rawQualified': evidence['qualified'], 'recoveryChecks': recovery.checks}
    after = board.copy()
    after.push(move)
    used = evidence['seeNodes']
    for capture in refined['captures']:
        if not capture.get('recoveryCandidate'):
            continue
        remaining = min(SEE_MAX_NODES, BRILLIANT_SEE_MAX_NODES - used)
        if remaining <= 0:
            refined['reason'] = 'seeBudgetExhausted'
            break
        see = quality_aware_exchange(after, chess.Move.from_uci(capture['capture']),
                                     board.turn, recovery, remaining)
        used += see['nodes']
        capture['adjustedSee'] = see
        capture['adjustedNetSacrifice'] = None
        capture['adjustedReason'] = see['reason']
        if recovery.stale:
            refined['reason'] = 'stale'
            break
        if not see['reliable']:
            refined['reason'] = see['reason']
            continue
        net = see['value'] - evidence['moveMaterialGain']
        capture['adjustedNetSacrifice'] = net
        capture['adjustedMaterialChange'] = -net
        capture['adjustedReason'] = ('netSacrifice' if see['value'] > 0 and
                                     net >= CLASSIFICATION['sacrifice_min_value']
                                     else 'insufficientNetSacrifice')
        if see['value'] > 0 and net >= CLASSIFICATION['sacrifice_min_value']:
            refined.update(qualified=True, reason='qualityAwareSacrifice', witness=capture)
            break
    refined['recoverySeeNodes'] = used - evidence['seeNodes']
    # Stable diagnostics across cache hits; actual call cost lives in the profile.
    refined['recoveryBudgetNodes'] = BRILLIANT_RECOVERY_MAX_NODES
    return refined


def move_features(board, move):
    after = board.copy(stack=False)
    after.push(move)
    evidence = sacrifice_evidence(board, move)
    return {
        'forced': board.legal_moves.count() <= 1,
        'sacrifice': evidence['qualified'],
        'sacrificeEvidence': evidence,
        'tactical': board.is_capture(move) or after.is_check() or move.promotion is not None,
    }


def brilliant_decision(board, color, played_move, evidence, lookup, recovery=None,
                       budget=None):
    potential = evidence and any(item.get('recoveryCandidate') for item in evidence.get('captures', []))
    if not evidence or not (evidence.get('qualified') or potential):
        if budget is not None:
            budget.release_categories(('brilliant', 'brilliant-recovery'))
        return {'rule': BRILLIANT_RULE, 'awarded': False, 'reason': 'noSacrifice',
                'sacrifice': evidence, 'bestEp': None, 'playedEp': None,
                'qualityLossEp': None, 'analyses': []}
    result = brilliant_quality_decision(board, color, played_move, evidence, lookup)
    if not result['awarded']:
        if budget is not None:
            budget.release_categories(('brilliant', 'brilliant-recovery'))
        return result
    if evidence.get('qualified'):
        if budget is not None:
            budget.release_categories(('brilliant', 'brilliant-recovery', 'great'))
        return result
    if budget is not None:
        budget.release_categories(('brilliant',))
    refined = refine_sacrifice_evidence(
        board, chess.Move.from_uci(played_move), evidence, recovery or RecoveryAnalysis())
    if budget is not None:
        if refined['qualified']:
            budget.release_categories(('brilliant-recovery', 'great'))
        else:
            budget.release_categories(('brilliant-recovery',))
    return {**result, 'sacrifice': refined, 'awarded': refined['qualified'],
            'reason': 'verifiedSacrifice' if refined['qualified'] else
                      'stale' if refined['reason'] == 'stale' else 'noSacrifice'}


def brilliant_quality_decision(board, color, played_move, evidence, lookup):
    """Compare played and best moves in a completed common-root search."""
    decision = {'rule': BRILLIANT_RULE, 'awarded': False, 'reason': 'noSacrifice',
                'sacrifice': evidence, 'bestEp': None, 'playedEp': None,
                'qualityLossEp': None, 'analyses': []}
    legal = {move.uci() for move in board.legal_moves}
    if len(legal) <= 1:
        return dict(decision, reason='forced')
    count = min(3, len(legal))
    while True:
        try:
            snapshot = lookup(board, BRILLIANT_ANALYSIS_NODES, count)
        except (chess.engine.EngineError, TimeoutError, OSError):
            return dict(decision, reason='analysisUnavailable')
        decision['analyses'].append({**snapshot, 'candidateCount': count})
        if not snapshot.get('completed'):
            return dict(decision, reason=snapshot.get('reason', 'incompleteMultiPV'))
        candidates = snapshot.get('candidates', [])
        seen = set()
        if len(candidates) != count:
            return dict(decision, reason='insufficientCandidates')
        for candidate in candidates:
            move, cp, mate = candidate.get('move'), candidate.get('cp'), candidate.get('mate')
            score = mate if mate is not None else cp
            if (move not in legal or move in seen
                    or not isinstance(score, (int, float)) or not math.isfinite(score)
                    or candidate.get('lowerbound') or candidate.get('upperbound')
                    or (mate == 0 and candidate.get('winner') not in ('w', 'b'))):
                return dict(decision, reason='invalidCandidates')
            seen.add(move)
        ranked = sorted(({**item, 'ep': expected_points(item, color)} for item in candidates),
                        key=lambda item: (-item['ep'], item['move']))
        best = ranked[0]['ep']
        decision['bestEp'] = best
        played = next((item for item in ranked if item['move'] == played_move), None)
        if played is not None:
            loss = max(0.0, best - played['ep'])
            decision.update(playedEp=played['ep'], qualityLossEp=loss)
            if loss > CLASSIFICATION['brilliant_max_ep_loss'] + 1e-12:
                return dict(decision, reason='excessiveQualityLoss')
            if (mate_distance_for_color(ranked[0], color) is not None
                    and mate_distance_for_color(played, color) is None):
                return dict(decision, reason='mateLost')
            if played['ep'] + 1e-12 < CLASSIFICATION['brilliant_min_after_ep']:
                return dict(decision, reason='insufficientPlayedEp')
            return dict(decision, awarded=True, reason='verifiedSacrifice')
        if (best - ranked[-1]['ep'] > CLASSIFICATION['brilliant_max_ep_loss'] + 1e-12
                or count == len(legal)):
            return dict(decision, reason='playedOutsideQualityBand')
        count = min(count * 2, len(legal))

def normal_ep_label(ep_loss, is_best):
    if is_best or ep_loss <= CLASSIFICATION['best_ep_loss']:
        return 'Best'
    if ep_loss <= CLASSIFICATION['excellent_ep_loss']:
        return 'Excellent'
    if ep_loss <= CLASSIFICATION['good_ep_loss']:
        return 'Good'
    if ep_loss <= CLASSIFICATION['inaccuracy_ep_loss']:
        return 'Inaccuracy'
    if ep_loss <= CLASSIFICATION['mistake_ep_loss']:
        return 'Mistake'
    return 'Blunder'


STANDARD_BADGE_LEVELS = ('Best', 'Excellent', 'Good', 'Inaccuracy', 'Mistake', 'Blunder')
STANDARD_BADGE_RANK = {label: rank for rank, label in enumerate(STANDARD_BADGE_LEVELS)}


def wdl_expected_points(score, color):
    """Return expected score from white-relative WDL data for the moving side."""
    wdl = score.get('wdl')
    if wdl is None:
        wdl = (score.get('searchMeta') or {}).get('wdl')
    if not isinstance(wdl, (list, tuple)) or len(wdl) != 3:
        return None
    white_wins, draws, white_losses = wdl
    total = white_wins + draws + white_losses
    if total <= 0:
        return None
    wins = white_wins if color == 'w' else white_losses
    return (wins + 0.5 * draws) / total


def combined_normal_label(ep_loss, wdl_loss, is_best):
    """Average EP and WDL badge levels, resolving half-levels toward EP."""
    ep_label = normal_ep_label(ep_loss, is_best)
    if wdl_loss is None:
        return ep_label

    wdl_label = normal_ep_label(wdl_loss, False)
    ep_level = STANDARD_BADGE_RANK[ep_label]
    wdl_level = STANDARD_BADGE_RANK[wdl_label]
    level_sum = ep_level + wdl_level
    if level_sum % 2 == 0:
        return STANDARD_BADGE_LEVELS[level_sum // 2]

    lower_level = level_sum // 2
    # The average is halfway between these adjacent levels. Pick the one
    # nearer the EP level; for integer levels this is always the EP side.
    return STANDARD_BADGE_LEVELS[lower_level if ep_level < wdl_level
                                 else lower_level + 1]

def mate_distance_for_color(score, color):
    """Return a forced-mate distance only when the given color is winning."""
    mate = score.get('mate')
    if mate is None:
        return None
    winner = score.get('winner') or ('w' if mate > 0 else 'b' if mate < 0 else None)
    if winner != color:
        return None
    return abs(mate)

def evaluate_mate_move(board, move, color, before, after, is_best):
    """
    Evaluates a move in a forced-mate position according to the flowchart:
    - Root-best moves in M4+ or continuing lines are protected (Best).
    - If M1: checkmate -> Best, else -> Miss.
    - If M2-M3:
        - Checkmate played on board -> Best.
        - after_distance is None -> Miss (losing short tactical mate).
        - after_distance is not None:
            - increase <= 0 -> Best (or root best).
            - increase in (1, 2) -> Excellent.
            - increase >= 3 -> Good.
    - If M4+:
        - is_best -> Best (protected from horizon depth discrepancies).
        - Checkmate played on board -> Best.
        - after_distance is not None:
            - increase <= 0 -> Best.
            - increase in (1, 2) -> Excellent.
            - increase >= 3 -> Good.
        - after_distance is None:
            - after_ep >= 0.85 -> Not Miss (crushing advantage kept, falls back to normal quality).
            - after_ep < 0.85 -> Miss (advantage lost).
    """
    before_distance = mate_distance_for_color(before, color)
    if before_distance is None or before_distance == 0:
        return {'is_mate_position': False, 'is_miss': False, 'label': None}

    after_board = board.copy(stack=False)
    after_board.push(move)
    if after_board.is_checkmate():
        return {'is_mate_position': True, 'is_miss': False, 'label': 'Best'}

    if before_distance == 1:
        return {'is_mate_position': True, 'is_miss': True, 'label': 'Miss'}

    after_distance = mate_distance_for_color(after, color)

    # For M2 and M3 (short tactical mates)
    if before_distance <= 3:
        if after_distance is None:
            return {'is_mate_position': True, 'is_miss': True, 'label': 'Miss'}
        if is_best:
            return {'is_mate_position': True, 'is_miss': False, 'label': 'Best'}
        delay = after_distance - (before_distance - 1)
        if delay <= 0:
            label = 'Best'
        elif delay in (1, 2):
            label = 'Excellent'
        else:
            label = 'Good'
        return {'is_mate_position': True, 'is_miss': False, 'label': label}

    # For M4+ (longer mates)
    if is_best:
        return {'is_mate_position': True, 'is_miss': False, 'label': 'Best'}

    if after_distance is not None:
        delay = after_distance - (before_distance - 1)
        if delay <= 0:
            label = 'Best'
        elif delay in (1, 2):
            label = 'Excellent'
        else:
            label = 'Good'
        return {'is_mate_position': True, 'is_miss': False, 'label': label}

    # M4+ where mate was lost: check crushing advantage safety check
    after_ep = expected_points(after, color)
    crushing_threshold = CLASSIFICATION.get('mate_crushing_after_ep', 0.85)
    if after_ep >= crushing_threshold:
        return {'is_mate_position': True, 'is_miss': False, 'label': None}
    return {'is_mate_position': True, 'is_miss': True, 'label': 'Miss'}

def missed_mate_opportunity(board, move, color, before, after, raw_ep_loss=0.0, is_best=False):
    """Classify forced-mate misses independently of the generic opportunity logic."""
    res = evaluate_mate_move(board, move, color, before, after, is_best)
    return res['is_miss']

def mate_loss_floor(mover_pawns):
    """Project severity floor, NOT a winning-probability estimate."""
    points = ((-10.0, .075), (-5.0, .150), (-2.0, .250), (0.0, .500))
    if mover_pawns <= points[0][0]:
        return points[0][1]
    for (left, low), (right, high) in zip(points, points[1:]):
        if mover_pawns <= right:
            return low + (high - low) * (mover_pawns - left) / (right - left)
    return points[-1][1]


def mate_loss_label(loss):
    if loss > CLASSIFICATION['mistake_ep_loss']:
        return 'Blunder'
    if loss > CLASSIFICATION['inaccuracy_ep_loss']:
        return 'Mistake'
    return 'Inaccuracy'


def mate_loss_diagnostic(reason):
    return {'rule': MATE_LOSS_RULE, 'applied': False, 'uncertain': False,
            'reason': reason, 'alternativeMove': None, 'discovery': None,
            'analyses': [], 'loss': None, 'label': None}


def mate_loss_decision(board, color, played_move, before, after, *,
                       skip_reason=None, req_id=None, request_scope='live',
                       profile=None, budget=None, ply=None):
    """Confirm a new losing mate with a fixed alternative at two root budgets."""
    decision = mate_loss_diagnostic(skip_reason or 'noOpponentMate')
    if skip_reason:
        return decision
    opponent = 'b' if color == 'w' else 'w'
    if mate_distance_for_color(after, opponent) is None:
        return decision
    if mate_distance_for_color(before, opponent) is not None:
        return dict(decision, reason='alreadyMated')
    if board.legal_moves.count() <= 1:
        return dict(decision, reason='forced')
    after_board = board.copy()
    after_board.push_uci(played_move)
    if board.outcome(claim_draw=True) or after_board.outcome(claim_draw=True):
        return dict(decision, reason='terminalPosition')

    requested = 0

    def search(nodes, count, roots=None):
        nonlocal requested
        if not request_is_current(request_scope, req_id):
            return {'completed': False, 'reason': 'stale'}
        with CACHE_LOCK:
            cached = CACHE.get(candidate_cache_key(board, nodes, count, roots))
        if cached is None and requested + nodes > MATE_LOSS_MAX_NODES:
            return {'completed': False, 'reason': 'mateLossBudgetExhausted'}
        try:
            result = candidate_analysis_snapshot(
                board, nodes, count, req_id=req_id, request_scope=request_scope,
                profile=profile, purpose='mate-loss', root_moves=roots,
                budget=budget, ply=ply)
        except (chess.engine.EngineError, TimeoutError, OSError, RuntimeError, ValueError):
            result = {'completed': False, 'reason': 'analysisUnavailable'}
        if cached is None and not result.get('budgetExhausted'):
            requested += nodes
        if not request_is_current(request_scope, req_id):
            return {'completed': False, 'reason': 'stale'}
        return result

    def validated(snapshot, nodes, count, roots=None):
        depth = snapshot.get('depth')
        if (snapshot.get('budgetNodes') != nodes
                or not isinstance(depth, int) or depth < 1
                or snapshot.get('lowerbound') or snapshot.get('upperbound')):
            return None
        candidates = recovery_candidate_scores(snapshot, board, count, roots)
        if candidates is None:
            return None
        for candidate in candidates:
            mate, winner = candidate.get('mate'), candidate.get('winner')
            if (candidate.get('depth', depth) != depth
                    or (mate is not None and winner is not None
                        and winner != ('w' if mate > 0 else 'b' if mate < 0 else winner))
                    or (winner is not None and winner not in ('w', 'b'))):
                return None
        return candidates

    def uncertain(reason):
        return dict(decision, uncertain=True, reason=reason)

    count = min(3, board.legal_moves.count())
    free = search(MATE_LOSS_SEARCH_NODES, count)
    decision['discovery'] = free
    candidates = validated(free, MATE_LOSS_SEARCH_NODES, count)
    if candidates is None:
        return uncertain(free.get('reason', 'invalidDiscovery'))
    alternative = next((c for c in candidates if c['move'] != played_move), None)
    if alternative is None or mate_distance_for_color(alternative, opponent) is not None:
        return uncertain('noNonMatingAlternative')
    decision['alternativeMove'] = alternative['move']
    roots = sorted([chess.Move.from_uci(alternative['move']),
                    chess.Move.from_uci(played_move)], key=lambda m: m.uci())
    for nodes in (MATE_LOSS_SEARCH_NODES, MATE_LOSS_VERIFY_NODES):
        snapshot = search(nodes, 2, roots)
        observation = {'snapshot': snapshot, 'alternative': None, 'played': None,
                       'moverPawns': None, 'floor': None, 'loss': None}
        decision['analyses'].append(observation)
        paired = validated(snapshot, nodes, 2, roots)
        if paired is None:
            return uncertain(snapshot.get('reason', 'invalidComparison'))
        alternative = next(c for c in paired if c['move'] == decision['alternativeMove'])
        played = next(c for c in paired if c['move'] == played_move)
        observation.update(alternative=alternative, played=played)
        if mate_distance_for_color(played, opponent) is None:
            return uncertain('playedMateNotConfirmed')
        if mate_distance_for_color(alternative, opponent) is not None:
            return uncertain('alternativeAlsoMated')
        if mate_distance_for_color(alternative, color) is not None:
            observation['loss'] = 1.0
        else:
            x = alternative['cp'] / 100 * (1 if color == 'w' else -1)
            floor = mate_loss_floor(x)
            observation.update(moverPawns=x, floor=floor,
                               loss=max(alternative['ep'], floor))
    loss = min(item['loss'] for item in decision['analyses'])
    return dict(decision, applied=True, reason='confirmedNewMate',
                loss=loss, label=mate_loss_label(loss))


def select_classification_label(normal_label, *, is_miss=False, brilliant=False,
                                great=False, opening=None):
    """Apply one deterministic precedence order to all move badges."""
    if opening:
        return 'Book'
    if is_miss:
        return 'Miss'
    if brilliant:
        return 'Brilliant'
    if great:
        return 'Great'
    return normal_label

def miss_opportunity(board, color, before, after, before_ep, after_ep, ep_loss,
                     is_best, req_id=None, request_scope='live',
                     analysis_lookup=None, prior_score_lookup=None):
    if (is_best or len(board.move_stack) == 0
            or before_ep < CLASSIFICATION['miss_min_before_ep']
            or ep_loss < CLASSIFICATION['miss_min_ep_loss']
            or after_ep > CLASSIFICATION['miss_max_after_ep']):
        return False, None
    prior = board.copy()
    prior.pop()
    prior_score = (prior_score_lookup(prior) if prior_score_lookup else
                   analysis_lookup(prior, 1) if analysis_lookup else
                   analyse(prior, multipv=1, req_id=req_id,
                           request_scope=request_scope))
    if prior_score is None or prior_score.get('stale'):
        return False, None
    opportunity_gain = before_ep - expected_points(prior_score, color)
    return opportunity_gain >= CLASSIFICATION['miss_min_opportunity_gain'], opportunity_gain

def classify(before, after, move_uci, color, board, opening=None, req_id=None,
             request_scope='live', analysis_lookup=None, great_analysis_lookup=None,
             profile=None, brilliant_analysis_lookup=None, move_feature_data=None,
             budget=None, ply=None):
    if opening:
        return {'label': select_classification_label('Best', opening=opening), 'loss': 0, 'mateTransition': False, 'opening': opening, 'forced': False, 'sacrifice': False,
                'mateLossDecision': mate_loss_diagnostic('book')}

    move = chess.Move.from_uci(move_uci)
    features = move_feature_data if move_feature_data is not None else move_features(board, move)
    before_ep = expected_points(before, color)
    after_ep = expected_points(after, color)
    signed_ep_loss = before_ep - after_ep
    raw_ep_loss = max(0.0, signed_ep_loss)
    is_best = move_uci == before.get('best')
    consistency_warning = is_best and raw_ep_loss > CLASSIFICATION['best_consistency_tolerance']

    # A verified root best move cannot become a normal Mistake/Blunder because a
    # separate after-position search happened to see deeper or use a different cache entry.
    effective_ep_loss = 0.0 if consistency_warning else raw_ep_loss
    before_wdl_ep = wdl_expected_points(before, color)
    after_wdl_ep = wdl_expected_points(after, color)
    wdl_loss = (max(0.0, before_wdl_ep - after_wdl_ep)
                if before_wdl_ep is not None and after_wdl_ep is not None
                else None)
    normal_label = combined_normal_label(effective_ep_loss, wdl_loss, is_best)
    mate_transition = before.get('mate') != after.get('mate')

    # Retain this legacy diagnostic when already available, without another search.
    gap_ep, _ = second_ep_gap(before, color)

    mate_eval = evaluate_mate_move(board, move, color, before, after, is_best)
    mate_miss = missed_mate_opportunity(
        board, move, color, before, after, raw_ep_loss, is_best)
    if mate_eval['is_mate_position'] and mate_eval['label'] and not mate_miss:
        normal_label = mate_eval['label']
    opportunity_gain = None
    generic_miss = False
    prior_scores = {}

    def prior_score_lookup(position):
        key = position.fen()
        if key in prior_scores:
            return prior_scores[key]
        try:
            score = (analysis_lookup(position, 1) if analysis_lookup else
                     analyse(position, multipv=1, req_id=req_id,
                             request_scope=request_scope))
        except (chess.engine.EngineError, TimeoutError, OSError,
                RuntimeError, ValueError):
            score = None
        prior_scores[key] = score
        return score

    if not mate_miss:
        generic_miss, opportunity_gain = miss_opportunity(
            board, color, before, after, before_ep, after_ep, raw_ep_loss,
            is_best, req_id=req_id, request_scope=request_scope,
            analysis_lookup=analysis_lookup,
            prior_score_lookup=prior_score_lookup)
    mate_loss = mate_loss_decision(
        board, color, move_uci, before, after,
        skip_reason=('higherPriorityBadge' if mate_miss or generic_miss else
                     'forced' if features['forced'] else None),
        req_id=req_id, request_scope=request_scope, profile=profile,
        budget=budget, ply=ply)
    if mate_loss['reason'] == 'stale' or not request_is_current(request_scope, req_id):
        return {'stale': True}
    if mate_loss['applied']:
        normal_label = mate_loss['label']
        if budget is not None:
            budget.release_categories(
                ('mate-loss', 'brilliant', 'brilliant-recovery', 'great'))
    elif budget is not None:
        budget.release_categories(('mate-loss',))
    brilliant_reason = {
        'rule': BRILLIANT_RULE, 'awarded': False,
        'reason': 'forced' if features['forced'] else 'higherPriorityBadge',
        'sacrifice': features.get('sacrificeEvidence'), 'analyses': [],
        'bestEp': None, 'playedEp': None, 'qualityLossEp': None,
    }
    if not (features['forced'] or mate_miss or generic_miss or mate_loss['applied']):
        lookup = brilliant_analysis_lookup or (
            lambda position, nodes, count: candidate_analysis_snapshot(
                position, nodes, count, req_id=req_id,
                request_scope=request_scope, profile=profile,
                budget=budget, ply=ply))
        brilliant_reason = brilliant_decision(
            board, color, move_uci, features.get('sacrificeEvidence'), lookup,
            recovery=RecoveryAnalysis(
                req_id, request_scope, profile, budget=budget, ply=ply),
            budget=budget)
    elif budget is not None:
        budget.release_categories(('brilliant', 'brilliant-recovery'))
    if brilliant_reason['reason'] == 'stale' or not request_is_current(request_scope, req_id):
        return {'stale': True}
    brilliant = brilliant_reason['awarded']
    recapture = ordinary_recapture_filter(board, move)
    great_reason = {
        'rule': GREAT_RULE, 'awarded': False,
        'reason': 'forced' if features['forced'] else 'higherPriorityBadge',
        'candidates': [], 'group': [], 'groupGapEp': None, 'analyses': [],
        'stability': {'confirmed': False, 'reason': 'notEvaluated'},
        'criticalMoveGatePassed': None,
        'criticalMoveGateReason': 'forced' if features['forced'] else 'higherPriorityBadge',
        'qualifiedPaths': [],
        'opportunityEpGain': (None if opportunity_gain is None
                              else round(opportunity_gain, 6)),
        'opportunityGatePassed': (
            None if opportunity_gain is None else
            opportunity_gain + 1e-12
            >= CLASSIFICATION['great_min_opportunity_gain']),
        'opportunityGateReason': ('notEvaluated' if opportunity_gain is None
                                  else 'higherPriorityBadge'),
        **recapture,
    }
    if not (features['forced'] or mate_miss or generic_miss or brilliant or mate_loss['applied']):
        lookup = great_analysis_lookup or (
            lambda position, nodes: great_analysis_snapshot(
                position, nodes, req_id=req_id, request_scope=request_scope,
                profile=profile, budget=budget, ply=ply))
        great_reason = great_decision(
            board, color, move_uci, lookup, recapture,
            current_score=before, prior_score_lookup=prior_score_lookup)
    label = select_classification_label(
        normal_label, is_miss=mate_miss or generic_miss,
        brilliant=brilliant, great=great_reason['awarded'])

    return {
        'label': label,
        'loss': centipawn_loss(before, after, color),
        'epLoss': round(effective_ep_loss, 6),
        'rawEpLoss': round(raw_ep_loss, 6),
        'signedEpLoss': round(signed_ep_loss, 6),
        'beforeEp': round(before_ep, 6),
        'afterEp': round(after_ep, 6),
        'secondGapEp': round(gap_ep, 6),
        'greatDecision': great_reason,
        'brilliantDecision': brilliant_reason,
        'mateLossDecision': mate_loss,
        'opportunityGain': None if opportunity_gain is None else round(opportunity_gain, 6),
        'consistencyWarning': consistency_warning,
        'mateTransition': mate_transition,
        'opening': None,
        'forced': features['forced'],
        'sacrifice': (brilliant_reason['sacrifice']['qualified']
                      if brilliant_reason.get('sacrifice') else features['sacrifice']),
    }

def classify_last_move(data, req_id=None, request_scope='live'):
    moves = data.get('moves', [])
    if not moves:
        raise ValueError('No move to classify')
    board = chess.Board(data.get('start', chess.STARTING_FEN))
    for uci in moves[:-1]:
        board.push_uci(uci)
    move_uci = moves[-1]
    move = chess.Move.from_uci(move_uci)
    if move not in board.legal_moves:
        raise ValueError('Illegal move')
    color = 'w' if board.turn else 'b'
    opening = opening_for_move(board, move_uci)
    if opening:
        return classify({}, {}, move_uci, color, board, opening=opening,
                        req_id=req_id, request_scope=request_scope)
    before = analyse(board, multipv=1, req_id=req_id,
                     request_scope=request_scope)
    if before.get('stale'):
        return before
    board.push(move)
    after = analyse(board, multipv=1, req_id=req_id,
                    request_scope=request_scope)
    if after.get('stale'):
        return after
    board.pop()
    return classify(before, after, move_uci, color, board, req_id=req_id,
                    request_scope=request_scope)


def _full_game_cache_key(position_key, phase, excluded_move=None, nodes=None):
    nodes = FULL_GAME_ANALYSIS_NODES if nodes is None else nodes
    selected_id = ACTIVE_ENGINE_ID or 'unselected'
    selected_config = (engine_config(selected_id)
                       if selected_id in ENGINE_SPECS else ANALYSIS_ENGINE_CONFIG)
    fingerprint = (
        f'engine={selected_id}:sf{STOCKFISH_VERSION}:'
        f't{selected_config.get("Threads", 1)}:'
        f'h{selected_config.get("Hash", 128)}:{EVALUATION_FORMULA_VERSION}')
    key = (
        f'{position_key}|full-game|{phase}|nodes={nodes}|'
        f'{fingerprint}')
    return f'{key}|excluded={excluded_move}' if excluded_move else key


def _cache_budgets(minimum_nodes, exact=False):
    if exact:
        return [minimum_nodes]
    return sorted((budget for budget in
                   {*VERIFICATION_BUDGETS, FULL_GAME_ANALYSIS_NODES}
                   if budget >= minimum_nodes), reverse=True)


def _cache_get(position_key, multipv=1, nodes=None, exact=False):
    minimum_nodes = FULL_GAME_ANALYSIS_NODES if nodes is None else nodes
    with CACHE_LOCK:
        for budget in _cache_budgets(minimum_nodes, exact):
            primary = CACHE.get(_full_game_cache_key(position_key, 'pv1', nodes=budget))
            if primary is None:
                continue
            if multipv == 1:
                return primary
            if not primary.get('best'):
                return None
            return CACHE.get(_full_game_cache_key(
                position_key, 'excluded', primary['best'], nodes=budget))
    return None


def _cache_primary_budget(position_key, minimum_nodes=None):
    minimum_nodes = FULL_GAME_ANALYSIS_NODES if minimum_nodes is None else minimum_nodes
    with CACHE_LOCK:
        for budget in _cache_budgets(minimum_nodes):
            if _full_game_cache_key(position_key, 'pv1', nodes=budget) in CACHE:
                return budget
    return None


def _cache_store(position_key, result, multipv=1, nodes=None):
    nodes = FULL_GAME_ANALYSIS_NODES if nodes is None else nodes
    with CACHE_LOCK:
        primary_key = _full_game_cache_key(position_key, 'pv1', nodes=nodes)
        if multipv == 1:
            CACHE[primary_key] = result
            return
        excluded_move = result.get('best')
        CACHE[_full_game_cache_key(
            position_key, 'excluded', excluded_move, nodes=nodes)] = result
        CACHE[primary_key] = result


def _full_game_cached_analysis(board, multipv=1):
    result = _cache_get(board.fen(), multipv)
    if result is None:
        raise RuntimeError(
            f'Missing prefetched full-game pv{multipv} result for {board.fen()}')
    return result


def _new_game_profile():
    selected = engine_config(ACTIVE_ENGINE_ID) if ACTIVE_ENGINE_ID in ENGINE_SPECS else ANALYSIS_ENGINE_CONFIG
    return {
        'workers': len(ANALYSIS_ENGINES),
        'threadsPerWorker': selected.get('Threads', 1),
        'engineId': ACTIVE_ENGINE_ID,
        'engineName': ENGINE_SPECS.get(ACTIVE_ENGINE_ID, {}).get('name'),
        'nodesPerCall': FULL_GAME_ANALYSIS_NODES,
        'engineCalls': 0,
        'cacheHits': 0,
        'cacheMisses': 0,
        'terminalPositions': 0,
        'additionalNodes': 0,
        'additionalNodesReserved': 0,
        'additionalNodesPeakReserved': 0,
        'greatSearchNodes': 0,
        'greatVerificationNodes': 0,
        'brilliantVerificationNodes': 0,
        'brilliantRecoveryNodes': 0,
        'brilliantRecoveryRequestedNodes': 0,
        'brilliantRecoveryCalls': 0,
        'mateLossCalls': 0,
        'mateLossRequestedNodes': 0,
        'mateLossReportedNodes': 0,
        'mateLossMs': 0.0,
        'engineComputeMs': 0.0,
        'lockWaitMs': 0.0,
        'callDurationsMs': [],
        '_requestedFens': [],
        '_lock': threading.Lock(),
    }


def _record_game_call(profile, *, phase, worker, elapsed, lock_wait, depth,
                      nodes_limit, nodes_reported, verification=False):
    with profile['_lock']:
        profile['engineCalls'] += 1
        profile['engineComputeMs'] += elapsed * 1000
        profile['lockWaitMs'] += lock_wait * 1000
        if verification:
            profile['additionalNodes'] += nodes_reported or nodes_limit
        profile['callDurationsMs'].append({
            'phase': phase,
            'worker': worker,
            'ms': round(elapsed * 1000, 3),
            'depth': depth,
            'nodesLimit': nodes_limit,
            'nodesReported': nodes_reported,
            'verification': verification,
        })


def _run_instrumented_game_search(engine, board, limit, options, req_id=None):
    """Return the final lines plus the last completed depth snapshots."""
    if not request_is_current('game', req_id):
        return None, []
    analysis_method = getattr(engine, 'analysis', None)
    if not callable(analysis_method):
        infos = engine.analyse(board, limit, **options)
        if not request_is_current('game', req_id):
            return None, []
        return infos, completed_iteration_snapshots(infos)

    by_depth = {}
    with analysis_method(board, limit, **options) as analysis:
        if not register_active_game(req_id, analysis):
            analysis.stop()
            return None, []
        try:
            for info in analysis:
                if not request_is_current('game', req_id):
                    analysis.stop()
                    return None, []
                depth = info.get('depth')
                if depth is not None and info.get('score') is not None:
                    by_depth[depth] = info_snapshot(info)
            if not request_is_current('game', req_id):
                return None, []
            infos = analysis.multipv
        finally:
            clear_active_game(req_id, analysis)
    iterations = [
        by_depth[depth]
        for depth in sorted(by_depth)[-RELIABILITY_ITERATIONS:]
    ]
    return infos, iterations


def _run_game_engine_jobs(jobs, req_id, profile, on_job_done=None,
                          updated_fens=None, budget=None):
    """Run one search per unique cache miss on the bounded analysis pool."""
    if not jobs:
        return True
    if not ANALYSIS_ENGINES:
        raise ValueError(
            'Choose an installed engine in Settings before analysing.')

    available = queue.Queue()
    locks = ANALYSIS_ENGINE_LOCKS or [ANALYSIS_ENGINE_LOCK]
    for worker, engine in enumerate(ANALYSIS_ENGINES):
        available.put((worker, engine, locks[worker]))
    updated_lock = threading.Lock()

    def run(job):
        if not request_is_current('game', req_id):
            return None
        worker, engine, engine_lock = available.get()
        acquired_at = time.perf_counter()
        engine_lock.acquire()
        lock_wait = time.perf_counter() - acquired_at
        try:
            if not request_is_current('game', req_id):
                return None
            board = job['board']
            root_moves = job.get('root_moves')
            options = {'multipv': 1}
            if root_moves is not None:
                options['root_moves'] = root_moves
            started = time.perf_counter()
            infos, iterations = _run_instrumented_game_search(
                engine, board,
                chess.engine.Limit(nodes=job['nodes']), options,
                req_id=req_id)
            elapsed = time.perf_counter() - started
            if infos is None or not request_is_current('game', req_id):
                return None
            reported = (infos[0].get('nodes') or 0) if infos else 0
            if budget is not None and job.get('verification'):
                budget.record_selective_call(job['nodes'], reported)
            _record_game_call(
                profile, phase=job['phase'], worker=worker,
                elapsed=elapsed, lock_wait=lock_wait,
                depth=infos[0].get('depth', 0) if infos else 0,
                nodes_limit=job['nodes'],
                nodes_reported=infos[0].get('nodes') if infos else None,
                verification=job.get('verification', False))
            if job['phase'] == 'pv1':
                result = result_from_info(board, infos[0], iterations)
                result['searchMs'] = round(elapsed * 1000, 3)
                _cache_store(board.fen(), result, 1, nodes=job['nodes'])
            else:
                second = infos[0] if infos else None
                result = with_second_line(job['primary'], second, iterations)
                result['secondSearchMs'] = round(elapsed * 1000, 3)
                _cache_store(board.fen(), result, 2, nodes=job['nodes'])
            if updated_fens is not None:
                with updated_lock:
                    updated_fens.add(board.fen())
            if on_job_done is not None:
                on_job_done(job)
            return True
        finally:
            engine_lock.release()
            available.put((worker, engine, engine_lock))

    with ThreadPoolExecutor(max_workers=len(ANALYSIS_ENGINES)) as executor:
        futures = [executor.submit(run, job) for job in jobs]
        for future in as_completed(futures):
            if future.result() is None:
                for pending in futures:
                    pending.cancel()
                return False
    return request_is_current('game', req_id)


def _prefetch_game_jobs(primary_boards, second_boards, req_id, profile,
                        nodes=None, verification=False,
                        progress_callback=None, stage='positions',
                        wave=None, total_plies=None, updated_fens=None,
                        budget=None):
    """Deduplicate references and resolve cached/terminal positions before search."""
    nodes = FULL_GAME_ANALYSIS_NODES if nodes is None else nodes
    requested = [(board, 'pv1') for board in primary_boards]
    requested.extend((board, 'pv2') for board in second_boards)
    with profile['_lock']:
        profile['_requestedFens'].extend(board.fen() for board, _ in requested)

    unique = {}
    for board, phase in requested:
        unique.setdefault((board.fen(), phase), board)
    profile['cacheHits'] += len(requested) - len(unique)

    jobs = []
    pre_resolved = 0
    for (position_key, phase), board in unique.items():
        multipv = 1 if phase == 'pv1' else 2
        if _cache_get(position_key, multipv, nodes=nodes):
            profile['cacheHits'] += 1
            pre_resolved += 1
            continue
        profile['cacheMisses'] += 1
        terminal = terminal_analysis_result(board)
        if terminal:
            _cache_store(position_key, terminal, multipv, nodes=nodes)
            if updated_fens is not None:
                updated_fens.add(position_key)
            profile['terminalPositions'] += 1
            pre_resolved += 1
            continue
        if phase == 'pv1':
            jobs.append({'board': board.copy(), 'phase': phase,
                         'nodes': nodes, 'verification': verification})
            continue
        primary = _cache_get(position_key, 1, nodes=nodes)
        if not primary:
            raise RuntimeError('PV2 prefetch requires a cached primary result')
        root_moves = [move for move in board.legal_moves
                      if move.uci() != primary.get('best')]
        if root_moves:
            primary_budget = _cache_primary_budget(position_key, nodes)
            jobs.append({
                'board': board.copy(), 'phase': phase,
                'primary': primary, 'root_moves': root_moves,
                'nodes': primary_budget, 'verification': verification,
            })
        else:
            _cache_store(position_key, with_second_line(primary, None), 2,
                         nodes=_cache_primary_budget(position_key, nodes))
            if updated_fens is not None:
                updated_fens.add(position_key)
            pre_resolved += 1

    total = len(unique)
    on_job_done = None
    if progress_callback is not None and total > 0:
        progress_lock = threading.Lock()
        done_count = pre_resolved

        def _emit_progress(completed):
            event = {
                'type': 'progress',
                'stage': stage,
                'completed': completed,
                'total': total,
            }
            if total_plies is not None:
                event['totalPlies'] = total_plies
            if stage == 'positions':
                event['nodesPerCall'] = nodes
            if wave is not None:
                event['wave'] = wave
            progress_callback(event)

        _emit_progress(done_count)

        def on_job_done(_job):
            nonlocal done_count
            with progress_lock:
                done_count += 1
                completed = done_count
            _emit_progress(completed)

    return _run_game_engine_jobs(
        jobs, req_id, profile, on_job_done=on_job_done,
        updated_fens=updated_fens, budget=budget)


def _threshold_distances(classification):
    ep_loss = classification.get('rawEpLoss', 0.0)
    before_ep = classification.get('beforeEp', 0.5)
    after_ep = classification.get('afterEp', 0.5)
    brilliant = classification.get('brilliantDecision', {})
    quality_loss = brilliant.get('qualityLossEp')
    played_ep = brilliant.get('playedEp')
    opportunity = classification.get('opportunityGain')
    great = classification.get('greatDecision', {})
    group_gap = great.get('groupGapEp')
    mate_loss = classification.get('mateLossDecision', {}).get('loss')
    return {
        'mateLoss': ({} if mate_loss is None else {
            str(threshold): abs(mate_loss - threshold) for threshold in (0.10, 0.20)
        }),
        'epLoss': {
            str(threshold): round(abs(ep_loss - threshold), 6)
            for threshold in (0.005, 0.02, 0.05, 0.10, 0.20)
        },
        'beforeEp_0.70': round(abs(before_ep - 0.70), 6),
        'brilliantQualityLoss': (None if quality_loss is None else
                                 abs(quality_loss - CLASSIFICATION['brilliant_max_ep_loss'])),
        'brilliantPlayedEp': (None if played_ep is None else
                              abs(played_ep - CLASSIFICATION['brilliant_min_after_ep'])),
        'afterEp_0.65': round(abs(after_ep - 0.65), 6),
        'greatGroupGap': (None if group_gap is None else
                          abs(group_gap - GREAT_GROUP_MIN_GAP_EP)),
        'opportunityGain_0.15': (
            None if opportunity is None
            else round(abs(opportunity - 0.15), 6)),
    }


def _iteration_ep_drift(result, color):
    iterations = result.get('iterations', [])
    if len(iterations) < 2:
        return 0.0
    final = iterations[-1]
    final_ep = expected_points(
        {'cp': final['scoreCp'], 'mate': final['mate']}, color)
    return max(abs(expected_points(
        {'cp': item['scoreCp'], 'mate': item['mate']}, color) - final_ep)
        for item in iterations[:-1])


def _reliability_risk(record, classification):
    """Uncalibrated, explainable review policy; never interpreted as p_flip."""
    if record['opening']:
        return {'level': 'LOW', 'reasons': ['book'], 'observedEpDrift': 0.0}
    if classification.get('forced'):
        return {'level': 'LOW', 'reasons': ['forced'], 'observedEpDrift': 0.0}

    before = _cache_get(record['before'].fen(), 1)
    after = _cache_get(record['after'].fen(), 1)
    color = record['move']['color']
    reasons = []
    level = 'LOW'

    def raise_to(target, reason):
        nonlocal level
        if {'LOW': 0, 'MEDIUM': 1, 'HIGH': 2}[target] > {
                'LOW': 0, 'MEDIUM': 1, 'HIGH': 2}[level]:
            level = target
        reasons.append(reason)

    if classification.get('consistencyWarning'):
        raise_to('HIGH', 'consistencyWarning')
    signed = classification.get('signedEpLoss')
    if signed is not None and signed < -CLASSIFICATION['best_consistency_tolerance']:
        raise_to('HIGH', 'negativeSignedEpLoss')
    elif signed is not None and signed < -CLASSIFICATION['best_ep_loss']:
        raise_to('MEDIUM', 'negativeSignedEpLoss')

    for side, result in (('before', before), ('after', after)):
        iterations = result.get('iterations', [])
        if len(iterations) < 2:
            raise_to('MEDIUM', f'{side}:limitedIterationHistory')
            continue
        tail = iterations[-2:]
        if tail[0]['pvFirstMove'] != tail[1]['pvFirstMove']:
            raise_to('HIGH', f'{side}:lateBestMoveChange')
        if any(item['lowerbound'] or item['upperbound'] for item in tail):
            raise_to('HIGH', f'{side}:bound')
        mate_kinds = [None if item['mate'] is None else
                      (1 if item['mate'] > 0 else -1 if item['mate'] < 0 else 0)
                      for item in tail]
        if mate_kinds[0] != mate_kinds[1]:
            raise_to('HIGH', f'{side}:mateTransition')

    drift = (_iteration_ep_drift(before, color)
             + _iteration_ep_drift(after, color))
    distances = _threshold_distances(classification)
    thresholds = [*distances['epLoss'].values()]
    thresholds.extend(distances['mateLoss'].values())
    if distances['greatGroupGap'] is not None:
        thresholds.append(distances['greatGroupGap'])
    thresholds.extend(distances[name] for name in
                      ('brilliantQualityLoss', 'brilliantPlayedEp')
                      if distances[name] is not None)
    if classification.get('opportunityGain') is not None:
        thresholds.extend(distances[name] for name in
                          ('beforeEp_0.70', 'afterEp_0.65',
                           'opportunityGain_0.15'))
    nearest = min(thresholds)
    if drift > 0 and nearest <= drift:
        raise_to('MEDIUM', 'thresholdWithinObservedDrift')
    if drift > 0.05 and nearest <= drift / 2:
        raise_to('HIGH', 'largeDriftNearThreshold')
    return {'level': level, 'reasons': reasons or ['stableAtObservedDepths'],
            'observedEpDrift': round(drift, 6),
            'nearestThresholdDistance': round(nearest, 6)}


def _reliability_score_snapshot(result):
    return {
        'cp': result.get('cp'),
        'mate': result.get('mate'),
        'best': result.get('best'),
        'depth': result.get('depth'),
        'searchMeta': result.get('searchMeta'),
        'iterations': result.get('iterations', []),
        'second': result.get('second'),
        'secondCp': result.get('secondCp'),
        'secondMate': result.get('secondMate'),
        'secondSearchMeta': result.get('secondSearchMeta'),
        'secondIterations': result.get('secondIterations', []),
        'searchMs': result.get('searchMs'),
        'secondSearchMs': result.get('secondSearchMs'),
    }


def _append_reliability_records(pgn, records, labels, *, nodes=None,
                                stage=None, risks=None):
    """Append search observations without starting additional engine work."""
    if RELIABILITY_LOG_PATH is None:
        return 0
    nodes = FULL_GAME_ANALYSIS_NODES if nodes is None else nodes
    stage = stage or f'{nodes // 1000}k'
    game_id = hashlib.sha256(pgn.encode('utf-8')).hexdigest()[:16]
    lines = []
    for ply, (record, classification) in enumerate(zip(records, labels), 1):
        if record['opening']:
            continue
        before_fen = record['before'].fen()
        before_fen_after = record['after'].fen()
        exact = stage != 'selective'
        before = _cache_get(before_fen, 1, nodes=nodes, exact=exact)
        after = _cache_get(before_fen_after, 1, nodes=nodes, exact=exact)
        if before is None or after is None:
            continue
        before_budget = _cache_primary_budget(before_fen, nodes)
        after_budget = _cache_primary_budget(before_fen_after, nodes)
        payload = {
            'schemaVersion': 2,
            'gameId': game_id,
            'ply': ply,
            'stage': stage,
            'fenHash': hashlib.sha256(
                before_fen.encode('utf-8')).hexdigest()[:16],
            'playedMove': record['move']['uci'],
            'engine': {
                'id': ACTIVE_ENGINE_ID,
                'name': ENGINE_SPECS.get(ACTIVE_ENGINE_ID, {}).get('name'),
                'version': STOCKFISH_VERSION,
                'threads': engine_config(ACTIVE_ENGINE_ID).get('Threads', 1)
                if ACTIVE_ENGINE_ID in ENGINE_SPECS else ANALYSIS_THREADS,
                'hashMb': engine_config(ACTIVE_ENGINE_ID).get('Hash', 128)
                if ACTIVE_ENGINE_ID in ENGINE_SPECS else ANALYSIS_ENGINE_CONFIG['Hash'],
                'multipv': 1,
                'nodes': nodes,
                'evaluationFormula': EVALUATION_FORMULA_VERSION,
            },
            'before': _reliability_score_snapshot(before),
            'after': _reliability_score_snapshot(after),
            'analysisBudgetNodes': nodes if exact else min(before_budget, after_budget),
            'beforeBudgetNodes': nodes if exact else before_budget,
            'afterBudgetNodes': nodes if exact else after_budget,
            'classAtBudget': classification['label'],
            'lossAtBudget': classification.get('epLoss'),
            'rawLossAtBudget': classification.get('rawEpLoss'),
            'signedEpLoss': classification.get('signedEpLoss'),
            'thresholdDistances': _threshold_distances(classification),
            'classification': classification,
            'riskAtBudget': _reliability_risk(record, classification),
        }
        if risks:
            payload['risk50'] = risks[ply - 1]
        if stage == 'selective':
            payload['class_selective'] = classification['label']
        else:
            payload[f'class_{stage}'] = classification['label']
            payload[f'loss_{stage}'] = classification.get('epLoss')
        lines.append(json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
    if not lines:
        return 0
    with RELIABILITY_LOG_LOCK:
        RELIABILITY_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with RELIABILITY_LOG_PATH.open('a', encoding='utf-8') as destination:
            destination.write('\n'.join(lines) + '\n')
    return len(lines)


def _affected_record_indices(records, updated_fens):
    """Return non-Book ply indices whose before, after, or prior FEN changed."""
    if not updated_fens:
        return []
    affected = []
    for idx, record in enumerate(records):
        if record['opening']:
            continue
        before_fen = record['before'].fen()
        after_fen = record['after'].fen()
        prior_fen = None
        if idx > 0:
            prior_fen = records[idx - 1]['before'].fen()
        elif record['before'].move_stack:
            prior = record['before'].copy()
            prior.pop()
            prior_fen = prior.fen()
        if (before_fen in updated_fens
                or after_fen in updated_fens
                or (prior_fen is not None and prior_fen in updated_fens)):
            affected.append(idx)
    return affected


def _un_cached_brilliant_worst_nodes(board):
    legal_count = board.legal_moves.count()
    if legal_count <= 1:
        return 0
    total = 0
    count = min(3, legal_count)
    with CACHE_LOCK:
        while True:
            if candidate_cache_key(board, BRILLIANT_ANALYSIS_NODES, count) not in CACHE:
                total += BRILLIANT_ANALYSIS_NODES
            if count >= legal_count:
                break
            count = min(count * 2, legal_count)
    return total


def _un_cached_great_worst_nodes(board):
    legal_count = board.legal_moves.count()
    if legal_count <= 1:
        return 0
    count = min(3, legal_count)
    total = 0
    with CACHE_LOCK:
        if candidate_cache_key(board, GREAT_ANALYSIS_NODES, count) not in CACHE:
            total += GREAT_ANALYSIS_NODES
        if candidate_cache_key(board, GREAT_VERIFICATION_NODES, count) not in CACHE:
            total += GREAT_VERIFICATION_NODES
    return total


def _ply_badge_priority_and_worst_case(records, idx):
    """Return (tier, worst_case_by_category) using cached pv1 and CPU features."""
    record = records[idx]
    move_data = record['move']
    board = record['before']
    move_uci = move_data['uci']
    color = move_data['color']
    move = chess.Move.from_uci(move_uci)
    if 'moveFeatures' not in record:
        record['moveFeatures'] = move_features(board, move)
    features = record['moveFeatures']
    if features['forced']:
        return 4, {}

    before = _cache_get(board.fen(), 1)
    after = _cache_get(record['after'].fen(), 1)
    before_ep = expected_points(before, color)
    after_ep = expected_points(after, color)
    raw_ep_loss = max(0.0, before_ep - after_ep)
    is_best = move_uci == before.get('best')
    mate_miss = missed_mate_opportunity(
        board, move, color, before, after, raw_ep_loss, is_best)
    generic_miss = False
    if not mate_miss:
        try:
            generic_miss, _ = miss_opportunity(
                board, color, before, after, before_ep, after_ep, raw_ep_loss,
                is_best, analysis_lookup=_full_game_cached_analysis)
        except RuntimeError:
            generic_miss = False
    if mate_miss or generic_miss:
        return 4, {}

    worst = {}
    opponent = 'b' if color == 'w' else 'w'
    mate_loss_eligible = (
        mate_distance_for_color(after, opponent) is not None
        and mate_distance_for_color(before, opponent) is None
        and not board.outcome(claim_draw=True)
        and not record['after'].outcome(claim_draw=True)
    )
    if mate_loss_eligible:
        worst['mate-loss'] = MATE_LOSS_MAX_NODES

    evidence = features.get('sacrificeEvidence')
    qualified = bool(evidence and evidence.get('qualified'))
    potential = bool(
        evidence and any(
            item.get('recoveryCandidate')
            for item in evidence.get('captures', [])))
    if qualified or potential:
        brilliant_worst = _un_cached_brilliant_worst_nodes(board)
        if brilliant_worst > 0:
            worst['brilliant'] = brilliant_worst
    if not qualified and potential:
        worst['brilliant-recovery'] = BRILLIANT_RECOVERY_MAX_NODES

    great_worst = _un_cached_great_worst_nodes(board)
    if great_worst > 0:
        worst['great'] = great_worst

    if mate_loss_eligible:
        tier = 0
    elif qualified:
        tier = 1
    elif potential:
        tier = 2
    elif worst:
        tier = 3
    else:
        tier = 4
    return tier, worst


def _classify_game_records(records, req_id, profile, *, nodes=None,
                           verification=False, progress_callback=None,
                           indices=None, existing_labels=None, budget=None):
    if indices is None:
        target_indices = list(range(len(records)))
        labels = [None] * len(records)
    else:
        target_indices = sorted(set(indices))
        labels = list(existing_labels)

    prior_boards = []
    for idx in target_indices:
        record = records[idx]
        if record['opening']:
            continue
        move_data = record['move']
        before_board = record['before']
        before = _cache_get(before_board.fen(), 1)
        after = _cache_get(record['after'].fen(), 1)
        color = move_data['color']
        before_ep = expected_points(before, color)
        after_ep = expected_points(after, color)
        ep_loss = max(0.0, before_ep - after_ep)
        is_best = move_data['uci'] == before.get('best')
        if (not is_best and len(before_board.move_stack) > 0
                and before_ep >= CLASSIFICATION['miss_min_before_ep']
                and ep_loss >= CLASSIFICATION['miss_min_ep_loss']
                and after_ep <= CLASSIFICATION['miss_max_after_ep']):
            prior = before_board.copy()
            prior.pop()
            prior_boards.append(prior)

    if not _prefetch_game_jobs(prior_boards, [], req_id, profile,
                               nodes=nodes, verification=verification,
                               budget=budget):
        return None

    work_indices = []
    for idx in target_indices:
        record = records[idx]
        move_data = record['move']
        if record['opening']:
            labels[idx] = classify(
                {}, {}, move_data['uci'], move_data['color'],
                record['before'], opening=record['opening'], req_id=req_id,
                request_scope='game')
        else:
            work_indices.append(idx)

    total_nonbook = len(work_indices)
    if progress_callback is not None and total_nonbook > 0:
        progress_callback({
            'type': 'progress',
            'stage': 'classify',
            'completed': 0,
            'total': total_nonbook,
            'totalPlies': len(records),
        })

    if budget is not None and budget.has_badge_caps() and work_indices:
        budget.reset_wave_ranks()
        prioritized = []
        for idx in work_indices:
            tier, worst = _ply_badge_priority_and_worst_case(records, idx)
            prioritized.append((tier, idx, worst))
        prioritized.sort(key=lambda item: (item[0], item[1]))
        ordered_tasks = [
            (rank, idx, worst)
            for rank, (_, idx, worst) in enumerate(prioritized)
        ]
    else:
        ordered_tasks = [(rank, idx, {}) for rank, idx in enumerate(work_indices)]

    def classify_index(idx):
        if not request_is_current('game', req_id):
            return None
        record = records[idx]
        move_data = record['move']
        before = _cache_get(record['before'].fen(), 1)
        after = _cache_get(record['after'].fen(), 1)
        if 'moveFeatures' not in record:
            record['moveFeatures'] = move_features(
                record['before'], chess.Move.from_uci(move_data['uci']))
        label = classify(
            before, after, move_data['uci'], move_data['color'],
            record['before'], req_id=req_id, request_scope='game',
            analysis_lookup=_full_game_cached_analysis, profile=profile,
            move_feature_data=record['moveFeatures'],
            budget=budget, ply=idx + 1)
        if label.get('stale'):
            return None
        return label

    entries = _analysis_pool_entries()
    if len(entries) > 1 and total_nonbook > 1:
        available = queue.Queue()
        for slot in entries:
            available.put(slot)
        progress_lock = threading.Lock()
        done_nonbook = 0

        def run_one(idx, handle=None):
            nonlocal done_nonbook
            if not request_is_current('game', req_id):
                return idx, None
            slot = available.get()
            try:
                with _bind_analysis_worker(*slot):
                    if budget is not None and handle is not None:
                        with budget.bind_handle(handle):
                            res = classify_index(idx)
                    else:
                        res = classify_index(idx)
            finally:
                available.put(slot)
            if res is None:
                return idx, None
            if progress_callback is not None:
                with progress_lock:
                    done_nonbook += 1
                    current_done = done_nonbook
                progress_callback({
                    'type': 'progress',
                    'stage': 'classify',
                    'completed': current_done,
                    'total': total_nonbook,
                    'totalPlies': len(records),
                })
            return idx, res

        with ThreadPoolExecutor(max_workers=len(entries)) as executor:
            if budget is not None and budget.has_badge_caps():
                budget.begin_wave(ordered_tasks)
                active = set()
                next_submit = 0

                def run_budget_task(idx, handle):
                    try:
                        return run_one(idx, handle)
                    finally:
                        budget.settle_task(handle)

                try:
                    while next_submit < len(ordered_tasks) or active:
                        while (next_submit < len(ordered_tasks)
                               and len(active) < len(entries)):
                            rank, idx, worst = ordered_tasks[next_submit]
                            handle = budget.try_start_task(rank, worst)
                            future = executor.submit(run_budget_task, idx, handle)
                            active.add(future)
                            next_submit += 1
                        if not active:
                            break
                        done_futures, _ = wait(
                            active, return_when=FIRST_COMPLETED)
                        for future in done_futures:
                            active.discard(future)
                            idx, res = future.result()
                            if res is None:
                                budget.abort_wave()
                                for pending in active:
                                    pending.cancel()
                                return None
                            labels[idx] = res
                except Exception:
                    budget.abort_wave()
                    for pending in active:
                        pending.cancel()
                    raise
            else:
                futures = [executor.submit(run_one, idx) for idx in work_indices]
                try:
                    for future in as_completed(futures):
                        idx, res = future.result()
                        if res is None:
                            for pending in futures:
                                pending.cancel()
                            return None
                        labels[idx] = res
                except Exception:
                    for pending in futures:
                        pending.cancel()
                    raise
    else:
        done_nonbook = 0
        if len(entries) == 1:
            slot_ctx = _bind_analysis_worker(*entries[0])
        else:
            slot_ctx = None
        if slot_ctx is not None:
            slot_ctx.__enter__()
        try:
            if budget is not None and budget.has_badge_caps():
                budget.begin_wave(ordered_tasks)
            for rank, idx, worst in ordered_tasks:
                handle = budget.try_start_task(rank, worst) if budget is not None else None
                try:
                    if budget is not None and handle is not None:
                        with budget.bind_handle(handle):
                            res = classify_index(idx)
                    else:
                        res = classify_index(idx)
                finally:
                    if budget is not None and handle is not None:
                        budget.settle_task(handle)
                if res is None:
                    if budget is not None and budget.has_badge_caps():
                        budget.abort_wave()
                    return None
                labels[idx] = res
                done_nonbook += 1
                if progress_callback is not None and total_nonbook > 0:
                    progress_callback({
                        'type': 'progress',
                        'stage': 'classify',
                        'completed': done_nonbook,
                        'total': total_nonbook,
                        'totalPlies': len(records),
                    })
        except Exception:
            if budget is not None and budget.has_badge_caps():
                budget.abort_wave()
            raise
        finally:
            if slot_ctx is not None:
                slot_ctx.__exit__(None, None, None)

    return labels


def _verification_cost(board, nodes):
    if terminal_analysis_result(board):
        return 0
    current = _cache_primary_budget(board.fen(), nodes)
    # Classification no longer requests a separate excluded-root PV2 search.
    return nodes if current is None else 0


def _verification_risk_weight(risk):
    reasons = risk.get('reasons', [])
    weight = 4 if risk['level'] == 'HIGH' else 1
    weight += 3 * ('largeDriftNearThreshold' in reasons)
    weight += 2 * ('thresholdWithinObservedDrift' in reasons)
    weight += 2 * ('consistencyWarning' in reasons)
    weight += 2 * any('lateBestMoveChange' in reason or
                      'mateTransition' in reason for reason in reasons)
    distance = max(0.005, risk.get('nearestThresholdDistance', 1.0))
    weight += min(4, risk.get('observedEpDrift', 0.0) / distance)
    return weight


def _record_verification_meta(records, ply):
    """Cache cache-independent board FENs, terminal flags, and prior FEN per ply."""
    record = records[ply]
    cached = record.get('_verifyMeta')
    if cached is not None:
        return cached
    before_board = record['before']
    after_board = record['after']
    prev_record = records[ply - 1] if ply > 0 else None
    if (prev_record is not None
            and prev_record['after'].move_stack == before_board.move_stack
            and prev_record['after'].root().fen() == before_board.root().fen()):
        prev_meta = prev_record.get('_verifyMeta')
        if prev_meta is not None:
            before_fen = prev_meta['afterFen']
            before_terminal = prev_meta['afterTerminal']
            prior_fen = prev_meta['beforeFen']
        else:
            before_fen = before_board.fen()
            before_terminal = bool(terminal_analysis_result(before_board))
            prior_fen = prev_record['before'].fen()
    else:
        before_fen = before_board.fen()
        before_terminal = bool(terminal_analysis_result(before_board))
        if before_board.move_stack:
            prior = before_board.copy(stack=1)
            prior.pop()
            prior_fen = prior.fen()
        else:
            prior_fen = None
    after_fen = after_board.fen()
    after_terminal = bool(terminal_analysis_result(after_board))
    meta = {
        'beforeFen': before_fen,
        'afterFen': after_fen,
        'beforeTerminal': before_terminal,
        'afterTerminal': after_terminal,
        'priorFen': prior_fen,
    }
    record['_verifyMeta'] = meta
    return meta


def _select_verifications(records, candidates, profile, position_targets,
                          budget_limit=None, req_id=None):
    """Greedily pick candidate pairs by risk per reserved node."""
    if not request_is_current('game', req_id):
        return None, None
    selected = []
    skipped = []
    if not candidates:
        return selected, skipped
    selective_cap = RELIABILITY_EXTRA_NODES if budget_limit is None else budget_limit

    primary_cached = {}
    prior_missing = {}
    dependents = {}
    heap = []

    def is_primary_cached(fen, target):
        key = (fen, target)
        hit = primary_cached.get(key)
        if hit is None:
            hit = _cache_primary_budget(fen, target) is not None
            primary_cached[key] = hit
        return hit

    def is_prior_missing(prior_fen):
        hit = prior_missing.get(prior_fen)
        if hit is None:
            hit = _cache_get(prior_fen, 1) is None
            prior_missing[prior_fen] = hit
        return hit

    def compute_cost(uncached_boards, prior_uncached_fen):
        total = 0
        for fen, req in uncached_boards:
            if position_targets.get(fen, 0) < req:
                total += req
        if (prior_uncached_fen is not None
                and position_targets.get(prior_uncached_fen, 0) == 0):
            total += FULL_GAME_ANALYSIS_NODES
        return total

    def push_entry(entry):
        cost = entry['cost']
        rank_tuple = (
            -entry['levelRank'],
            -(entry['weight'] / max(1, cost)),
            -entry['weight'],
            cost,
            entry['ply'],
            entry['orderIdx'],
            entry['version'],
            entry,
        )
        heapq.heappush(heap, rank_tuple)

    for order_idx, (ply, target, risk) in enumerate(candidates):
        if not request_is_current('game', req_id):
            return None, None
        meta = _record_verification_meta(records, ply)
        before_fen = meta['beforeFen']
        after_fen = meta['afterFen']
        if before_fen == after_fen:
            board_items = ((after_fen, meta['afterTerminal']),)
        else:
            board_items = (
                (before_fen, meta['beforeTerminal']),
                (after_fen, meta['afterTerminal']),
            )
        board_fens = tuple(fen for fen, _ in board_items)
        uncached_boards = tuple(
            (fen, target) for fen, is_terminal in board_items
            if not is_terminal and not is_primary_cached(fen, target)
        )
        prior_fen = meta['priorFen']
        prior_uncached = (
            prior_fen if (prior_fen is not None and is_prior_missing(prior_fen))
            else None
        )
        level_rank = 2 if risk['level'] == 'HIGH' else 1
        weight = _verification_risk_weight(risk)
        cost = compute_cost(uncached_boards, prior_uncached)
        entry = {
            'ply': ply,
            'target': target,
            'orderIdx': order_idx,
            'levelRank': level_rank,
            'weight': weight,
            'cost': cost,
            'version': 0,
            'active': True,
            'boardFens': board_fens,
            'uncachedBoards': uncached_boards,
            'priorUncachedFen': prior_uncached,
        }
        for fen in board_fens:
            dependents.setdefault(fen, []).append(entry)
        if prior_uncached is not None:
            dependents.setdefault(prior_uncached, []).append(entry)
        push_entry(entry)

    while heap:
        if not request_is_current('game', req_id):
            return None, None
        _, _, _, cost, ply, _, version, entry = heapq.heappop(heap)
        if not entry['active'] or version != entry['version']:
            continue
        entry['active'] = False
        if profile['additionalNodesReserved'] + cost > selective_cap:
            skipped.append(ply + 1)
            continue
        profile['additionalNodesReserved'] += cost
        profile['additionalNodesPeakReserved'] = max(
            profile['additionalNodesPeakReserved'],
            profile['additionalNodesReserved'])
        selected.append(ply + 1)
        target = entry['target']
        seen_deps = set()
        for fen in entry['boardFens']:
            prev_target = position_targets.get(fen, 0)
            if target > prev_target:
                position_targets[fen] = target
                for dep in dependents.get(fen, ()):
                    if dep['active']:
                        dep_key = id(dep)
                        if dep_key not in seen_deps:
                            seen_deps.add(dep_key)
                            new_cost = compute_cost(
                                dep['uncachedBoards'], dep['priorUncachedFen'])
                            if new_cost != dep['cost']:
                                dep['cost'] = new_cost
                                dep['version'] += 1
                                push_entry(dep)
    return selected, skipped


def _run_verification_targets(records, position_targets, req_id, profile,
                              progress_callback=None, wave=None,
                              total_plies=None, budget=None):
    boards = {board.fen(): board for record in records for board in
              (record['before'], record['after'])}
    batches = []
    for nodes in sorted(set(position_targets.values())):
        selected = [boards[fen] for fen, target in position_targets.items()
                    if target == nodes]
        if selected:
            batches.append((nodes, selected))
    if not batches:
        return True, set()
    total_targets = sum(len(selected) for _, selected in batches)
    completed_before = 0
    plies_count = total_plies if total_plies is not None else len(records)
    updated_fens = set()
    for nodes, selected in batches:
        def batch_progress(event, offset=completed_before):
            if progress_callback is None:
                return
            current_done = min(total_targets, offset + event.get('completed', 0))
            progress_callback({
                'type': 'progress',
                'stage': 'verify',
                'wave': wave,
                'completed': current_done,
                'total': total_targets,
                'totalPlies': plies_count,
            })

        if not _prefetch_game_jobs(
                selected, [], req_id, profile, nodes=nodes, verification=True,
                progress_callback=batch_progress if progress_callback is not None else None,
                stage='verify', wave=wave, total_plies=plies_count,
                updated_fens=updated_fens, budget=budget):
            return False, set()
        completed_before += len(selected)
    return True, updated_fens


def _verify_candidate_waves(records, candidates, position_targets, req_id,
                            profile, *, progress_callback=None,
                            prev_labels=None, wave_counter=None,
                            total_plies=None, budget=None):
    """Refund unused reservations after each wave and spend the remaining budget."""
    pending = list(candidates)
    chosen = []
    labels = None
    existing_labels = list(prev_labels) if prev_labels is not None else None
    if wave_counter is None:
        wave_counter = [0]
    selective_limit = budget.selective_limit() if budget is not None else RELIABILITY_EXTRA_NODES
    while pending:
        selected, _ = _select_verifications(
            records, pending, profile, position_targets,
            budget_limit=selective_limit, req_id=req_id)
        if selected is None:
            return None, None, None
        if not selected:
            return chosen, [ply + 1 for ply, _, _ in pending], labels
        chosen.extend(selected)
        selected_set = set(selected)
        pending = [item for item in pending if item[0] + 1 not in selected_set]
        wave_counter[0] += 1
        wave_num = wave_counter[0]
        ok, updated_fens = _run_verification_targets(
            records, position_targets, req_id, profile,
            progress_callback=progress_callback, wave=wave_num,
            total_plies=total_plies, budget=budget)
        if not ok:
            return None, None, None
        if existing_labels is not None:
            affected = _affected_record_indices(records, updated_fens)
            if affected:
                labels = _classify_game_records(
                    records, req_id, profile, verification=True,
                    indices=affected, existing_labels=existing_labels,
                    budget=budget)
            else:
                labels = list(existing_labels)
        else:
            labels = _classify_game_records(
                records, req_id, profile, verification=True, budget=budget)
        if labels is None:
            return None, None, None
        if progress_callback is not None and prev_labels is not None:
            changed = [
                {'index': idx, 'label': new}
                for idx, (old, new) in enumerate(zip(prev_labels, labels))
                if old != new
            ]
            if changed:
                progress_callback({
                    'type': 'updates',
                    'stage': 'verify',
                    'wave': wave_num,
                    'updates': changed,
                })
        existing_labels = list(labels)
        if prev_labels is not None:
            prev_labels[:] = labels
        profile['additionalNodesReserved'] = profile['additionalNodes']
    return chosen, [], labels


def _full_game_result_cache_key(game, records, reliability_mode, budget):
    selected_id = ACTIVE_ENGINE_ID or 'unselected'
    selected_config = (engine_config(selected_id)
                       if selected_id in ENGINE_SPECS else ANALYSIS_ENGINE_CONFIG)
    moves_sig = hashlib.sha256(
        (game['positions'][0] + '|' + ' '.join(m['uci'] for m in game['moves'])).encode()
    ).hexdigest()
    openings_sig = hashlib.sha256(
        ','.join(
            json.dumps(r['opening'], sort_keys=True) if r['opening'] else ''
            for r in records
        ).encode()
    ).hexdigest()
    params_sig = (
        f'engine={selected_id}:sf{STOCKFISH_VERSION}:'
        f't{selected_config.get("Threads", 1)}:h{selected_config.get("Hash", 128)}:'
        f'v={EVALUATION_FORMULA_VERSION}:mode={reliability_mode}:'
        f'lim={budget.total_limit}:n={FULL_GAME_ANALYSIS_NODES}:'
        f'gn={GREAT_ANALYSIS_NODES}:gvn={GREAT_VERIFICATION_NODES}:'
        f'bn={BRILLIANT_ANALYSIS_NODES}:brn={BRILLIANT_RECOVERY_MAX_NODES}:'
        f'vb={VERIFICATION_BUDGETS}')
    return f'full-game-result|{params_sig}|{moves_sig}|{openings_sig}'


def analyse_full_game(pgn, req_id=None, reliability_mode='selective',
                      progress_callback=None, budget=None):
    """Classify a game, then verify risky plies within a reserved node budget."""
    if reliability_mode not in ('baseline', 'selective', 'calibration'):
        raise ValueError('Unknown reliability mode')
    started = time.perf_counter()
    game = parse(pgn)
    board = chess.Board(game['positions'][0])
    records = []
    primary_boards = []

    for move_data in game['moves']:
        opening = opening_for_move(board, move_data['uci'])
        before_board = board.copy()
        board.push_uci(move_data['uci'])
        after_board = board.copy()
        record = {
            'move': move_data,
            'opening': opening,
            'before': before_board,
            'after': after_board,
        }
        records.append(record)
        if not opening:
            primary_boards.extend((before_board, after_board))

    def emit(event):
        if progress_callback is not None and request_is_current('game', req_id):
            progress_callback(event)

    def cancelled_result():
        if progress_callback is not None:
            try:
                progress_callback({'type': 'cancelled', 'stale': True})
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
        return {'scores': [], 'labels': [], 'stale': True}

    profile = _new_game_profile()
    budget_is_fresh = False
    if budget is None:
        budget = GameExtraBudget(
            total_limit=GAME_EXTRA_NODES_BUDGET,
            reliability_mode=reliability_mode,
        )
        budget_is_fresh = True
    else:
        budget_is_fresh = (budget.summary().get('totalExtraRequestedNodes', 0) == 0)

    game_cache_key = (
        _full_game_result_cache_key(game, records, reliability_mode, budget)
        if budget_is_fresh else None
    )
    if game_cache_key is not None:
        if not request_is_current('game', req_id):
            return cancelled_result()
        with CACHE_LOCK:
            cached_game = CACHE.get(game_cache_key)
        if cached_game is not None:
            cached_labels = cached_game['labels']
            hit_profile = dict(cached_game['profile'])
            hit_profile['engineCalls'] = 0
            hit_profile['cacheHits'] = max(1, len(cached_labels))
            hit_profile['cacheMisses'] = 0
            hit_profile['gameCacheHit'] = True
            hit_profile['wallMs'] = round((time.perf_counter() - started) * 1000, 3)
            hit_profile['engineComputeMs'] = 0.0
            hit_profile['lockWaitMs'] = 0.0
            hit_profile['callDurationsMs'] = []
            if not request_is_current('game', req_id):
                return cancelled_result()
            emit({'type': 'complete', 'labels': cached_labels, 'profile': hit_profile})
            return {'scores': [], 'labels': cached_labels, 'profile': hit_profile}
    register_active_game_budget(budget)
    pool_used = False
    try:
        with FULL_GAME_ANALYSIS_LOCK:
            if not request_is_current('game', req_id):
                return cancelled_result()
            if ACTIVE_ENGINE_ID and (
                    ANALYSIS_ENGINE is None
                    or (ANALYSIS_ENGINES and len(ANALYSIS_ENGINES) < ANALYSIS_WORKERS)):
                _ensure_analysis_pool(min_workers=ANALYSIS_WORKERS)
            if ACTIVE_ENGINE_ID and ANALYSIS_ENGINES:
                _cancel_analysis_pool_idle_timer()
                pool_used = True
                with _ANALYSIS_POOL_IDLE_LOCK:
                    global _ANALYSIS_POOL_ACTIVE_USERS
                    _ANALYSIS_POOL_ACTIVE_USERS += 1
            if not _prefetch_game_jobs(
                    primary_boards, [], req_id, profile,
                    progress_callback=emit if progress_callback is not None else None,
                    stage='positions', total_plies=len(records),
                    budget=budget):
                return cancelled_result()

            labels = _classify_game_records(
                records, req_id, profile,
                progress_callback=emit if progress_callback is not None else None,
                budget=budget)
            if labels is None:
                return cancelled_result()
            emit({'type': 'baseline', 'labels': labels, 'totalPlies': len(records)})
            prev_labels = list(labels)
            baseline_labels = [label['label'] for label in labels]
            risks50 = [_reliability_risk(record, label)
                       for record, label in zip(records, labels)]
            profile['reliabilityRecords'] = _append_reliability_records(
                pgn, records, labels, risks=risks50)
            reliability = {
                'policy': reliability_mode,
                'extraNodesBudget': budget.selective_limit(),
                'riskCounts': {level: sum(risk['level'] == level for risk in risks50)
                               for level in ('LOW', 'MEDIUM', 'HIGH')},
                'selected100k': [], 'selected250k': [], 'skippedBudget': [],
                'classChanges': [],
            }
            if reliability_mode == 'calibration':
                for wave_idx, nodes in enumerate(VERIFICATION_BUDGETS, 1):
                    if not _prefetch_game_jobs(
                            primary_boards, [], req_id, profile,
                            nodes=nodes, verification=True,
                            progress_callback=emit if progress_callback is not None else None,
                            stage='verify', wave=wave_idx,
                            total_plies=len(records), budget=budget):
                        return cancelled_result()
                    labels = _classify_game_records(
                        records, req_id, profile, nodes=nodes, verification=True,
                        budget=budget)
                    if labels is None:
                        return cancelled_result()
                    if progress_callback is not None:
                        changed = [
                            {'index': idx, 'label': new}
                            for idx, (old, new) in enumerate(zip(prev_labels, labels))
                            if old != new
                        ]
                        if changed:
                            emit({'type': 'updates', 'stage': 'verify',
                                  'wave': wave_idx, 'updates': changed})
                        prev_labels = list(labels)
                    profile['reliabilityRecords'] += _append_reliability_records(
                        pgn, records, labels, nodes=nodes, risks=risks50)
            elif reliability_mode == 'selective':
                if not request_is_current('game', req_id):
                    return cancelled_result()
                position_targets = {}
                wave_counter = [0]
                first_candidates = [
                    (ply, 250000 if risk['level'] == 'HIGH' else 100000,
                     risk)
                    for ply, risk in enumerate(risks50)
                    if risk['level'] != 'LOW']
                selected, skipped, verified_labels = _verify_candidate_waves(
                    records, first_candidates, position_targets, req_id, profile,
                    progress_callback=emit if progress_callback is not None else None,
                    prev_labels=prev_labels, wave_counter=wave_counter,
                    total_plies=len(records), budget=budget)
                if selected is None:
                    return cancelled_result()
                reliability['skippedBudget'].extend(skipped)
                for ply in selected:
                    target = (250000 if risks50[ply - 1]['level'] == 'HIGH'
                              else 100000)
                    reliability['selected250k' if target == 250000 else
                                'selected100k'].append(ply)
                if selected:
                    labels = verified_labels
                    second_candidates = []
                    for ply in reliability['selected100k']:
                        risk = _reliability_risk(records[ply - 1], labels[ply - 1])
                        if (risk['level'] != 'LOW' or
                                labels[ply - 1]['label'] != baseline_labels[ply - 1]):
                            second_candidates.append((ply - 1, 250000, risk))
                    escalated, skipped_again, escalated_labels = _verify_candidate_waves(
                        records, second_candidates, position_targets, req_id,
                        profile,
                        progress_callback=emit if progress_callback is not None else None,
                        prev_labels=prev_labels, wave_counter=wave_counter,
                        total_plies=len(records), budget=budget)
                    if escalated is None:
                        return cancelled_result()
                    reliability['selected250k'].extend(escalated)
                    reliability['skippedBudget'].extend(skipped_again)
                    if escalated:
                        labels = escalated_labels
                    profile['reliabilityRecords'] += _append_reliability_records(
                        pgn, records, labels, stage='selective', risks=risks50)
            reliability['classChanges'] = [
                {'ply': ply, 'from': old, 'to': label['label']}
                for ply, (old, label) in enumerate(zip(baseline_labels, labels), 1)
                if old != label['label']]
            reliability['skippedBudget'] = sorted(set(reliability['skippedBudget']))
            for skipped_ply in reliability['skippedBudget']:
                target = (250000 if risks50[skipped_ply - 1]['level'] == 'HIGH'
                          else 100000)
                budget.record_selective_skip(
                    ply=skipped_ply, nodes=target,
                    fen=records[skipped_ply - 1]['before'].fen())
            reliability['budgetExhausted'] = bool(reliability['skippedBudget'])
            reliability['additionalNodesReserved'] = profile['additionalNodesReserved']
            reliability['additionalNodesPeakReserved'] = profile['additionalNodesPeakReserved']
            reliability['additionalNodesActual'] = profile['additionalNodes']
            reliability['plyOutcomes'] = [
                {'ply': ply, 'risk': risk['level'], 'reasons': risk['reasons'],
                 'beforeNodes': _cache_primary_budget(record['before'].fen()),
                 'afterNodes': _cache_primary_budget(record['after'].fen()),
                 'label': label['label'],
                 'status': ('book' if record['opening'] else
                            'forced' if label.get('forced') else
                            'verified250k' if ply in reliability['selected250k'] else
                            'verified100k' if ply in reliability['selected100k'] else
                            'budgetSkipped' if ply in reliability['skippedBudget'] else
                            'accepted50k')}
                for ply, (record, risk, label) in
                enumerate(zip(records, risks50, labels), 1)]
            profile['reliability'] = reliability
    finally:
        unregister_active_game_budget(budget)
        if pool_used:
            with _ANALYSIS_POOL_IDLE_LOCK:
                _ANALYSIS_POOL_ACTIVE_USERS = max(0, _ANALYSIS_POOL_ACTIVE_USERS - 1)
            _schedule_analysis_pool_idle_shutdown()
    extra_budget_summary = budget.summary()
    profile['extraBudget'] = extra_budget_summary
    profile['totalExtraRequestedNodes'] = extra_budget_summary['totalExtraRequestedNodes']
    profile['totalExtraReportedNodes'] = extra_budget_summary['totalExtraReportedNodes']
    profile['skippedChecksCount'] = len(extra_budget_summary['skippedChecks'])
    requested_fens = profile.pop('_requestedFens')
    profile.pop('_lock')
    profile['duplicateFenCount'] = len(requested_fens) - len(set(requested_fens))
    profile['uniqueFenCount'] = len(set(requested_fens))
    profile['wallMs'] = round((time.perf_counter() - started) * 1000, 3)
    profile['engineComputeMs'] = round(profile['engineComputeMs'], 3)
    profile['lockWaitMs'] = round(profile['lockWaitMs'], 3)
    depths = [call['depth'] for call in profile['callDurationsMs']]
    profile['averageDepth'] = (
        round(sum(depths) / len(depths), 3) if depths else None)
    if depths:
        ordered_depths = sorted(depths)
        midpoint = len(ordered_depths) // 2
        profile['medianDepth'] = (
            ordered_depths[midpoint] if len(ordered_depths) % 2
            else (ordered_depths[midpoint - 1] + ordered_depths[midpoint]) / 2)
    else:
        profile['medianDepth'] = None
    if not request_is_current('game', req_id):
        return cancelled_result()
    result = {'scores': [], 'labels': labels, 'profile': profile}
    if game_cache_key is not None:
        with CACHE_LOCK:
            CACHE[game_cache_key] = {'labels': labels, 'profile': profile}
    emit({'type': 'complete', 'labels': labels, 'profile': profile})
    return result

class _HttpValidationError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class Handler(BaseHTTPRequestHandler):
    MAX_POST_BYTES = 2_000_000

    def _header_values(self, name):
        if hasattr(self.headers, 'get_all'):
            return self.headers.get_all(name) or []
        val = self.headers.get(name)
        if val is None:
            for k, v in self.headers.items():
                if k.lower() == name.lower():
                    return [v]
            return []
        return [val]

    def _validate_local_request(self, *, check_origin=False):
        port = self.server.server_port
        allowed_hosts = {
            f'127.0.0.1:{port}',
            f'localhost:{port}',
            f'[::1]:{port}',
        }
        host_values = self._header_values('Host')
        if len(host_values) > 1:
            raise _HttpValidationError(400, 'Conflicting Host headers')
        if host_values:
            host = host_values[0].strip().lower()
            if host not in allowed_hosts:
                raise _HttpValidationError(403, 'Only local host requests allowed')
        elif getattr(self, 'request_version', '') == 'HTTP/1.1':
            raise _HttpValidationError(400, 'Missing Host header')

        if check_origin:
            allowed_origins = {
                f'http://127.0.0.1:{port}',
                f'http://localhost:{port}',
                f'http://[::1]:{port}',
            }
            origin_values = self._header_values('Origin')
            if len(origin_values) > 1:
                raise _HttpValidationError(403, 'Conflicting Origin headers')
            if origin_values and origin_values[0].strip().lower() not in allowed_origins:
                raise _HttpValidationError(403, 'Only local app requests allowed')
            sec_fetch_values = self._header_values('Sec-Fetch-Site')
            if any(v.strip().lower() == 'cross-site' for v in sec_fetch_values):
                raise _HttpValidationError(403, 'Cross-site requests are not allowed')

    def _read_json_body(self):
        te_values = [v.strip() for v in self._header_values('Transfer-Encoding') if v.strip()]
        if te_values:
            raise _HttpValidationError(400, 'Unsupported Transfer-Encoding')
        cl_values = self._header_values('Content-Length')
        if len(cl_values) > 1:
            raise _HttpValidationError(400, 'Conflicting Content-Length headers')
        if not cl_values or not cl_values[0].strip():
            raise _HttpValidationError(411, 'Content-Length header is required')
        raw_cl = cl_values[0].strip()
        if not re.fullmatch(r'[0-9]+', raw_cl):
            raise _HttpValidationError(400, 'Invalid Content-Length')
        size = int(raw_cl)
        if size == 0:
            raise _HttpValidationError(400, 'Empty request body')
        if size > self.MAX_POST_BYTES:
            raise _HttpValidationError(413, 'Request body too large (2 MB maximum)')
        raw = self.rfile.read(size)
        if not raw:
            raise _HttpValidationError(400, 'Empty request body')
        try:
            text = raw.decode('utf-8')
            data = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _HttpValidationError(400, 'Invalid JSON body') from exc
        if not isinstance(data, dict):
            raise _HttpValidationError(400, 'JSON body must be an object')
        return data

    def send(self, status, value, content='application/json'):
        raw = value if isinstance(value, bytes) else value.encode('utf-8') if isinstance(value, str) else json.dumps(value).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content + '; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        try:
            self._validate_local_request(check_origin=False)
        except _HttpValidationError as exc:
            self.send(exc.status, {'error': exc.message})
            return
        if self.path == '/':
            self.send(200, (ROOT / 'index.html').read_text(encoding='utf-8'), 'text/html')
        elif self.path == '/board-interactions.js':
            self.send(200, (ROOT / 'board-interactions.js').read_text(encoding='utf-8'), 'text/javascript')
        elif self.path.startswith('/pieces/') or self.path.startswith('/assets/'):
            prefix = 'pieces' if self.path.startswith('/pieces/') else 'assets'
            asset = (ROOT / self.path.lstrip('/')).resolve()
            allowed_root = (ROOT / prefix).resolve()
            if asset.is_file() and allowed_root in asset.parents:
                content_type = {
                    '.svg': 'image/svg+xml',
                    '.png': 'image/png',
                    '.jpg': 'image/jpeg',
                    '.jpeg': 'image/jpeg',
                    '.mp3': 'audio/mpeg',
                    '.ogg': 'audio/ogg',
                }.get(asset.suffix.lower(), 'application/octet-stream')
                self.send(200, asset.read_bytes(), content_type)
            else:
                self.send(404, {'error': 'Not found'})
        elif self.path == '/api/status':
            with ENGINE_STATE_LOCK:
                self.send(200, {
                    'name': ENGINE_SPECS[ACTIVE_ENGINE_ID]['name']
                    if (LIVE_ENGINE or ANALYSIS_ENGINE) and ACTIVE_ENGINE_ID in ENGINE_SPECS else None,
                    'engineId': ACTIVE_ENGINE_ID,
                    'analysisName': (ANALYSIS_ENGINE.id['name'] if ANALYSIS_ENGINE
                                     else LIVE_ENGINE.id['name'] if LIVE_ENGINE else None),
                    'liveName': LIVE_ENGINE.id['name'] if LIVE_ENGINE else None,
                    'analysisWorkers': len(ANALYSIS_ENGINES),
                    'analysisThreads': engine_config(ACTIVE_ENGINE_ID).get('Threads', 1)
                    if ACTIVE_ENGINE_ID in ENGINE_SPECS else None,
                    'engines': engine_catalog_status(),
                })
        else:
            self.send(404, {'error': 'Not found'})

    def do_POST(self):
        try:
            self._validate_local_request(check_origin=True)
            data = self._read_json_body()
            if self.path == '/api/connect':
                result = connect(data['engineId'])
            elif self.path == '/api/pgn':
                result = parse(data['pgn'])
            elif self.path == '/api/chesscom-avatars':
                result = (resolve_chesscom_avatars(data.get('players', {}), data.get('gameId'))
                          if data.get('source') == 'chess.com' else {'players': {}})
            elif self.path == '/api/position':
                req_id = request_id_from(data)
                if not advance_request('live', req_id):
                    result = {'stale': True}
                else:
                    result = snapshot(position(data))
            elif self.path == '/api/analyse':
                req_id = request_id_from(data)
                result = analyse(position(data), req_id=req_id)
            elif self.path == '/api/classify':
                req_id = request_id_from(data)
                result = classify_last_move(data, req_id=req_id)
            elif self.path.startswith('/api/live'):
                req_id = request_id_from(data)
                is_current = advance_request('live', req_id)
                board = position(data)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'keep-alive')
                self.end_headers()
                if not is_current or board.outcome(claim_draw=True):
                    return
                try:
                    def emit(payload):
                        msg = f"data: {json.dumps(payload)}\n\n"
                        self.wfile.write(msg.encode('utf-8'))
                        self.wfile.flush()

                    stream_live_analysis(board, req_id, emit)
                except Exception as e:
                    print('Live analysis stopped:', e)
                return
            elif self.path == '/api/game':
                req_id = request_id_from(data)
                if not advance_request('game', req_id):
                    self.send(200, {'scores': [], 'labels': [], 'stale': True})
                    return
                result = analyse_full_game(data['pgn'], req_id=req_id)
            elif self.path == '/api/game/cancel':
                target_id = data['targetId'] if 'targetId' in data else data.get('id')
                result = cancel_game_request(target_id)
            elif self.path == '/api/game/stream':
                req_id = request_id_from(data)
                pgn = data['pgn']
                parse(pgn)
                is_current = advance_request('game', req_id)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'close')
                self.end_headers()
                self.close_connection = True
                if not is_current:
                    try:
                        self.wfile.write(
                            f"data: {json.dumps({'type': 'cancelled', 'stale': True})}\n\n".encode('utf-8'))
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return

                sse_lock = threading.Lock()

                def emit_sse(event):
                    try:
                        msg = f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                        with sse_lock:
                            self.wfile.write(msg.encode('utf-8'))
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        if req_id is not None:
                            cancel_game_request(req_id)
                        raise

                try:
                    analyse_full_game(pgn, req_id=req_id, progress_callback=emit_sse)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    if req_id is not None:
                        cancel_game_request(req_id)
                except Exception as exc:
                    try:
                        emit_sse({'type': 'error', 'error': str(exc)})
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                return
            else:
                raise ValueError('Unknown endpoint')
            self.send(200, result)
        except _HttpValidationError as exc:
            self.send(exc.status, {'error': exc.message})
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self.send(400, {'error': str(exc)})

class SingleInstanceHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        exclusive_use = getattr(socket, 'SO_EXCLUSIVEADDRUSE', None)
        if exclusive_use is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive_use, 1)
        super().server_bind()

if __name__ == '__main__':
    clear_terminal()
    address = 'http://127.0.0.1:8765'
    try:
        server = SingleInstanceHTTPServer(('127.0.0.1', 8765), Handler)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 10048 or exc.errno in (98, 10048):
            print(f'Chess Analysis zaten çalışıyor: {address}. Mevcut pencereyi kullanın veya önce çalışan sunucuyu kapatın.', flush=True)
            raise SystemExit(0)
        raise
    BOOK_MOVES = load_book_moves()
    preferred_engine = os.environ.get('STOCKFISH_ENGINE_ID', DEFAULT_ENGINE_ID)
    if preferred_engine not in ENGINE_SPECS:
        preferred_engine = DEFAULT_ENGINE_ID
    candidates = list(dict.fromkeys((
        preferred_engine, DEFAULT_ENGINE_ID, 'stockfish-19-lite')))
    for candidate in candidates:
        if engine_available(candidate)[0]:
            try:
                connect(candidate)
                break
            except Exception as exc:
                print(f'{ENGINE_SPECS[candidate]["name"]} could not start: {exc}', flush=True)
    engine_name = (ENGINE_SPECS[ACTIVE_ENGINE_ID]['name']
                   if (LIVE_ENGINE or ANALYSIS_ENGINE) and ACTIVE_ENGINE_ID in ENGINE_SPECS
                   else f'Stockfish {STOCKFISH_VERSION} · engine not connected')
    render_startup_status(engine_name, address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        # Ctrl+C is an intentional user shutdown, so keep the console clean.
        print('Server kapatılıyor...', flush=True)
    finally:
        cleanup_runtime(server)
        print('✓ Çıkış tamamlandı.', flush=True)
