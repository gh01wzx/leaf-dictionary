"""Personal FSRS-6 parameters: fitted to the learner's own answers, used only when they predict better.

Pure Python, so it runs inside the packaged program. A history is a word's formal answers, oldest first,
as [(study day number, days since the word was last seen, rating), ...]. `replay` is the same arithmetic
as vendor/fsrs (tests compare the two), kept free of objects because a fit runs it a few hundred times.
"""
from math import exp, isfinite, log
from random import Random

from fsrs.scheduler import DEFAULT_PARAMETERS, LOWER_BOUNDS_PARAMETERS, UPPER_BOUNDS_PARAMETERS

MIN_EVENTS = 400            # delayed answers needed before a fit is tried
MAX_EVENTS = 8000           # a longer history is sampled by word, so the monthly fit stays short
FOLDS = 5
MIN_GAIN = 0.01             # held-out log loss has to drop by at least this share
AHEAD = (0.45, 0.6, 0.75, 0.9)   # where the past is cut off to predict what came next
# Easy is not offered and a word gets one formal answer a day, so nothing here can teach
# these parameters: initial Easy, the Easy bonus, and the three same-day ones.
FIXED = (3, 16, 17, 18, 19)
FREE = tuple(i for i in range(21) if i not in FIXED)
# How far each parameter usually varies between learners (FSRS-6 optimizer). Little evidence keeps
# a parameter near its default; a lot of evidence moves it.
SPREAD = (6.43, 9.66, 17.58, 27.85, 0.57, 0.28, 0.6, 0.12, 0.39, 0.18, 0.33, 0.3, 0.09, 0.16, 0.57, 0.25, 1.03,
          0.31, 0.32, 0.14, 0.27)
EDGE = 1e-6


def valid(parameters):
    return (isinstance(parameters, (list, tuple)) and len(parameters) == len(DEFAULT_PARAMETERS) and
            all(type(value) in (int, float) and isfinite(value) and low <= value <= high for value, low, high in
                zip(parameters, LOWER_BOUNDS_PARAMETERS, UPPER_BOUNDS_PARAMETERS)))


def replay(w, history):
    """The predicted recall at every delayed answer, and the strength and difficulty afterwards."""
    decay = -w[20]
    factor = 0.9 ** (1 / decay) - 1
    growth, short = exp(w[8]), exp(w[17] * w[18])
    easy = w[4] - exp(w[5] * 3) + 1
    chances, strength, difficulty = [], None, None
    for _, elapsed, rating in history:
        if strength is None:
            strength = max(0.001, w[rating - 1])
            difficulty = min(10, max(1, w[4] - exp(w[5] * (rating - 1)) + 1))
            continue
        chance = (1 + factor * elapsed / strength) ** decay
        chances.append(chance)
        if elapsed < 1:
            change = exp(w[17] * (rating - 3 + w[18])) * strength ** -w[19]
            strength *= max(1, change) if rating >= 3 else change
        elif rating == 1:
            strength = min(w[11] * difficulty ** -w[12] * ((strength + 1) ** w[13] - 1) * exp(w[14] * (1 - chance)),
                           strength / short)
        else:
            strength *= 1 + (growth * (11 - difficulty) * strength ** -w[9] * (exp(w[10] * (1 - chance)) - 1) *
                             (w[15] if rating == 2 else w[16] if rating == 4 else 1))
        strength = max(0.001, strength)
        moved = difficulty - w[6] * (rating - 3) * (10 - difficulty) / 9
        difficulty = min(10, max(1, w[7] * easy + (1 - w[7]) * moved))
    return chances, strength, difficulty


def interval(w, strength, retention):
    """Days until the predicted recall falls to the target."""
    decay = -w[20]
    return max(1, round(strength / (0.9 ** (1 / decay) - 1) * (retention ** (1 / decay) - 1)))


def predictions(w, histories):
    return [min(1 - EDGE, max(EDGE, chance)) for history in histories for chance in replay(w, history)[0]]


def outcomes(histories):
    return [rating > 1 for history in histories for _, _, rating in history[1:]]


def loss(chances, recalled):
    """Mean log loss: how surprised the prediction is by what happened. Lower is better."""
    return -sum(log(chance if hit else 1 - chance) for chance, hit in zip(chances, recalled)) / len(chances)


def solve(matrix, vector):
    """Gaussian elimination with pivoting, for the 16 fitted parameters."""
    size = len(vector)
    rows = [[*row, value] for row, value in zip(matrix, vector)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda i: abs(rows[i][column]))
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for i in range(column + 1, size):
            ratio = rows[i][column] / rows[column][column]
            if ratio:
                rows[i] = [a - ratio * b for a, b in zip(rows[i], rows[column])]
    result = [0.0] * size
    for i in reversed(range(size)):
        result[i] = (rows[i][size] - sum(rows[i][j] * result[j] for j in range(i + 1, size))) / rows[i][i]
    return result


def fit(histories, rounds=30):
    """The parameters that best explain these answers, held near the defaults where they say little.

    Fisher scoring: each round follows the slope of every prediction, and a step is taken only as far
    as it really lowers the total."""
    recalled = outcomes(histories)

    def cost(w):
        w[1], w[3] = min(w[1], w[2]), max(w[3], w[2])   # a harder first answer never starts stronger
        chances = predictions(w, histories)
        return loss(chances, recalled) * len(chances) + sum(
            ((w[i] - DEFAULT_PARAMETERS[i]) / SPREAD[i]) ** 2 for i in FREE), chances

    w = list(DEFAULT_PARAMETERS)
    total, chances = cost(w)
    for _ in range(rounds):
        slopes = []
        for i in FREE:
            nudged, step = w[:], 1e-4 * max(0.1, abs(w[i]))
            if w[i] + step > UPPER_BOUNDS_PARAMETERS[i]:
                step = -step
            nudged[i] += step
            slopes.append([(a - b) / step * SPREAD[i] for a, b in zip(predictions(nudged, histories), chances)])
        pull = [(1 / p if hit else -1 / (1 - p)) for p, hit in zip(chances, recalled)]
        weight = [1 / (p * (1 - p)) for p in chances]
        gradient = [sum(a * b for a, b in zip(slope, pull)) - 2 * (w[i] - DEFAULT_PARAMETERS[i]) / SPREAD[i]
                    for i, slope in zip(FREE, slopes)]
        weighted = [[a * b for a, b in zip(slope, weight)] for slope in slopes]
        matrix = [[sum(a * b for a, b in zip(left, right)) + (2 if row == column else 0)
                   for column, right in enumerate(slopes)] for row, left in enumerate(weighted)]
        # A parameter at its limit that wants to go further stays out of this round.
        for k, i in enumerate(FREE):
            if (w[i] <= LOWER_BOUNDS_PARAMETERS[i] and gradient[k] < 0) or (w[i] >= UPPER_BOUNDS_PARAMETERS[i] and gradient[k] > 0):
                matrix[k] = [0.0] * len(FREE)
                for row in matrix:
                    row[k] = 0.0
                matrix[k][k], gradient[k] = 1.0, 0.0
        move = solve(matrix, gradient)
        scale = 1.0
        while scale > 1e-3:
            trial = w[:]
            for i, change in zip(FREE, move):
                trial[i] = min(UPPER_BOUNDS_PARAMETERS[i], max(LOWER_BOUNDS_PARAMETERS[i], w[i] + scale * change * SPREAD[i]))
            trial_total, trial_chances = cost(trial)
            if trial_total < total:
                break
            scale /= 2
        else:
            break
        gain, w, total, chances = total - trial_total, trial, trial_total, trial_chances
        if gain < 1e-3:
            break
    return w


def events(histories):
    return sum(len(history) - 1 for history in histories)


def by_word(histories):
    """Fit on four fifths of the words and predict the rest, for every fifth."""
    for fold in range(FOLDS):
        yield fit([history for i, history in enumerate(histories) if i % FOLDS != fold]), histories[fold::FOLDS], 0


def by_time(histories):
    """Fit on everything before a day and predict what came next, a stretch at a time."""
    days = sorted(day for history in histories for day, _, _ in history[1:])
    cuts = [days[int(len(days) * share)] for share in AHEAD] + [days[-1] + 1]
    for start, stop in zip(cuts, cuts[1:]):
        past = [part for part in ([event for event in history if event[0] < start] for history in histories) if len(part) > 1]
        known = [part for part in ([event for event in history if event[0] < stop] for history in histories)
                 if len(part) > 1 and part[-1][0] >= start]
        if past and known:
            yield fit(past), known, start


def compare(splits):
    """(default loss, fitted loss, splits won) over answers the fit has not seen."""
    before = after = count = wins = 0
    for trained, held, start in splits:
        unseen = [event[0] >= start for history in held for event in history[1:]]
        recalled = [hit for hit, use in zip(outcomes(held), unseen) if use]
        default, personal = (loss([p for p, use in zip(predictions(w, held), unseen) if use], recalled)
                             for w in (DEFAULT_PARAMETERS, trained))
        wins += personal < default
        before, after, count = before + default * len(recalled), after + personal * len(recalled), count + len(recalled)
    return before / count, after / count, wins


def evaluate(histories):
    """Compare fitted and default parameters on answers the fit has not seen; keep the fitted ones only if they win.

    They must do better on words left out of the fit, and no worse at predicting later days from earlier ones.
    Returns the report that is stored; `parameters` is present only when the fitted ones are to be used."""
    histories = [history for history in histories if len(history) > 1]
    total = events(histories)
    if total < MIN_EVENTS:
        return {'status':'waiting', 'events':total}
    Random(7).shuffle(histories)
    while events(histories) > MAX_EVENTS:
        histories.pop()
    ahead = list(by_time(histories))
    if not ahead:   # answers from too few days to tell the past from what came next
        return {'status':'waiting', 'events':total}
    default, personal, wins = compare(by_word(histories))
    earlier, later, _ = compare(ahead)
    report = {'status':'default', 'events':total, 'loss':[round(default, 4), round(personal, 4)],
              'ahead':[round(earlier, 4), round(later, 4)], 'wins':wins}
    if wins >= FOLDS - 1 and personal < default * (1 - MIN_GAIN) and later <= earlier:
        parameters = [round(value, 4) for value in fit(histories)]
        if valid(parameters):
            report.update(status='personal', parameters=parameters)
    return report
