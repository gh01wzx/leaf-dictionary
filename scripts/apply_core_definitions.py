"""Apply a reviewed set of core definitions to the collection as personal definitions.

Usage: python scripts/apply_core_definitions.py reviews/core-definitions-2026-11-23/definitions.json

Each definition puts one sense per line ("名词：…", "动词：…"). The learning
database is backed up first; schedules and review history are not touched.
Words not in the collection are skipped and reported.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app  # noqa: E402


def main(source):
    definitions = json.loads(Path(source).read_text(encoding='utf-8'))
    app.initialize()
    app.backup_learning_database('before-core-definitions')
    stamp = datetime.now(timezone.utc).isoformat()
    with app.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        words = {row[0] for row in db.execute('SELECT word FROM cards')}
        applied = [(word, text, stamp) for word, text in definitions.items() if word in words]
        db.executemany('INSERT INTO definition_overrides(word,meaning,updated) VALUES(?,?,?) '
            'ON CONFLICT(word) DO UPDATE SET meaning=excluded.meaning,updated=excluded.updated', applied)
    skipped = sorted(set(definitions) - words)
    untouched = sorted(words - set(definitions))
    print(f'applied {len(applied)}; not in collection {skipped}; collection words without a new definition {untouched}')


if __name__ == '__main__':
    main(sys.argv[1])
