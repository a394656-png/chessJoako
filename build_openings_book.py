"""
build_openings_book.py - Genera openings_data.json (ya viene incluido;
solo corre esto si quieres actualizarlo).

Descarga el catalogo publico de aperturas de lichess (dominio publico,
CC0: github.com/lichess-org/chess-openings) y lo guarda indexado por
POSICION (hash Zobrist) -> [ECO, nombre]. Por eso la app reconoce la
apertura aunque llegues por otro orden de jugadas.

    uv run build_openings_book.py
"""

import io
import os
import sys
import json
import urllib.request

import chess
import chess.pgn
import chess.polyglot

BASE_URL = "https://raw.githubusercontent.com/lichess-org/chess-openings/master/{}.tsv"
OUTPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openings_data.json")


def read_tsv(letter, local_dir=None):
    if local_dir:
        with open(os.path.join(local_dir, f"{letter}.tsv"), "r", encoding="utf-8") as f:
            return f.read()
    with urllib.request.urlopen(BASE_URL.format(letter), timeout=30) as resp:
        return resp.read().decode("utf-8")


def main():
    local_dir = sys.argv[1] if len(sys.argv) > 1 else None
    book = {}
    for letter in "abcde":
        for line in read_tsv(letter, local_dir).splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            eco, name, pgn = parts[0], parts[1], parts[2]
            game = chess.pgn.read_game(io.StringIO(pgn))
            if game is None:
                continue
            board = game.board()
            for move in game.mainline_moves():
                board.push(move)
            book[str(chess.polyglot.zobrist_hash(board))] = [eco, name]
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(book, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(book)} posiciones guardadas en {OUTPUT}")


if __name__ == "__main__":
    main()
