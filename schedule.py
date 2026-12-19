"""Persistent, local interval scheduler. No knowledge of server limits."""
import json
import os
import time
from pathlib import Path


class IntervalSchedule:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.clock = clock

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}
        if not isinstance(data, dict) or not any(k in data for k in ('started_at', 'last_attempt')):
            raise ValueError('invalid schedule state')
        for key in ('started_at', 'last_attempt'):
            if key in data:
                value = data[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < float('inf'):
                    raise ValueError('invalid timestamp')
        if 'started_at' in data and 'last_attempt' in data and data['last_attempt'] < data['started_at']:
            raise ValueError('invalid timestamp order')
        return data

    def last_attempt(self):
        return self._read().get('last_attempt')

    def next_due(self, seconds):
        data = self._read()
        last = data.get('last_attempt', data.get('started_at'))
        return self.clock() if last is None else last + seconds

    def display_times(self, seconds):
        data = self._read()
        anchor = data.get('last_attempt', data.get('started_at'))
        return data.get('last_attempt'), None if anchor is None else anchor + seconds

    def due(self, seconds):
        return self.clock() >= self.next_due(seconds)

    def _write(self, data):
        temp = self.path.with_suffix('.tmp')
        with temp.open('w', encoding='utf-8') as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.path)

    def ensure_started(self):
        """First activation starts a local clock, not an immediate UI action."""
        if not self._read():
            self._write({'started_at': self.clock()})

    def reserve(self):
        """Persist before window lookup or invocation; unsuccessful attempts count."""
        data = self._read()
        now = self.clock()
        if now < data.get('started_at', 0) or now < data.get('last_attempt', 0):
            raise ValueError('system clock moved backwards')
        data['last_attempt'] = now
        self._write(data)
        return now
