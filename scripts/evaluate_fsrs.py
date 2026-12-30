"""Check a local snapshot the way Leaf does every month: do the learner's own FSRS-6 parameters
predict better than the defaults? Prints the report; the snapshot is not written."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app
import learning
import memory_model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot',type=Path)
    path = parser.parse_args().snapshot.resolve(strict=True)
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,factory=app.ClosingConnection) as snapshot, \
            sqlite3.connect(':memory:',factory=app.ClosingConnection) as db:
        snapshot.backup(db)
        db.row_factory = sqlite3.Row
        learning.initialize(db)   # tables a snapshot from an older version does not have
        report = memory_model.evaluate(app.study_service.histories(db).values())
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
