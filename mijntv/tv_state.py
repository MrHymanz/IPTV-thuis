"""Persist navigation without blocking playback on background catalogue writes."""
import sqlite3


class TVState:
    def __init__(self, store):
        self.store = store
        self.pending = {}

    def remember(self, screen, channel=None, kind=None):
        values = {'tv_screen': screen if screen in ('home', 'live', 'discover') else 'home'}
        if channel:
            values['tv_last_channel'] = str(channel)
        if kind in ('movie', 'series', 'youtube'):
            values['tv_discover_kind'] = kind
        self.pending.update(values)
        return self.flush()

    def flush(self):
        if not self.pending:
            return True
        try:
            with self.store.connect(timeout=.05) as db:
                current = dict(db.execute("SELECT key,value FROM settings WHERE key LIKE 'tv_%'"))
                changed = [(key, value) for key, value in self.pending.items() if current.get(key) != value]
                # Restoring an already saved screen must not acquire a writer lock.
                if changed:
                    db.executemany('''INSERT INTO settings (key,value) VALUES (?,?)
                        ON CONFLICT(key) DO UPDATE SET value=excluded.value''', changed)
        except sqlite3.OperationalError as error:
            if 'locked' not in str(error).lower() and 'busy' not in str(error).lower():
                raise
            return False
        self.pending.clear()
        return True

    def load(self, channels):
        screen = self.store.setting('tv_screen', 'home')
        channel = self.store.setting('tv_last_channel')
        kind = self.store.setting('tv_discover_kind', 'movie')
        index = next((i for i, c in enumerate(channels) if c['id'] == channel), None)
        if screen not in ('home', 'live', 'discover'):
            screen = 'home'
        if screen == 'live' and (index is None or not channels[index].get('available', False)):
            screen = 'home'
        return {'screen': screen, 'index': index, 'kind': kind if kind in ('movie', 'series', 'youtube') else 'movie'}
