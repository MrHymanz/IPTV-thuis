"""Persist navigation only, never provider addresses or playback commands."""


class TVState:
    def __init__(self, store):
        self.store = store

    def remember(self, screen, channel=None, kind=None):
        values = {'tv_screen': screen if screen in ('home', 'live', 'discover') else 'home'}
        if channel:
            values['tv_last_channel'] = str(channel)
        if kind in ('movie', 'series', 'youtube'):
            values['tv_discover_kind'] = kind
        with self.store.connect() as db:
            db.executemany('''INSERT INTO settings (key,value) VALUES (?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE value<>excluded.value''', values.items())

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
