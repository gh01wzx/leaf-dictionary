"""Measure local review latency on disposable 1k/30k and 5k/150k fixtures."""
import json
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter

from test_data_recovery import populate_history
import app


def measure(action, rounds=30):
    action()
    times = []
    for _ in range(rounds):
        start = perf_counter()
        action()
        times.append((perf_counter()-start)*1000)
    return {'median_ms':round(median(times),1),'p95_ms':round(quantiles(times,n=100)[94],1)}


def main():
    original = app.DATA_DIR
    report = {}
    try:
        for size in (1000,5000):
            with TemporaryDirectory(prefix='leaf-bench-') as folder:
                app.DATA_DIR = Path(folder)
                app.initialize()
                with app.connect() as db:
                    populate_history(db,size,30)
                app.study_service.plan({})
                report[str(size)] = {
                    'legacy_stats':measure(app.stats),
                    'review_next':measure(app.study_service.next),
                    'statistics':measure(app.study_service.statistics),
                    'library_page':measure(app.library_page),
                }
    finally:
        app.DATA_DIR = original
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
