#!/usr/bin/env python3
"""
Deterministic precompiled ECO opening index builder for chess-mvp.

Reads unmodified CC0 1.0 TSV files from data/eco/*.tsv and writes
data/eco/book_index.json with embedded source SHA-256 hashes and
schema version for safe integrity verification at runtime.

Derived data license: CC0 1.0 Universal (same as lichess-org/chess-openings).
Builder script license: MIT (Copyright (c) 2026 Ahmet Çolak).
"""

import csv
import hashlib
import io
import json
import sys
import time
from pathlib import Path

import chess
import chess.pgn

REPO_ROOT = Path(__file__).resolve().parent.parent
ECO_DIR = REPO_ROOT / "data" / "eco"
INDEX_PATH = ECO_DIR / "book_index.json"
SCHEMA_VERSION = 1


def position_key(board: chess.Board):
    return (
        board.board_fen(),
        board.turn,
        board.castling_rights,
        board.ep_square if board.has_legal_en_passant() else None,
    )


def compute_tsv_hashes(eco_dir: Path = ECO_DIR) -> dict:
    hashes = {}
    for path in sorted(eco_dir.glob("*.tsv")):
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def parse_book_moves_from_tsv(eco_dir: Path = ECO_DIR) -> dict:
    book = {}
    for path in sorted(eco_dir.glob("*.tsv")):
        with path.open(encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source, delimiter="\t"):
                game = chess.pgn.read_game(io.StringIO(row["pgn"]))
                if not game:
                    continue
                board = game.board()
                for move in game.mainline_moves():
                    key, uci = position_key(board), move.uci()
                    entry = {"eco": row["eco"], "name": row["name"], "ply": board.ply() + 1}
                    choices = book.setdefault(key, {})
                    if (
                        uci not in choices
                        or entry["ply"] < choices[uci]["ply"]
                        or (entry["ply"] == choices[uci]["ply"] and len(entry["name"]) < len(choices[uci]["name"]))
                    ):
                        choices[uci] = entry
                    board.push(move)
    return book


def build_eco_index(eco_dir: Path = ECO_DIR, out_path: Path = INDEX_PATH) -> dict:
    t0 = time.perf_counter()
    source_hashes = compute_tsv_hashes(eco_dir)
    book = parse_book_moves_from_tsv(eco_dir)

    # Deduplicate (eco, name) pairs into a deterministic table to shrink file size and share strings in RAM
    pair_to_idx = {}
    labels = []
    entries = []
    sorted_items = sorted(
        book.items(),
        key=lambda kv: (kv[0][0], int(kv[0][1]), kv[0][2], -1 if kv[0][3] is None else kv[0][3]),
    )
    for (fen, turn, castling, ep), moves in sorted_items:
        m_rows = []
        for uci, entry in sorted(moves.items()):
            pair = (entry["eco"], entry["name"])
            idx = pair_to_idx.get(pair)
            if idx is None:
                idx = len(labels)
                pair_to_idx[pair] = idx
                labels.append([entry["eco"], entry["name"]])
            m_rows.append([uci, idx, entry["ply"]])
        entries.append([fen, 1 if turn else 0, castling, ep, m_rows])

    payload = {
        "schema_version": SCHEMA_VERSION,
        "license": "CC0-1.0",
        "upstream": "https://github.com/lichess-org/chess-openings",
        "upstream_commit": "4b8622759e7ae6f93f011cc6c83a3823401ab45e",
        "source_sha256": source_hashes,
        "labels": labels,
        "entries": entries,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    out_path.write_bytes(raw)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    digest = hashlib.sha256(raw).hexdigest()
    return {
        "out_path": str(out_path),
        "bytes": len(raw),
        "positions": len(entries),
        "unique_labels": len(labels),
        "build_ms": round(elapsed_ms, 2),
        "sha256": digest,
    }


if __name__ == "__main__":
    info = build_eco_index()
    print(
        f"Built {info['out_path']} ({info['bytes']} bytes, {info['positions']} positions, "
        f"{info['unique_labels']} unique labels) in {info['build_ms']} ms | SHA-256={info['sha256']}"
    )
