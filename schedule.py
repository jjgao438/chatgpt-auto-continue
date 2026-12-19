"""Persistent, local interval scheduler. No knowledge of server limits."""
import json
import os
import time
from pathlib import Path


class IntervalSchedule:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.clock = clock

    def last_attempt(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            value = float(data['last_attempt'])
            if not 0 <= value < float('inf'):
                raise ValueError('invalid timestamp')
            return value
        except FileNotFoundError:
            return None

    def next_due(self, seconds):
        last = self.last_attempt()
        return self.clock() if last is None else last + seconds

    def due(self, seconds):
        return self.clock() >= self.next_due(seconds)

    def reserve(self):
        """Persist before UI invocation; ambiguous/crashed attempts are not replayed."""
        now = self.clock()
        temp = self.path.with_suffix('.tmp')
        with temp.open('w', encoding='utf-8') as f:
            json.dump({'last_attempt': now}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.path)
        return now
