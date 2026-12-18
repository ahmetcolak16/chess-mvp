import json
import tempfile
import unittest
from pathlib import Path

import chess

import app
import reliability_eval


class ReliabilityEvaluationTests(unittest.TestCase):
    def test_model_free_risk_reacts_to_documented_signals(self):
        old_cache = app.CACHE
        app.CACHE = {}
        try:
            before = chess.Board()
            after = before.copy()
            after.push_uci('e2e4')
            iteration = {'scoreCp': 0, 'mate': None,
                         'pvFirstMove': 'e2e4', 'lowerbound': False,
                         'upperbound': False}
            score = {'cp': 0, 'mate': None, 'best': 'e2e4',
                     'iterations': [dict(iteration, depth=8),
                                    dict(iteration, depth=9)]}
            app._cache_store(before.fen(), score)
            app._cache_store(after.fen(), score)
            record = {'opening': None, 'before': before, 'after': after,
                      'move': {'color': 'w', 'uci': 'e2e4'}}
            label = {'forced': False, 'rawEpLoss': .13, 'beforeEp': .5,
                     'afterEp': .37, 'secondGapEp': 0,
                     'opportunityGain': None, 'signedEpLoss': .13,
                     'consistencyWarning': False}
            self.assertEqual(app._reliability_risk(record, label)['level'], 'LOW')
            self.assertEqual(app._reliability_risk(
                record, dict(label, consistencyWarning=True))['level'], 'HIGH')
            self.assertEqual(app._reliability_risk(
                record, dict(label, signedEpLoss=-.01))['level'], 'MEDIUM')
            self.assertEqual(app._reliability_risk(
                record, dict(label, forced=True))['reasons'], ['forced'])
        finally:
            app.CACHE = old_cache

    def test_records_pair_by_game_and_ply_and_refuse_training_on_one_game(self):
        with tempfile.TemporaryDirectory() as directory:
            records_path = Path(directory) / 'records.jsonl'
            profiles_path = Path(directory) / 'profiles.jsonl'
            model_path = Path(directory) / 'model.json'
            rows = [
                {'gameId': 'game-a', 'ply': ply, 'stage': stage,
                 'classAtBudget': label}
                for ply, labels in ((1, ('Best', 'Good', 'Mistake')),
                                    (2, ('Good', 'Good', 'Good')))
                for stage, label in zip(('50k', '100k', '250k'), labels)
            ]
            records_path.write_text('\n'.join(json.dumps(row) for row in rows),
                                    encoding='utf-8')
            profile = {
                'gameId': 'game-a',
                'baseline': {'wallMs': 100, 'engineCalls': 3},
                'selective': {
                    'wallMs': 25, 'engineCalls': 1, 'additionalNodes': 90000,
                    'reliability': {'selected100k': [2], 'selected250k': []},
                },
            }
            profiles_path.write_text(json.dumps(profile) + '\n', encoding='utf-8')

            self.assertEqual(len(reliability_eval.paired_records(records_path)), 2)
            metrics = reliability_eval.evaluate(records_path, profiles_path)
            self.assertEqual(metrics['flipCount'], 1)
            self.assertEqual(metrics['severeFlipCount'], 1)
            self.assertEqual(metrics['flip_recall'], 0.0)
            self.assertEqual(metrics['accepted_error_rate'], 1.0)
            self.assertEqual(metrics['selective_wall_ms'], 125)
            with self.assertRaisesRegex(ValueError, 'at least 30 labeled games'):
                reliability_eval.train(records_path, model_path)
            self.assertFalse(model_path.exists())


if __name__ == '__main__':
    unittest.main()
