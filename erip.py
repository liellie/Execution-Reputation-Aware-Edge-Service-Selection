"""ERIP dispatch and receipt processing for five classes at J serial sites.

All times in ms. Service order: desktop, video, interactive, inference, batch.
Call Budget.allow before choose, Budget.add on dispatch, Budget.release and
Router.feedback once upon receipt, including late receipts. Keep one instance
per routing domain, and call its methods serially. The code never reads actual
queues, site fault flags, trace names, future arrivals or outcomes.
"""

from collections import deque
from math import erfc, exp, sqrt

DEADLINES = (100.0, 120.0, 90.0, 105.0, 160.0)
SHORT = DEADLINES.index(min(DEADLINES))


class Budget:
    """The shared admission rule of the evaluation. Accumulate nominal work."""

    def __init__(self, prior):
        self.prior = list(prior)
        self.pending = [0.0] * len(prior)
        self.rate = [1.0] * len(prior)

    def allow(self, h, b):
        estimate = min(
            max(0.0, self.pending[j] * self.rate[j] - p) + b[j] * self.rate[j] + p
            for j, p in enumerate(self.prior)
        )
        return estimate <= min(0.90 * DEADLINES[h], 76.0)

    def add(self, b, j):
        self.pending[j] += b[j]

    def release(self, b, j, s):
        self.pending[j] = max(0.0, self.pending[j] - b[j])
        self.rate[j] = 0.94 * self.rate[j] + 0.06 * min(3.0, max(0.65, s / b[j]))


class Router:
    """profile[h] = (mean ratio, p90 ratio, ratio sd, unused), prior in ms."""

    def __init__(self, profile, prior, adaptive=False):
        self.mu, _, self.sd, _ = map(list, zip(*profile))
        self.path = list(prior)
        if not self.path or len(self.mu) != 5:
            raise ValueError("Expected a nonempty path list and five service profiles")
        self.adaptive = adaptive
        self.reserve = self.urgency = True
        self.last = None
        self.duration = self.work = 0.0
        self.short = 6.0
        self.prev = [None] * 5
        self.gap = [16.0] * 5
        self.err = [0.0] * 5
        self.e = [[0.0] * len(prior) for _ in DEADLINES]
        self.at = [[-1e9] * len(prior) for _ in DEADLINES]
        self.q = [0.0] * len(prior)
        self.var = [0.0] * len(prior)
        self.done = [0.0] * len(prior)
        self.timeline = [deque() for _ in self.path]
        self.pending = {}
        self.clock = [0] * 5

    def reputation(self, h, j, t):
        """Return normalized execution reputation at time t without updating state."""
        tau = min(1250.0, max(120.0, self.gap[h] * 30))
        age = max(0.0, t - self.at[h][j])
        return 1.0 - self.e[h][j] * exp(-age / tau) / 12.0

    def choose(self, h, t, b, eligible=None):
        """On admission, give service index, dispatch time, J base times.
        Returns (site, service-specific receipt key)."""
        self.clock[h] += 1
        k = self.clock[h]
        old = self.prev[h]
        self.prev[h] = t
        if old is not None:
            self.gap[h] = 0.93 * self.gap[h] + 0.07 * min(250.0, max(0.0, t - old))
        tau = min(1250.0, max(120.0, self.gap[h] * 30))
        rep = [x * exp(-max(0.0, t - u) / tau) for x, u in zip(self.e[h], self.at[h])]
        waits = [max(0.0, u - t) for u in self.q]
        base = [v * self.mu[h] for v in b]
        unit = sum(base) / len(base)
        if h == SHORT:
            self.short = unit
        dt = max(0.0, t - (t if self.last is None else self.last))
        r = exp(-dt / 100.0)
        self.work *= r
        self.last = t
        busy = max(
            self.work / (100.0 * len(base)), sum(waits) / (len(base) * max(1.0, unit))
        )
        self.work += unit
        beta = 1 / (1 + (busy / 0.55) ** 4)
        floor = min(waits)
        self.duration = r * self.duration + (1 - r) * float(floor > 30.0)
        boost = 6.0 + (10.0 + 14.0 * self.duration) * min(1.0, floor / 30.0)
        gain = 6.0 + 10.0 * min(1.0, floor / 30.0)
        # The adaptive extension uses the same inputs and preserves the shortest
        # deadline weight even if RTT nearly consumes its time budget.
        alpha = 1.0
        if self.adaptive:
            room = DEADLINES[SHORT] - max(self.path) - self.short
            alpha = max(0.0, min(1.0, room / 50.0))
        L = 25.0 * alpha
        weight = 3.0 if h == SHORT else 1.5 * alpha
        near, slow, best = min(self.path), max(base), min(rep)
        scores = []
        for j, w in enumerate(waits):
            pred = base[j] + rep[j]
            u = sqrt((self.var[j] if w > 0 else 0.0) + (self.sd[h] * b[j]) ** 2)
            margin = DEADLINES[h] - w - pred - self.path[j]
            risk = 8 * erfc(margin / (sqrt(2) * max(1.0, u)))
            path = beta * min(0.65 * unit, self.path[j] - near)
            speed = 0.7 * gain * (1 - beta) * (base[j] - slow)
            trust = (0.36 * boost + 2.5) * (rep[j] - best)
            own = weight * max(0.0, L + self.err[h] - margin)
            cut = DEADLINES[SHORT] - self.short - self.path[j] - self.err[SHORT] - L
            overlap = min(pred, max(0.0, w + pred - cut))
            price = 2.0 * alpha * overlap if h != SHORT else 0.0
            plain = (
                w + pred + trust + risk + path + speed + (own if self.urgency else 0.0)
            )
            scores.append(plain + (price if self.reserve else 0.0))
        j = min(range(len(b)) if eligible is None else eligible, key=scores.__getitem__)
        pred = base[j] + rep[j]
        var = (self.sd[h] * b[j]) ** 2
        self.q[j] = t + waits[j] + pred
        self.var[j] = (self.var[j] if waits[j] > 0 else 0.0) + var
        observed = max(0.0, self.q[j] - t) + self.path[j]
        row = [t, pred, var, None]
        self.timeline[j].append(row)
        self.pending[h, k] = (j, b[j], row, observed)
        return j, k

    def feedback(self, h, j, k, service, rtt):
        """Supply measured service time and round trip in ms, never a ratio."""
        site, b, row, predicted = self.pending[h, k]
        if site != j:
            raise ValueError("Receipt site does not match the dispatch")
        del self.pending[h, k]
        ratio = service / b
        t = row[0]
        row[1:] = [ratio * b, 0.0, rtt]
        residual = min(100.0, max(0.0, rtt - predicted))
        self.err[h] += (0.25 if residual > self.err[h] else 0.05) * (
            residual - self.err[h]
        )
        if t >= self.at[h][j]:
            z = min(12.0, max(0.0, b * (ratio - self.mu[h]) - max(0.2, b * self.sd[h])))
            old = self.e[h][j]
            self.e[h][j] = old + (0.78 if z > old else 0.38) * (z - old)
            self.at[h][j] = t
        # Settle only consecutive receipts. Out-of-order replies wait for gaps.
        queue = self.timeline[j]
        while queue and queue[0][3] is not None:
            dispatch, s, _, rt = queue.popleft()
            self.done[j] = max(self.done[j], dispatch) + s
            diff = max(0.0, dispatch + rt - self.done[j]) - self.path[j]
            self.path[j] += (0.75 if abs(diff) > 6 else 0.25) * diff
        finish, var = self.done[j], 0.0
        for dispatch, s, variance, _ in queue:
            if finish < dispatch:
                var = 0.0
            finish = max(finish, dispatch) + s
            var += variance
        self.q[j], self.var[j] = finish, var
