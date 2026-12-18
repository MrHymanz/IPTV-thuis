"""Request a single LibreELEC/Kodi boot through the native host launcher."""
import fcntl
import os
from pathlib import Path
import time


class KodiBoot:
    def __init__(self, store, base='/storage/iptv-thuis', boot_id=None):
        self.store = store
        self.base = Path(base)
        self.boot_id = boot_id or Path('/proc/sys/kernel/random/boot_id').read_text().strip()

    def status(self):
        try:
            available = ((self.base / 'enabled').is_file() and
                         (self.base / 'kodi-control-ready').read_text().strip() == self.boot_id)
        except OSError:
            available = False
        pending = (self.base / 'kodi-once').exists()
        message = ('De pc gaat herstarten naar Kodi. Deze beheerpagina wordt tijdelijk onbereikbaar.' if pending else
                   'Opent eenmalig Kodi; herstart daarna vanuit Kodi om terug te keren naar IPTV.' if available else
                   'Beschikbaar op LibreELEC met de bijgewerkte opstartservice. Herstart de pc na installatie van deze update om de knop te activeren.')
        return {'available': available, 'pending': pending, 'message': message}

    def request(self):
        if not self.status()['available']:
            raise ValueError('De eenmalige Kodi-start is op deze installatie nog niet beschikbaar.')
        # The native updater holds this same lock throughout build/install.
        with (self.base / 'update.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Er loopt een update. Probeer het daarna opnieuw.') from None
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                now = time.time()
                if db.execute("""SELECT 1 FROM recordings WHERE state='recording'
                    OR (state='queued' AND start<? AND end>?) LIMIT 1""",
                              (now + 600, now)).fetchone():
                    raise ValueError('Er loopt een opname of er begint er binnen tien minuten een. Probeer het daarna opnieuw.')
                # Recorders use the same lease to avoid a new start during shutdown.
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',
                           ('update_lease_until', str(now + 300)))
                marker = self.base / 'kodi-once'
                try:
                    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    return self.status()
                with os.fdopen(fd, 'w') as stream:
                    stream.write(self.boot_id + '\n')
                    stream.flush()
                    os.fsync(stream.fileno())
                directory = os.open(self.base, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        return self.status()
