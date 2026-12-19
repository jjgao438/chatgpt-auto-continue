import tempfile
import unittest
from pathlib import Path
from schedule import IntervalSchedule

class TestSchedule(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'state.json'
        self.now = 100000
        self.schedule = IntervalSchedule(self.path, clock=lambda: self.now)

    def test_first_run(self):
        self.assertTrue(self.schedule.due(18000))

    def test_first_start_waits_full_interval(self):
        self.schedule.ensure_started()
        self.assertIsNone(self.schedule.last_attempt())
        self.assertFalse(self.schedule.due(18000))
        self.now += 17999
        other = IntervalSchedule(self.path, clock=lambda: self.now)
        other.ensure_started()
        self.assertFalse(other.due(18000))
        self.now += 1
        self.assertTrue(other.due(18000))

    def test_restart(self):
        self.schedule.reserve()
        self.now += 17999
        other = IntervalSchedule(self.path, clock=lambda: self.now)
        self.assertFalse(other.due(18000))
        self.now += 1
        self.assertTrue(other.due(18000))

    def test_missed_intervals_coalesce(self):
        self.schedule.reserve()
        self.now += 3 * 18000 + 100
        self.assertTrue(self.schedule.due(18000))
        self.schedule.reserve()
        self.assertFalse(self.schedule.due(18000))

    def test_corrupt_state_fails_closed(self):
        self.path.write_text('bad')
        with self.assertRaises(ValueError):
            self.schedule.due(18000)

if __name__ == '__main__':
    unittest.main()
