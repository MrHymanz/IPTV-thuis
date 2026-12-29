"""Direct native VOD sessions sharing the mobile catalogue and profile library."""
import secrets
import logging
import threading

from .spoken import spoken_audio


def position_key(signature, kind, key):
    return signature + '-' + kind + '-' + str(key)


def resume_position(library, signature, kind, key):
    return library.get('positions', {}).get(position_key(signature, kind, key), {}).get('position', 0)


def episode_after(episodes, key):
    ordered = sorted(episodes, key=lambda e: (e['season'], e['number'], e['id']))
    index = next((i for i, e in enumerate(ordered) if str(e['id']) == str(key)), -1)
    return ordered[index+1] if 0 <= index < len(ordered)-1 else None


class NativeVOD:
    def __init__(self, services):
        self.services = services
        self.session = None
        self.sequence = 0
        self.preempted = threading.Event()
        self.lock = threading.RLock()

    def prepare(self, item, stop, position=0, excluded=()):
        """Runs off Tk's thread. Only metadata is fetched before reserving a login."""
        services = self.services
        with self.lock:
            self.preempted.clear()
            primary = services.vod.playback(item['kind'], item['id'], item['signature'], excluded=excluded)
            failure = None
            direct_backup = primary.get('account_role') == 'backup'
            for role in (('backup',) if direct_backup else ('primary', 'backup')):
                playback = primary
                if role == 'backup' and not direct_backup:
                    try:
                        playback = services.mobile.vod_backups.playback(item['kind'], str(item['id']))
                    except ValueError:
                        break
                try:
                    services.recordings.reserve_native_vod(role, lambda: self.interrupt(stop))
                except ValueError as error:
                    failure = error
                    continue
                try:
                    services.vod.check(primary['configuration'])
                    if role == 'backup':
                        services.mobile.vod_backups.catalog.check(playback['configuration'])
                    player = dict(token=secrets.token_urlsafe(24), kind=item['kind'], id=str(item['id']),
                                  initial_position=position, duration=playback.get('duration') or 0)
                    services.library.bind(player)
                    self.session = dict(player, url=playback['url'], title=primary['title'], role=role,
                                        source_id=playback.get('source_id', str(item['id'])), source_count=playback.get('source_count', 1),
                                        primary_configuration=primary['configuration'], configuration=playback['configuration'])
                    logging.getLogger('mijntv.stream').info('vod_source_start kind=%s id=%s source_id=%s account=%s', item['kind'], item['id'], self.session['source_id'], role)
                    self.sequence = 0
                    return self.session
                except Exception:
                    services.recordings.release_native_vod()
                    raise
            raise ValueError('Geen vrij kijkaccount met deze titel beschikbaar. Opnames houden voorrang.') from failure

    def verify(self):
        """Called under the recorder lock immediately before mpv opens a URL."""
        if self.preempted.is_set() or not self.session or not self.services.recordings.native_vod:
            raise ValueError('Afspelen geannuleerd: een opname heeft dit account nodig.')
        self.services.vod.check(self.session['primary_configuration'])
        if self.session['role'] == 'backup':
            self.services.mobile.vod_backups.catalog.check(self.session['configuration'])

    def interrupt(self, stop):
        # Called under the recorder lock: never touch Tk or take the session lock.
        self.preempted.set()
        stop()

    def progress(self, position, duration, ended=False):
        with self.lock:
            if not self.session:
                return
            self.sequence += 1
            self.services.library.progress(dict(token=self.session['token'], sequence=self.sequence,
                                                position=max(0, position or 0), duration=max(0, duration or 0), ended=ended))

    def close(self):
        with self.lock:
            self.services.recordings.release_native_vod()
            self.session = None


def track_options(tracks, kind):
    return [t for t in tracks if t.get('type') == kind and not (kind == 'audio' and spoken_audio(t))]
