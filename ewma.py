"""Log-ratio execution penalty with a 0.70 update gain and a 48 ms weight."""

import math
from collections import deque


class EWMA:
    def __init__(self, profile, prior):
        self.path = list(prior)
        self.mu = next(zip(*profile))
        self.low = [float("inf") for _ in prior]
        self.obs = [deque(maxlen=8) for _ in prior]
        self.res = [[0.0 for _ in prior] for h in range(5)]
        self.mass = [0.0] * 5
        self.bias = [0.0] * 5
        self.timeline = [deque() for _ in prior]
        self.pending = {}
        self.q = [0.0 for _ in prior]
        self.settled = self.q.copy()
        self.clock = [0] * 5

    def choose(self, h, t, base, eligible=None):
        self.clock[h] += 1
        k = self.clock[h]
        wait = [max(0.0, z - t) for z in self.q]
        rate = max(0.75, self.mu[h] + self.bias[h] / (8 + self.mass[h]))
        cost = [v * rate for v in base]
        scores = [
            v + wait[j] + self.path[j] + 48 * min(0.6, max(0.0, self.res[h][j]))
            for j, v in enumerate(cost)
        ]
        j = min(
            range(len(base)) if eligible is None else eligible, key=scores.__getitem__
        )
        rec = [t, base[j], cost[j], False, wait[j] < 0.01]
        self.pending[h, k] = rec
        self.timeline[j].append(rec)
        self.q[j] = t + wait[j] + cost[j]
        return j, k

    def feedback(self, h, j, k, service, rtt):
        rec = self.pending.pop((h, k))
        ratio = service / rec[1]
        self.res[h][j] = 0.3 * self.res[h][j] + 0.7 * min(
            0.85, max(-0.65, math.log(max(1e-6, ratio)))
        )
        self.bias[h] = 0.92 * self.bias[h] + min(4.0, ratio) - self.mu[h]
        self.mass[h] = 0.92 * self.mass[h] + 1.0
        rec[2] = rec[1] * ratio
        rec[3] = True
        delay = max(0.0, rtt - rec[2])
        self.low[j] = min(self.low[j], delay)
        if rec[4]:
            self.obs[j].append(delay)
        self.path[j] = min(self.obs[j]) if self.obs[j] else self.low[j]
        q = self.timeline[j]
        while q and q[0][3]:
            a = q.popleft()
            self.settled[j] = max(self.settled[j], a[0]) + a[2]
        finish = self.settled[j]
        for a in q:
            finish = max(finish, a[0]) + a[2]
        self.q[j] = finish


class ContinuousEWMA(EWMA):
    """EWMA-CC48 applies ordered residual correction to the EWMA48 score."""

    def __init__(self, profile, prior):
        super().__init__(profile, prior)
        self.cursor = [0.0] * len(prior)
        self.track = [deque() for j in prior]
        self.keys = {}

    def choose(self, h, t, base, eligible=None):
        j, k = super().choose(h, t, base, eligible)
        v = [t, None, None]
        self.track[j].append(v)
        self.keys[h, k] = v
        return j, k

    def feedback(self, h, j, k, service, rtt):
        v = self.keys.pop((h, k))
        v[1:] = [service, rtt]
        path = self.path[j]
        super().feedback(h, j, k, service, rtt)
        q = self.track[j]
        while q and q[0][1] is not None:
            start, s, r = q.popleft()
            self.cursor[j] = max(self.cursor[j], start) + s
            diff = max(0.0, start + r - self.cursor[j]) - path
            path += (0.75 if abs(diff) > 6 else 0.25) * diff
        self.path[j] = path
