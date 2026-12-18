import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from mijntv.kodi import KodiBoot
from mijntv.store import Store


class KodiBootTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.store = Store(str(self.base / 'data'))
        with self.store.connect() as db:
            db.execute('CREATE TABLE recordings (state TEXT, start REAL, end REAL)')
        self.control = KodiBoot(self.store, self.base, boot_id='this-boot')
        (self.base / 'enabled').touch()
        (self.base / 'kodi-control-ready').write_text('this-boot\n')

    def test_request_preserves_auto_start_and_sets_recorder_lease(self):
        result = self.control.request()
        self.assertTrue(result['pending'])
        self.assertEqual((self.base / 'kodi-once').read_text(), 'this-boot\n')
        self.assertTrue((self.base / 'enabled').exists())
        self.assertGreater(float(self.store.setting('update_lease_until')), time.time())
        self.assertEqual((self.base / 'kodi-once').stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.control.request()['pending'])

    def test_stale_launcher_from_previous_boot_is_not_supported(self):
        (self.base / 'kodi-control-ready').write_text('previous-boot')
        with self.assertRaises(ValueError):
            self.control.request()
        self.assertFalse((self.base / 'kodi-once').exists())

    def test_running_update_blocks_request(self):
        with (self.base / 'update.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, 'update'):
                self.control.request()
        self.assertFalse((self.base / 'kodi-once').exists())

    def test_recordings_block_request_without_leaving_marker_or_lease(self):
        with self.store.connect() as db:
            # Use a minimal database table to exercise the guard independently
            # of recording setup/provider accounts.
            db.execute('DROP TABLE recordings')
            db.execute('CREATE TABLE recordings (state TEXT, start REAL, end REAL)')
        for state, start in [('recording', time.time()-30), ('queued', time.time()+60)]:
            with self.subTest(state=state):
                with self.store.connect() as db:
                    db.execute('DELETE FROM recordings')
                    db.execute('INSERT INTO recordings VALUES (?,?,?)', (state, start, time.time()+3600))
                with self.assertRaisesRegex(ValueError, 'opname'):
                    self.control.request()
                self.assertFalse((self.base / 'kodi-once').exists())
                self.assertFalse(self.store.setting('update_lease_until'))

    def test_first_boot_opens_kodi_and_restores_iptv_flag_for_next_boot(self):
        (self.base / 'kodi-once').write_text('previous-boot\n')
        binary = self.base / 'systemctl'
        binary.write_text('#!/bin/sh\n[ ! -e "$IPTV_BASE/enabled" ] || exit 9\nprintf "%s\\n" "$*" > "$IPTV_BASE/systemctl-call"\n')
        binary.chmod(0o700)
        launcher = Path(__file__).resolve().parents[1] / 'deploy/libreelec/run-tv.sh'
        result = subprocess.run(['/bin/sh', str(launcher)], env={**os.environ, 'IPTV_BASE': str(self.base), 'PATH': str(self.base)+':'+os.environ['PATH']}, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.base / 'systemctl-call').read_text().strip(), 'start kodi.service')
        self.assertTrue((self.base / 'enabled').exists())
        self.assertFalse((self.base / 'kodi-once').exists())
        self.assertFalse((self.base / 'kodi-control-ready').exists())
