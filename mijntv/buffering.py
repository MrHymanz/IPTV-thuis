"""Observe the active stream; one shared recovery minute, never parallel probes."""
from collections import deque
import math


class BufferHealth:
    def __init__(self):
        self.preferred = 'primary'
        self.key = None
        self.incident = None
        self.reports = []
        self.backup_attempted = False

    def _flush(self, now, switches=0):
        if self.key and (self.watch or self.events or switches):
            self.reports.append({'channel_id':self.key[0], 'source_id':self.key[1], 'account':self.key[3],
                                 'watch_seconds':round(self.watch,3), 'buffer_seconds':round(self.buffer,3),
                                 'underruns':self.events, 'switches':switches})
        self.watch = self.buffer = 0
        self.events = 0
        self.logged = now

    def observe(self, channel, source, attempt, snapshot, now, loading=False):
        key = (channel,source.get('id'),attempt,source.get('account','primary'))
        if key != self.key:
            if self.key: self._flush(now)
            if self.key and (self.key[0] != channel or (self.key[3] != self.preferred and key[3] == self.preferred and self.incident is None)):
                self.incident = None
                self.backup_attempted = False
            self.key = key
            self.started = self.last = self.logged = now
            self.watch = self.buffer = 0
            self.events = 0
            self.window = deque()
            self.previous_bad = False
            self.bad_since = self.good_since = self.good_position = None
            self.reported = self.budget_reported = False
            self.improved = self.good_realtime = False
            self.trial = self.incident is not None
        if now-self.last < .5:
            return None
        elapsed = now-self.last
        self.last = now
        if elapsed > 3:
            self.window.clear()
            self.bad_since = self.good_since = self.good_position = None
            self.previous_bad = False
        paused = snapshot.get('pause') is True or snapshot.get('seeking') is True
        if paused:
            self.improved = self.good_realtime = False
            self.reported = self.budget_reported = False
            if self.incident: self.incident += elapsed
            self.window.clear()
            self.bad_since = self.good_since = self.good_position = None
            self.previous_bad = False
            return None
        cache = snapshot.get('demuxer-cache-state') or {}
        bad = cache.get('underrun') is True or snapshot.get('paused-for-cache') is True
        if not loading:
            interval = min(elapsed,2)
            self.watch += interval
            self.buffer += interval if bad else 0
            rising = bad and not self.previous_bad
            self.events += int(rising)
            if now-self.started < 15 and not bad:
                self.window.clear()  # Completed startup hiccups are not recurring failures.
            self.window.append((now, interval if bad else 0, rising, bad))
            while self.window and now-self.window[0][0] > 45: self.window.popleft()
            self.bad_since = (self.bad_since if self.bad_since is not None else now) if bad else None
            self.previous_bad = bad
        position = snapshot.get('time-pos')
        duration = cache.get('cache-duration')
        numeric = lambda v:isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
        clean = (not loading and not bad and cache.get('eof') is not True
                 and numeric(duration) and duration >= 2 and numeric(position)
                 and snapshot.get('core-idle') is False)
        if clean:
            if self.good_since is None:
                self.good_since, self.good_position = now, position
        else:
            self.good_since = self.good_position = None
        good_for = now-self.good_since if self.good_since is not None else 0
        realtime = clean and good_for >= 1 and .9 <= (position-self.good_position)/good_for <= 1.2
        self.good_realtime = realtime
        improved = self.improved = good_for >= 15 and realtime
        if good_for >= 60 and realtime:
            self.incident = None
        action = None
        bad_samples = [r for r in self.window if r[3]]
        episodes = sum(r[2] for r in self.window)
        bad_seconds = sum(r[1] for r in self.window)
        sustained = self.bad_since is not None and now-self.bad_since >= 10
        recurring = episodes >= 3 and bad_seconds >= 1.5
        spread = episodes >= 2 and bad_samples and now-bad_samples[0][0] >= 25
        if bad and not loading and now-self.started >= 15 and not self.reported and (sustained or recurring or spread):
            if self.incident is None:
                self.incident = bad_samples[0][0] if bad_samples else now
            self.reported = True
            action = 'alternative'
        if (self.incident is not None and key[3] == self.preferred and now-self.incident >= 60
                and not improved and not self.budget_reported):
            self.budget_reported = True
            action = 'backup'
        if now-self.logged >= 15 or action:
            self._flush(now)
        return action

    def new_session(self, now):
        if self.key: self._flush(now)
        self.key = None
        self.incident = None
        self.backup_attempted = False

    def can_remember(self, now):
        if not self.trial and self.incident is None:
            return True
        return self.good_since is not None and now-self.good_since >= 60 and getattr(self, 'good_realtime', False)

    def backup_due(self, now):
        return self.incident is not None and now-self.incident >= 60

    def switched(self, context, now):
        self.reports.append(dict(channel_id=context[0],source_id=context[1],account=context[3],
                                 watch_seconds=0,buffer_seconds=0,underruns=0,switches=1))

    def drain(self):
        reports,self.reports = self.reports,[]
        return reports
