"""mpv IPC controller. Stream credentials never go into process arguments."""
import json
import logging
import os
import queue
import socket
import subprocess
import tempfile
import threading
import time
import uuid

from .youtube_quality import format_selector
from .youtube_network import proxy_url
from .youtube_captions import EXTRACTOR_OPTIONS, subtitle_tracks
from .video_health import black_frame
from .audio import audio_device
from .spoken import safe_audio, spoken_audio
from .diagnostics import PROPERTIES, StreamWatchdog, safe_snapshot


class Player:
    def __init__(self, window_id, hwdec='auto-safe'):
        if hwdec not in ('auto-safe', 'no'):
            raise ValueError('Ongeldige decoderkeuze.')
        self.events = queue.Queue()
        self.ended = threading.Event()
        self.ended.set()
        self.lock = threading.Lock()
        self.status_lock = threading.Lock()
        self.status = {}
        self.stop_waiters = {}
        self.watchdog = StreamWatchdog()
        self.watchdog_enabled = True
        self.last_warning = 0
        self.generation = 0
        self.monitor_active = False
        self.audio_waiting_start = True
        self.audio_choice = None
        self.audio_rejected = False
        self.monitor_stop = threading.Event()
        self.directory = tempfile.TemporaryDirectory(prefix='iptv-')
        self.socket_path = os.path.join(self.directory.name, 'mpv.sock')
        self.audio_output = 'auto'
        audio = []
        device = audio_device()
        if device:
            audio = ['--ao=alsa', '--audio-device=' + device, '--audio-channels=stereo']
        initialized_at = time.monotonic()
        self.process = subprocess.Popen([
            'mpv', '--no-config', '--idle=yes', '--keep-open=no', '--force-window=yes',
            '--wid=' + str(window_id), '--input-ipc-server=' + self.socket_path,
            '--input-default-bindings=no', '--input-vo-keyboard=no', '--input-terminal=no',
            '--aid=no', '--osc=no', '--osd-level=0', '--cursor-autohide=always', '--terminal=no',
            '--ytdl-format=' + format_selector('auto'),
            '--cache=yes', '--demuxer-max-bytes=64MiB', '--vo=gpu,x11', '--hwdec=' + hwdec,
        ] + audio, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.connection = None
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and self.process.poll() is None:
            try:
                conn = socket.socket(socket.AF_UNIX)
                conn.connect(self.socket_path)
                self.connection = conn
                break
            except OSError:
                conn.close()
                time.sleep(.05)
        if self.connection is None:
            logging.getLogger('mijntv.stream').info(
                'player_initialization_failed reason=%s process_exit=%s elapsed_seconds=%.2f',
                'mpv_exited' if self.process.poll() is not None else 'ipc_timeout',
                self.process.poll(), time.monotonic()-initialized_at)
            self.close()
            raise RuntimeError('De videospeler kon niet starten. Controleer mpv en de beeldscherminstellingen.')
        os.chmod(self.socket_path, 0o600)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self.command('request_log_messages', 'warn')
            for index, name in enumerate(('time-pos', 'duration', 'pause', 'track-list', 'video-params')):
                self.command('observe_property', index, name)
        except (RuntimeError, OSError):
            logging.getLogger('mijntv.stream').info('player_initialization_failed reason=ipc_setup')
            self.close()
            raise
        logging.getLogger('mijntv.stream').info('player_ready elapsed_seconds=%.2f', time.monotonic()-initialized_at)
        threading.Thread(target=self._monitor, daemon=True).start()
        threading.Thread(target=self._monitor_picture, daemon=True).start()

    def _read(self):
        try:
            with self.connection.makefile('rb') as stream:
                for line in stream:
                    try:
                        message = json.loads(line)
                        request = message.get('request_id', '')
                        if isinstance(request, str) and request.startswith('stop:'):
                            with self.status_lock:
                                waiter = self.stop_waiters.get(request)
                                if waiter and message.get('error') == 'success':
                                    waiter.set()
                        if isinstance(request, str) and request.startswith('health:'):
                            key = request.split(':', 1)[1]
                            if key in PROPERTIES:
                                with self.status_lock:
                                    self.status[key] = message.get('data')
                                    self.status['_received'] = time.monotonic()
                        if message.get('event') == 'property-change' and message.get('name') in ('time-pos', 'duration', 'pause', 'track-list', 'video-params'):
                            with self.status_lock:
                                self.status[message['name']] = message.get('data')
                        if message.get('event') == 'start-file':
                            self.audio_waiting_start = False
                        if (message.get('event') == 'property-change' and message.get('name') == 'track-list'
                                and not self.audio_waiting_start):
                            self.check_audio(message.get('data'))
                            self.events.put({'event':'tracks-changed','generation':self.generation})
                        if message.get('event') == 'log-message':
                            text = message.get('text', '').lower()
                            category = 'decoder' if any(word in text for word in ('decode', 'corrupt', 'invalid nal')) else 'network' if any(word in text for word in ('http', 'connection', 'timed out', 'tls')) else 'player'
                            now = time.monotonic()
                            if now-self.last_warning >= 5:
                                self.last_warning = now
                                self.events.put({'event': 'diagnostic-error', 'category': category})
                        if message.get('event') in ('end-file', 'shutdown'):
                            self.ended.set()
                        if message.get('event') in ('file-loaded', 'end-file', 'shutdown'):
                            # Do not forward error text or metadata containing provider URLs.
                            self.events.put({'event': message['event'], 'reason': message.get('reason', '')})
                    except (ValueError, UnicodeError, RuntimeError):
                        continue
        except OSError:
            pass
        self.events.put({'event': 'disconnected'})

    def check_audio(self, tracks):
        if not isinstance(tracks, list) or self.audio_rejected:
            return
        identifier, rejected = safe_audio(tracks)
        if rejected:
            self.audio_rejected = True
            self.command('set_property', 'aid', 'no')
            self.events.put({'event':'spoken-subtitles','generation':self.generation})
        elif identifier is not None and (identifier != self.audio_choice or any(
                t.get('type') == 'audio' and t.get('selected') and spoken_audio(t) for t in tracks)):
            self.audio_choice = identifier
            self.command('set_property', 'aid', identifier)

    def set_audio_output(self, selected, resolved):
        self.command('set_property', 'audio-device', resolved)
        self.audio_output = selected

    def command(self, *args, request_id=None):
        with self.lock:
            if not self.connection or self.process.poll() is not None:
                raise RuntimeError('De videospeler is gestopt. Kies opnieuw een zender.')
            try:
                message = {'command': list(args)}
                if request_id is not None:
                    message['request_id'] = request_id
                self.connection.sendall((json.dumps(message) + '\n').encode())
            except OSError:
                raise RuntimeError('De videospeler reageert niet. Kies opnieuw een zender.') from None

    def snapshot(self):
        with self.status_lock:
            result=safe_snapshot(self.status)
            params=self.status.get('video-params')
            if isinstance(params,dict):
                result['video-params']={key:params[key] for key in ('w','h')
                                       if isinstance(params.get(key),int) and not isinstance(params[key],bool) and params[key]>0}
            return result

    def subtitle_tracks(self):
        with self.status_lock:
            return subtitle_tracks(self.status.get('track-list'))

    def _monitor(self):
        while not self.monitor_stop.wait(2):
            if not self.monitor_active:
                continue
            try:
                with self.lock:
                    if not self.connection or self.process.poll() is not None:
                        continue
                    for key in PROPERTIES:
                        if key.startswith('video-'):
                            continue
                        self.connection.sendall((json.dumps({'command': ['get_property', key],
                                                            'request_id': 'health:'+key})+'\n').encode())
                with self.status_lock:
                    values = dict(self.status)
                    if self.watchdog_enabled and self.watchdog.stalled(values, time.monotonic()):
                        self.events.put({'event': 'stalled', 'reason': self.watchdog.reason, 'snapshot': safe_snapshot(values)})
            except (RuntimeError, OSError):
                return

    def check_picture(self):
        with self.status_lock:
            generation = self.generation
            if self.status.get('pause') is True or self.status.get('core-idle') is not False:
                return
        path = os.path.join(self.directory.name, 'frame.jpg')
        verified = False
        try:
            # A separate IPC connection keeps large captures out of the event reader.
            with socket.socket(socket.AF_UNIX) as connection:
                connection.settimeout(5)
                connection.connect(self.socket_path)
                connection.sendall((json.dumps({'command': ['screenshot-to-file', path, 'video'],
                                                'request_id': 'picture'})+'\n').encode())
                with connection.makefile('rb') as stream:
                    for line in stream:
                        response = json.loads(line)
                        if response.get('request_id') == 'picture':
                            if response.get('error') != 'success':
                                return
                            break
                    else:
                        return
            black = black_frame(path)
            with self.status_lock:
                if generation == self.generation and self.monitor_active:
                    self.status['video-black'] = black
                    self.status['video-checked-at'] = time.monotonic()
                    verified = True
        except (ImportError, OSError, ValueError):
            # Unknown picture status never certifies a source as healthy.
            return
        finally:
            if not verified:
                with self.status_lock:
                    if generation == self.generation:
                        self.status.pop('video-black', None)
                        self.status.pop('video-checked-at', None)
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

    def _monitor_picture(self):
        while not self.monitor_stop.wait(10):
            if self.monitor_active and self.watchdog_enabled:
                self.check_picture()

    def play(self, url, proxy='', youtube=False):
        proxy = proxy_url(proxy)
        self.audio_waiting_start = True
        self.audio_choice = None
        self.audio_rejected = False
        self.command('set_property', 'aid', 'no')
        self.ended.clear()
        with self.status_lock:
            self.generation += 1
            self.status.clear()
            self.watchdog.reset(time.monotonic())
        self.monitor_active = True
        address, separator, raw_headers = url.partition('|')
        headers = []
        if separator:
            from urllib.parse import parse_qsl
            headers = [f'{key}: {value}' for key, value in parse_qsl(raw_headers)
                       if '\r' not in key + value and '\n' not in key + value]
        self.command('set_property', 'http-header-fields', headers)
        # Older mpv hooks only forward ytdl-raw-options to the extractor.
        # Both extraction (including its proof provider) and playback need the
        # same exit. Reset both on every non-YouTube load.
        raw_options={'proxy':proxy} if proxy else {}
        if youtube:raw_options.update(EXTRACTOR_OPTIONS)
        self.command('set_property', 'options/ytdl-raw-options', raw_options)
        self.command('set_property', 'options/http-proxy', proxy)
        # A YouTube caption preference must not hide subtitles on the next
        # film/recording. YouTube chooses a track after its metadata arrives.
        if youtube or getattr(self,'youtube_mode',False):
            self.command('set_property','sid','no' if youtube else 'auto')
            self.command('set_property','sub-visibility',not youtube)
        self.youtube_mode=youtube
        self.command('loadfile', address, 'replace')
        self.command('set_property', 'pause', False)

    def stop(self, request_id=None):
        with self.status_lock:
            self.generation += 1
            self.monitor_active = False
        if request_id is None:
            self.command('stop')
        else:
            self.command('stop', request_id=request_id)

    def stop_and_wait(self):
        if not self.connection or self.process.poll() is not None:
            return
        identifier, waiter = 'stop:'+uuid.uuid4().hex, threading.Event()
        with self.status_lock:
            self.stop_waiters[identifier] = waiter
        try:
            self.stop(identifier)
            if not waiter.wait(2):
                self.close()
        except RuntimeError:
            self.close()
        finally:
            with self.status_lock:
                self.stop_waiters.pop(identifier, None)

    def close(self):
        self.monitor_stop.set()
        if self.connection:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.connection.close()
            self.connection = None
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.directory.cleanup()
