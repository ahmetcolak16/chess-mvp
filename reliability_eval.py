"""Collect and evaluate paired 50k/100k/250k chess reliability observations.

One PGN game per file. The trained model is diagnostic; app.py keeps its
explainable heuristic until a separate validation decision changes that policy.
"""

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

import app


FEATURES = (
    'ep_drift', 'threshold_distance', 'negative_signed_loss',
    'absolute_signed_loss', 'consistency_warning', 'late_best_changes',
    'bounds', 'mate_transitions', 'limited_history', 'before_depth',
    'after_depth',
)
SEVERITY = {'Book': 0, 'Brilliant': 0, 'Best': 0, 'Great': 0,
            'Excellent': 1, 'Good': 2, 'Inaccuracy': 3, 'Mistake': 4,
            'Blunder': 5, 'Miss': 5}


def read_jsonl(path):
    with Path(path).open(encoding='utf-8') as source:
        return [json.loads(line) for line in source if line.strip()]


def paired_records(path):
    grouped = {}
    for record in read_jsonl(path):
        if record.get('stage') not in ('50k', '100k', '250k'):
            continue
        grouped.setdefault((record['gameId'], record['ply']), {})[
            record['stage']] = record
    return [stages for stages in grouped.values()
            if all(stage in stages for stage in ('50k', '100k', '250k'))]


def features(record):
    risk = record.get('risk50') or record.get('riskAtBudget') or {}
    reasons = risk.get('reasons', [])
    signed = record.get('signedEpLoss') or 0.0
    return [
        risk.get('observedEpDrift', 0.0),
        risk.get('nearestThresholdDistance', 1.0),
        max(0.0, -signed), abs(signed),
        float(record['classification'].get('consistencyWarning', False)),
        sum('lateBestMoveChange' in reason for reason in reasons),
        sum(':bound' in reason for reason in reasons),
        sum('mateTransition' in reason for reason in reasons),
        sum('limitedIterationHistory' in reason for reason in reasons),
        record['before'].get('depth') or 0,
        record['after'].get('depth') or 0,
    ]


def severe_flip(before, after):
    return before != after and max(SEVERITY[before], SEVERITY[after]) >= 4


def ratio(numerator, denominator):
    return None if not denominator else round(numerator / denominator, 4)


def percentile(values, percentage):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentage
    lower = math.floor(position)
    upper = math.ceil(position)
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) *
                 (position - lower), 3)


def evaluate(records_path, profiles_path):
    pairs = paired_records(records_path)
    profiles = {item['gameId']: item for item in read_jsonl(profiles_path)}
    examined = selected = flips = selected_flips = severe = selected_severe = 0
    accepted_errors = accepted = extra_nodes = 0
    baseline_calls = extra_calls = 0
    baseline_time = total_time = 0.0
    times = []
    for stages in pairs:
        base, gold = stages['50k'], stages['250k']
        profile = profiles.get(base['gameId'])
        if not profile:
            continue
        reliability = profile['selective']['reliability']
        chosen = set(reliability['selected100k']) | set(reliability['selected250k'])
        was_selected = base['ply'] in chosen
        flipped = base['classAtBudget'] != gold['classAtBudget']
        severe_change = flipped and severe_flip(
            base['classAtBudget'], gold['classAtBudget'])
        examined += 1
        selected += was_selected
        flips += flipped
        selected_flips += was_selected and flipped
        severe += severe_change
        selected_severe += was_selected and severe_change
        accepted += not was_selected
        accepted_errors += not was_selected and flipped
    for profile in profiles.values():
        extra_nodes += profile['selective']['additionalNodes']
        baseline_calls += profile['baseline']['engineCalls']
        extra_calls += profile['selective']['engineCalls']
        baseline_time += profile['baseline']['wallMs']
        duration = (profile['baseline']['wallMs'] +
                    profile['selective']['wallMs'])
        total_time += duration
        times.append(duration)
    return {
        'labeledGames': len(profiles), 'pairedPlies': examined,
        'flipCount': flips, 'severeFlipCount': severe,
        'flip_recall': ratio(selected_flips, flips),
        'severe_flip_recall': ratio(selected_severe, severe),
        'accepted_error_rate': ratio(accepted_errors, accepted),
        'reanalysis_rate': ratio(selected, examined),
        'extra_nodes': extra_nodes,
        'baseline_engine_calls': baseline_calls,
        'extra_engine_calls': extra_calls,
        'baseline_wall_ms': round(baseline_time, 3),
        'selective_wall_ms': round(total_time, 3),
        'p50_time_ms': percentile(times, 0.5),
        'p95_time_ms': percentile(times, 0.95),
    }


def sigmoid(value):
    value = max(-40.0, min(40.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def fit_logistic(rows, labels, regularization=0.001, epochs=1200):
    weights = [0.0] * len(rows[0])
    prevalence = min(0.99, max(0.01, sum(labels) / len(labels)))
    bias = math.log(prevalence / (1.0 - prevalence))
    for epoch in range(epochs):
        gradients = [0.0] * len(weights)
        bias_gradient = 0.0
        for row, label in zip(rows, labels):
            error = sigmoid(bias + sum(w * x for w, x in zip(weights, row))) - label
            bias_gradient += error
            for column, value in enumerate(row):
                gradients[column] += error * value
        rate = 0.12 / (1.0 + epoch / 400)
        bias -= rate * bias_gradient / len(rows)
        for column in range(len(weights)):
            weights[column] -= rate * (
                gradients[column] / len(rows) + regularization * weights[column])
    return weights, bias


def train(records_path, model_path):
    pairs = paired_records(records_path)
    games = sorted({stages['50k']['gameId'] for stages in pairs},
                   key=lambda game: hashlib.sha256(game.encode()).hexdigest())
    if len(games) < 30:
        raise ValueError(f'Need at least 30 labeled games; found {len(games)}. '
                         'No calibrated model was trained.')
    train_games = set(games[:int(len(games) * .70)])
    validation_games = set(games[int(len(games) * .70):int(len(games) * .85)])
    test_games = set(games[int(len(games) * .85):])

    def rows_for(group):
        chosen = [stages for stages in pairs
                  if stages['50k']['gameId'] in group]
        return ([features(item['50k']) for item in chosen],
                [int(item['50k']['classAtBudget'] !=
                     item['250k']['classAtBudget']) for item in chosen],
                [int(severe_flip(item['50k']['classAtBudget'],
                                 item['250k']['classAtBudget']))
                 for item in chosen])

    train_x, train_y, _ = rows_for(train_games)
    validation_x, validation_y, _ = rows_for(validation_games)
    test_x, test_y, test_severe = rows_for(test_games)
    if min(sum(train_y), sum(validation_y), sum(test_y)) < 5:
        raise ValueError('Each game split needs at least five observed flips. '
                         'No calibrated model was trained.')
    means = [statistics.mean(column) for column in zip(*train_x)]
    scales = [statistics.pstdev(column) or 1.0 for column in zip(*train_x)]

    def normalized(rows):
        return [[(value - mean) / scale for value, mean, scale in
                 zip(row, means, scales)] for row in rows]

    weights, bias = fit_logistic(normalized(train_x), train_y)
    validation_logits = [bias + sum(w * x for w, x in
                         zip(weights, row)) for row in normalized(validation_x)]
    # Platt calibration uses only validation games; test games remain untouched.
    calibration_weights, calibration_bias = fit_logistic(
        [[value] for value in validation_logits], validation_y,
        regularization=0.01)
    test_probabilities = [sigmoid(calibration_bias + calibration_weights[0] *
                          (bias + sum(w * x for w, x in zip(weights, row))))
                          for row in normalized(test_x)]
    threshold = 0.20  # Diagnostic operating point; never used by app.py.
    picked = [probability >= threshold for probability in test_probabilities]
    metrics = {
        'testGames': len(test_games), 'testPlies': len(test_y),
        'flip_recall': ratio(sum(flag and label for flag, label in zip(picked, test_y)),
                             sum(test_y)),
        'severe_flip_recall': ratio(sum(flag and label for flag, label in
                                    zip(picked, test_severe)), sum(test_severe)),
        'accepted_error_rate': ratio(sum(not flag and label for flag, label in
                                     zip(picked, test_y)), sum(not flag for flag in picked)),
        'reanalysis_rate': ratio(sum(picked), len(picked)),
        'brier': round(statistics.mean((probability - label) ** 2 for
                       probability, label in zip(test_probabilities, test_y)), 6),
    }
    model = {
        'modelType': 'logistic_plus_platt', 'trained': True,
        'featureNames': FEATURES, 'means': means, 'scales': scales,
        'weights': weights, 'bias': bias,
        'calibrationWeight': calibration_weights[0],
        'calibrationBias': calibration_bias,
        'threshold': threshold,
        'splitGames': {'train': len(train_games),
                       'validation': len(validation_games),
                       'test': len(test_games)},
        'testMetrics': metrics,
    }
    Path(model_path).write_text(json.dumps(model, indent=2), encoding='utf-8')
    return metrics


def collect(pgn_dir, engine_path, records_path, profiles_path, limit):
    paths = sorted(Path(pgn_dir).rglob('*.pgn'))
    if limit:
        paths = paths[:limit]
    if not paths:
        raise ValueError('No PGN files found')
    records_path = Path(records_path)
    profiles_path = Path(profiles_path)
    records_path.parent.mkdir(parents=True, exist_ok=True)
    profiles_path.parent.mkdir(parents=True, exist_ok=True)
    records_path.unlink(missing_ok=True)
    profiles_path.unlink(missing_ok=True)
    app.connect(engine_path)
    try:
        app.RELIABILITY_LOG_PATH = records_path
        for path in paths:
            pgn = path.read_text(encoding='utf-8')
            game_id = hashlib.sha256(pgn.encode('utf-8')).hexdigest()[:16]
            with app.CACHE_LOCK:
                app.CACHE.clear()
            baseline = app.analyse_full_game(pgn, reliability_mode='baseline')
            app.RELIABILITY_LOG_PATH = None
            selective = app.analyse_full_game(pgn, reliability_mode='selective')
            app.RELIABILITY_LOG_PATH = records_path
            # Keep the exact 50k observations used by selective, then collect
            # independent 100k and 250k labels for that same starting point.
            with app.CACHE_LOCK:
                for key in list(app.CACHE):
                    if ('|full-game|' in key and
                            f'nodes={app.FULL_GAME_ANALYSIS_NODES}|' not in key):
                        del app.CACHE[key]
            calibration = app.analyse_full_game(pgn, reliability_mode='calibration')
            profile = {'gameId': game_id,
                       'source': str(path),
                       'baseline': {
                           'wallMs': baseline['profile']['wallMs'],
                           'engineCalls': baseline['profile']['engineCalls']},
                       'calibration': {
                           'wallMs': calibration['profile']['wallMs'],
                           'engineCalls': calibration['profile']['engineCalls']},
                       'selective': {
                           'wallMs': selective['profile']['wallMs'],
                           'engineCalls': selective['profile']['engineCalls'],
                           'additionalNodes': selective['profile']['additionalNodes'],
                           'reliability': selective['profile']['reliability']},
                       'selectiveLabels': [item['label'] for item in
                                           selective['labels']]}
            with profiles_path.open('a', encoding='utf-8') as destination:
                destination.write(json.dumps(profile, ensure_ascii=False) + '\n')
            print(f'{path.name}: {len(selective["labels"])} plies')
    finally:
        for engine in [*app.ANALYSIS_ENGINES, app.LIVE_ENGINE]:
            app.quit_engine(engine)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    collector = commands.add_parser('collect')
    collector.add_argument('--pgn-dir', required=True)
    collector.add_argument('--engine', required=True)
    collector.add_argument('--records', required=True)
    collector.add_argument('--profiles', required=True)
    collector.add_argument('--limit', type=int, default=0)
    evaluator = commands.add_parser('evaluate')
    evaluator.add_argument('--records', required=True)
    evaluator.add_argument('--profiles', required=True)
    trainer = commands.add_parser('train')
    trainer.add_argument('--records', required=True)
    trainer.add_argument('--model', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'collect':
            collect(args.pgn_dir, args.engine, args.records, args.profiles,
                    args.limit)
        elif args.command == 'evaluate':
            print(json.dumps(evaluate(args.records, args.profiles), indent=2))
        else:
            print(json.dumps(train(args.records, args.model), indent=2))
    except ValueError as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()
