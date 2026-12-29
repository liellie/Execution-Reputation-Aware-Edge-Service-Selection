import json
import unittest

from erip import Budget, Router
from simulate import CALIBRATION, plan, simulate


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.profile = [(1.0, 1.0, 0.0, 0.0)] * 5
        self.base = [6.0]
        self.router = Router(self.profile, [5.0])

    def test_execution_independent_of_round_trip(self):
        scores = []
        for delay in (15.0, 130.0):
            r = Router(self.profile, [5.0])
            j, k = r.choose(2, 0.0, self.base)
            r.feedback(2, j, k, 6.0, delay)
            scores.append(r.reputation(2, 0, 150.0))
        self.assertEqual(scores, [1.0, 1.0])

    def test_shared_work_and_class_specific_penalty(self):
        j, k = self.router.choose(3, 0.0, self.base)
        self.router.choose(2, 1.0, self.base)
        self.assertEqual(self.router.q[0], 12.0)
        self.router.feedback(3, j, k, 12.0, 20.0)
        self.assertEqual(self.router.q[0], 18.0)
        self.assertEqual(self.router.reputation(2, 0, 20.0), 1.0)
        self.assertLess(
            self.router.reputation(3, 0, 20.0), self.router.reputation(3, 0, 200.0)
        )

    def test_reply_gap_and_stale_measurement(self):
        r = self.router
        _, a = r.choose(2, 0.0, self.base)
        _, b = r.choose(2, 1.0, self.base)
        r.feedback(2, 0, b, 9.0, 22.0)
        self.assertEqual(r.done, [0.0])
        self.assertEqual(r.path, [5.0])
        score = r.reputation(2, 0, 40.0)
        r.feedback(2, 0, a, 6.0, 40.0)
        self.assertEqual(r.reputation(2, 0, 40.0), score)
        self.assertEqual(r.done, [15.0])
        self.assertFalse(r.pending)
        self.assertFalse(r.timeline[0])

    def test_admission_reopens_after_receipt(self):
        budget = Budget([5.0])
        for _ in range(12):
            budget.add(self.base, 0)
        self.assertFalse(budget.allow(2, self.base))
        budget.release(self.base, 0, 6.0)
        self.assertTrue(budget.allow(2, self.base))

    def test_first_balanced_plan(self):
        links, events = plan(73101, "even", 350)
        data = json.loads(CALIBRATION.read_text())
        counts = simulate(events, links, data, "ERIP-F")
        self.assertEqual(counts["all"], [21000, 19852, 995, 153])
        self.assertEqual(counts["interactive"], [4200, 4069, 70, 61])


if __name__ == "__main__":
    unittest.main()
