"""Fit and compare FSRS-6 candidates on a local snapshot, without writing it."""
import argparse
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
import json
from math import log
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from fsrs.scheduler import DEFAULT_PARAMETERS, LOWER_BOUNDS_PARAMETERS, UPPER_BOUNDS_PARAMETERS

FIT_INDICES = (8, 9, 10, 11, 12, 13, 15, 16)
MIN_EVENTS = 1000
MIN_VALIDATION = 200


def histories(db):
    """Only complete, local recall histories that began after the protocol switch."""
    groups = defaultdict(list)
    rows = db.execute("""SELECT card_id,day,rating,json_extract(receipt,'$.new')
        FROM study_events WHERE scheduled=1 AND archived=0 AND reverted_at IS NULL
        AND created<=? ORDER BY day,id""",(app.now().isoformat(),))
    for ident, day, rating, new in rows:
        groups[ident].append((date.fromisoformat(day),rating,bool(new)))
    return {ident:events for ident,events in groups.items() if events[0][2]}


def predictions(groups, parameters, stop, start=None):
    model = app.Scheduler(parameters=parameters, learning_steps=(), relearning_steps=(), enable_fuzzing=False)
    for ident, events in groups.items():
        card = app.Card(card_id=ident)
        for day,rating,_ in events:
            if day>=stop:
                break
            moment = app.day_start(day)+timedelta(hours=6)
            if card.last_review and (start is None or day>=start):
                p = app.recall_chance(card,moment,0.9,model=model)
                yield ident,p,int(rating>=2)
            card,_ = app.graded_review(card,app.Rating(rating),moment,0.9,model=model)


def metrics(samples):
    samples = list(samples)
    if not samples:
        return {'events':0}
    n = len(samples)
    bins = defaultdict(list)
    for ident,p,answer in samples:
        bins[min(9,int(p*10))].append((p,answer))
    clipped = [(min(1-1e-8,max(1e-8,p)),answer) for _,p,answer in samples]
    return {'events':n,'words':len({ident for ident,_,_ in samples}),
        'successes':sum(answer for _,_,answer in samples),
        'log_loss':-sum(answer*log(p)+(1-answer)*log(1-p) for p,answer in clipped)/n,
        'brier':sum((p-answer)**2 for _,p,answer in samples)/n,
        'calibration':[{'bin':index,'events':len(values),
                        'predicted':sum(p for p,_ in values)/len(values),
                        'observed':sum(answer for _,answer in values)/len(values)}
                       for index,values in sorted(bins.items())]}


def fit(groups, cutoff):
    values = list(DEFAULT_PARAMETERS)
    best = metrics(predictions(groups,values,cutoff)).get('log_loss',float('inf'))
    for step in (0.2,0.08):
        for index in FIT_INDICES:
            original = values[index]
            for direction in (-1,1):
                candidate = values.copy()
                candidate[index] = max(LOWER_BOUNDS_PARAMETERS[index],
                    min(UPPER_BOUNDS_PARAMETERS[index],original*(1+direction*step)))
                loss = metrics(predictions(groups,candidate,cutoff)).get('log_loss',float('inf'))
                if loss<best:
                    best,values = loss,candidate
    return values


def evaluate(groups):
    days = sorted({day for events in groups.values() for day,_,_ in events})
    total = sum(len(events) for events in groups.values())
    if total<MIN_EVENTS or len(days)<5:
        return {'status':'insufficient_data','events':total,'words':len(groups)}
    bounds = (days[len(days)*3//5],days[len(days)*4//5],days[-1]+timedelta(days=1))
    folds = []
    for start,stop in zip(bounds,bounds[1:]):
        reference = metrics(predictions(groups,DEFAULT_PARAMETERS,stop,start))
        if (reference['events']<MIN_VALIDATION or not reference.get('successes') or
                reference['successes']==reference['events']):
            return {'status':'insufficient_validation','events':total,'words':len(groups)}
        candidate = fit(groups,start)
        result = metrics(predictions(groups,candidate,stop,start))
        folds.append({'from':start.isoformat(),'until':stop.isoformat(),
                      'default':reference,'candidate':result})
    improved = all(f['candidate']['log_loss']<f['default']['log_loss'] and
                   f['candidate']['brier']<=f['default']['brier']+0.001 for f in folds)
    report = {'status':'candidate' if improved else 'keep_default','protocol':'separated-v2',
              'model':'FSRS-6 / py-fsrs 6.3.1','events':total,'words':len(groups),'folds':folds}
    if improved:
        parameters = fit(groups,bounds[-1])
        report.update(parameters=parameters,training_through=days[-1].isoformat(),
                      parameter_sha256=sha256(json.dumps(parameters,separators=(',',':')).encode()).hexdigest())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot',type=Path)
    args = parser.parse_args()
    path = args.snapshot.resolve(strict=True)
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,factory=app.ClosingConnection) as db:
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='study_events'").fetchone():
            report = {'status':'insufficient_data','events':0}
        else:
            report = evaluate(histories(db))
    print(json.dumps(report,ensure_ascii=True,indent=2))


if __name__=='__main__':
    main()
