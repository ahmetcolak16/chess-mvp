import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import chess

import app

SCRIPTS_DIR = app.ROOT / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import build_eco_index


class EcoIndexTests(unittest.TestCase):
    def test_precompiled_index_matches_tsv_exactly(self):
        from_index = app.load_book_moves_from_index()
        from_tsv = app.load_book_moves_from_tsv()
        self.assertIsNotNone(from_index)
        self.assertEqual(len(from_index), len(from_tsv))
        self.assertEqual(from_index, from_tsv)

    def test_transpositions_and_multiple_openings_match_exactly(self):
        from_index = app.load_book_moves_from_index()
        from_tsv = app.load_book_moves_from_tsv()
        self.assertIsNotNone(from_index)

        # Two move orders reaching the exact same transposition position
        b1 = chess.Board()
        for uci in ('d2d4', 'g8f6', 'c2c4', 'e7e6'):
            b1.push_uci(uci)
        b2 = chess.Board()
        for uci in ('c2c4', 'e7e6', 'd2d4', 'g8f6'):
            b2.push_uci(uci)
        self.assertEqual(app.position_key(b1), app.position_key(b2))
        self.assertEqual(from_index[app.position_key(b1)], from_tsv[app.position_key(b2)])

        # Starting position has multiple opening replies (e4, d4, c4, Nf3, ...)
        start_key = app.position_key(chess.Board())
        self.assertGreater(len(from_index[start_key]), 10)
        self.assertEqual(from_index[start_key], from_tsv[start_key])

    def test_missing_index_falls_back_to_tsv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            sample_tsv = tmp_dir / 'sample.tsv'
            sample_tsv.write_text('eco\tname\tpgn\nC20\tKing\'s Pawn Game\t1. e4 e5\n', encoding='utf-8')
            self.assertIsNone(app.load_book_moves_from_index(eco_dir=tmp_dir))
            book = app.load_book_moves(eco_dir=tmp_dir)
            start_key = app.position_key(chess.Board())
            self.assertEqual(book[start_key]['e2e4']['eco'], 'C20')

    def test_corrupted_index_falls_back_to_tsv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / 'sample.tsv').write_text('eco\tname\tpgn\nB00\tUncommon King\'s Pawn\t1. e4 b6\n', encoding='utf-8')
            (tmp_dir / 'book_index.json').write_text('{corrupted json!!!', encoding='utf-8')
            self.assertIsNone(app.load_book_moves_from_index(eco_dir=tmp_dir))
            book = app.load_book_moves(eco_dir=tmp_dir)
            start_key = app.position_key(chess.Board())
            self.assertEqual(book[start_key]['e2e4']['eco'], 'B00')

    def test_outdated_schema_version_falls_back_to_tsv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / 'sample.tsv').write_text('eco\tname\tpgn\nD00\tQueen\'s Pawn Game\t1. d4 d5\n', encoding='utf-8')
            idx_path = tmp_dir / 'book_index.json'
            build_eco_index.build_eco_index(eco_dir=tmp_dir, out_path=idx_path)
            payload = json.loads(idx_path.read_text(encoding='utf-8'))
            payload['schema_version'] = 999
            idx_path.write_text(json.dumps(payload), encoding='utf-8')
            self.assertIsNone(app.load_book_moves_from_index(eco_dir=tmp_dir, index_path=idx_path))
            book = app.load_book_moves(eco_dir=tmp_dir, index_path=idx_path)
            start_key = app.position_key(chess.Board())
            self.assertEqual(book[start_key]['d2d4']['eco'], 'D00')

    def test_modified_source_tsv_invalidates_index_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tsv = tmp_dir / 'sample.tsv'
            tsv.write_text('eco\tname\tpgn\nA00\tOriginal Line\t1. g4\n', encoding='utf-8')
            idx_path = tmp_dir / 'book_index.json'
            build_eco_index.build_eco_index(eco_dir=tmp_dir, out_path=idx_path)
            self.assertIsNotNone(app.load_book_moves_from_index(eco_dir=tmp_dir, index_path=idx_path))
            # Modify TSV without rebuilding index -> SHA-256 mismatch must invalidate index
            tsv.write_text('eco\tname\tpgn\nA00\tUpdated Line\t1. g4\n', encoding='utf-8')
            self.assertIsNone(app.load_book_moves_from_index(eco_dir=tmp_dir, index_path=idx_path))
            book = app.load_book_moves(eco_dir=tmp_dir, index_path=idx_path)
            start_key = app.position_key(chess.Board())
            self.assertEqual(book[start_key]['g2g4']['name'], 'Updated Line')

    def test_builder_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / 'sample.tsv').write_text('eco\tname\tpgn\nC50\tItalian Game\t1. e4 e5 2. Nf3 Nc6 3. Bc4\n', encoding='utf-8')
            r1 = build_eco_index.build_eco_index(eco_dir=tmp_dir, out_path=tmp_dir / 'idx1.json')
            r2 = build_eco_index.build_eco_index(eco_dir=tmp_dir, out_path=tmp_dir / 'idx2.json')
            self.assertEqual(r1['sha256'], r2['sha256'])


if __name__ == '__main__':
    unittest.main()
