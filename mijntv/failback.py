"""Low-priority, decoded-video validation before returning TV to primary."""
from concurrent.futures import ThreadPoolExecutor
import logging
import queue
import subprocess
import tempfile
import threading
import time

INTERVAL = 3600
VALIDATION_SECONDS = 60


class PrimaryProbe:
    def __init__(self, hub, channel, source):
        self.hub, self.channel, self.source = hub, channel, source
        self.stop = threading.Event()
        self.feed = None
        self.process = None
        self.lock = threading.RLock()

    def cancel(self):
        self.stop.set()
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
            with self.hub.lock:
                feed = self.feed
                if feed:
                    feed.close()
                    if self.hub.slots.get('primary-check') is feed:
                        self.hub.slots.pop('primary-check', None)
                    self.hub.feeds.pop(feed.token, None)

    def run(self):
        try:
            with self.lock, self.hub.lock:
                key = self.hub.account_key(self.source.get('account','primary'))
                if (self.stop.is_set() or key in self.hub.occupied_accounts()
                        or (self.hub.mobile and self.hub.mobile['key'] == key)):
                    return False
                # The free-account check and acquisition are atomic. Never
                # preempt a mobile viewer, recording, or another TV feed.
                self.feed = self.hub.acquire('primary-check', self.channel, dict(self.source, diagnostic_probe=True))
                address = self.hub.url(self.feed)
            with tempfile.TemporaryFile(mode='w+b') as errors:
                with self.lock:
                    if self.stop.is_set(): return False
                    self.process = subprocess.Popen([
                        'ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'info',
                        '-stats_period', '1', '-progress', 'pipe:1', '-re',
                        '-rw_timeout', '10000000', '-i', address,
                        '-t', str(VALIDATION_SECONDS), '-map', '0:v:0', '-map', '0:a?',
                        '-vf', 'scale=160:-2,blackdetect=d=5:pix_th=0.1',
                        '-f', 'null', '-'], stdout=subprocess.PIPE,
                        stderr=errors, text=True)
                progress = queue.Queue()
                def read():
                    for line in self.process.stdout:
                        if line.startswith('out_time_us='):
                            try: progress.put((time.monotonic(), int(line.split('=', 1)[1])/1e6))
                            except ValueError: pass
                reader = threading.Thread(target=read, daemon=True);reader.start()
                started = last_advance = time.monotonic()
                position = 0
                first_advance = None
                while not self.stop.wait(.2):
                    while True:
                        try: stamp, value = progress.get_nowait()
                        except queue.Empty: break
                        if value > position:
                            if first_advance is None: first_advance = stamp
                            position = value;last_advance = stamp
                    now = time.monotonic()
                    if self.process.poll() is not None:
                        reader.join(timeout=1)
                        while not progress.empty():
                            position = max(position, progress.get_nowait()[1])
                        errors.seek(0)
                        black = b'black_start:' in errors.read()
                        return (self.process.returncode == 0 and position >= VALIDATION_SECONDS-1 and not black
                                and first_advance is not None
                                and now-first_advance <= max(5, VALIDATION_SECONDS*1.1))
                    if now-started > VALIDATION_SECONDS+30 or now-last_advance > (20 if position == 0 else 3):
                        return False
                return False
        except (OSError, ValueError):
            return False
        finally:
            self.cancel()
            if self.process:
                try: self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill();self.process.wait()
                if self.process.stdout: self.process.stdout.close()


class PrimaryReturn:
    """One hourly attempt per continuous backup session; all UI work stays on Tk."""
    def __init__(self, hub):
        self.hub = hub
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='primary-check')
        self.preferred = 'primary'
        self.key = None
        self.due = None
        self.probe = self.future = self.candidate = None

    def cancel(self):
        if self.probe: self.probe.cancel()
        self.probe = self.future = self.candidate = None

    def started(self, channel, source, now):
        key = (channel['id'], source['id']) if source.get('account', 'primary') != self.preferred else None
        same_backup_session = bool(key and self.key and key[0] == self.key[0])
        self.cancel()
        if key != self.key:
            self.key = key
            if not same_backup_session:
                self.due = now+INTERVAL if key else None

    def poll(self, channel, sources, active_id, now):
        if self.key != (channel['id'], active_id):
            return None
        if self.future:
            if not self.future.done(): return None
            try: healthy = self.future.result()
            except Exception: healthy = False
            candidate = self.candidate
            self.cancel()
            self.due = now+INTERVAL
            logging.getLogger('mijntv.stream').info('stream_primary_check result=%s source_id=%s',
                'healthy' if healthy else 'not_ready', candidate['id'])
            key = self.hub.account_key(self.preferred)
            if (key in self.hub.occupied_accounts()
                    or (self.hub.mobile and self.hub.mobile['key'] == key)):
                self.due = now+60
                return None
            return candidate if healthy and any(s['id'] == candidate['id'] for s in sources) else None
        if self.due is None or now < self.due: return None
        self.due = now+INTERVAL
        key = self.hub.account_key(self.preferred)
        if (key in self.hub.occupied_accounts()
                or (self.hub.mobile and self.hub.mobile['key'] == key)):
            # Try again soon after the account becomes free without opening a stream.
            self.due = now+60
            return None
        self.candidate = next((s for s in sources if s.get('account', 'primary') == self.preferred), None)
        if self.candidate:
            self.probe = PrimaryProbe(self.hub, channel, self.candidate)
            self.future = self.executor.submit(self.probe.run)
            logging.getLogger('mijntv.stream').info('stream_primary_check result=started source_id=%s', self.candidate['id'])
        return None

    def close(self):
        self.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
