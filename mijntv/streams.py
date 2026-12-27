"""Loopback-only fan-out: one provider connection, independent local consumers."""
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import queue
import logging
import secrets
import hashlib
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qsl, parse_qs, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError,URLError


CONSUMER_BUFFER_CHUNKS = 512  # At most 32 MiB at the 64 KiB reader chunk size.
CONSUMER_WAIT_SECONDS = 2


class RecordingConflict(ValueError):
    pass


class Feed:
    def __init__(self, channel, source, store=None):
        self.store = store
        self.channel = channel
        self.source = source
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        self.consumers = set()
        self.recent = deque(maxlen=16)
        self.started = False
        self.closed = False
        self.recording = False
        self.response = None
        self.process = None
        self.bytes_read = 0
        self.created_at = time.monotonic()
        self.last_data = time.monotonic()
        self.last_observation = self.last_data
        self.last_backpressure_log = float('-inf')

    def subscribe(self):
        with self.lock:
            if self.closed:
                return None
            consumer = queue.Queue(maxsize=CONSUMER_BUFFER_CHUNKS)
            for chunk in self.recent:
                consumer.put_nowait(chunk)
            self.consumers.add(consumer)
            if not self.started:
                self.started = True
                threading.Thread(target=self.read, daemon=True).start()
            return consumer

    def unsubscribe(self, consumer):
        with self.lock:
            self.consumers.discard(consumer)
            if not self.consumers and not self.recording:
                self.close()

    def publish(self, chunk):
        with self.lock:
            if self.closed:
                return
            if not self.bytes_read:
                logging.getLogger('mijntv.stream').info(
                    'stream_first_data channel_id=%s source_id=%s account=%s role_version=2 wait_seconds=%.2f diagnostic_probe=%s',
                    self.channel['id'], self.source['id'],
                    self.source.get('account', 'primary'), time.monotonic()-self.created_at,
                    self.source.get('diagnostic_probe', False))
            self.bytes_read += len(chunk)
            self.last_data = time.monotonic()
            if self.last_data-self.last_observation >= 60:
                logging.getLogger('mijntv.stream').info(
                    'stream_data channel_id=%s source_id=%s account=%s role_version=2 bytes=%s',
                    self.channel['id'], self.source['id'], self.source.get('account', 'primary'), self.bytes_read)
                self.last_observation = self.last_data
            self.recent.append(chunk)
            consumers=list(self.consumers)
        # Never wait with the feed/account lock held: TV preemption and recorder
        # teardown must remain possible while a reader catches up.
        for consumer in consumers:
            with self.lock:
                if self.closed:return
                if consumer not in self.consumers:continue
                try:
                    consumer.put_nowait(chunk)
                    continue
                except queue.Full:
                    independent_reader=any(other is not consumer and not other.full() for other in self.consumers)
            waited=0
            if not independent_reader:
                started=time.monotonic();deadline=started+CONSUMER_WAIT_SECONDS;delivered=False
                while time.monotonic()<deadline:
                    with self.lock:
                        if self.closed:return
                        if consumer not in self.consumers:break
                        if any(other is not consumer and not other.full() for other in self.consumers):break
                    try:
                        consumer.put(chunk,timeout=min(.05,max(.001,deadline-time.monotonic())))
                        delivered=True;break
                    except queue.Full:pass
                waited=time.monotonic()-started
                if delivered:
                    if waited>=.1 and time.monotonic()-self.last_backpressure_log>=60:
                        self.last_backpressure_log=time.monotonic()
                        logging.getLogger('mijntv.stream').info('stream_backpressure source_id=%s wait_seconds=%.2f',self.source['id'],waited)
                    continue
            with self.lock:
                if self.closed:return
                if consumer not in self.consumers:continue
                with consumer.mutex:buffered_bytes=sum(len(part) for part in consumer.queue if part is not None)
                logging.getLogger('mijntv.stream').info(
                    'stream_consumer_slow source_id=%s buffered_bytes=%s incoming_chunk_bytes=%s recording=%s wait_seconds=%.2f',
                    self.source['id'],buffered_bytes,len(chunk),self.recording,waited)
                self.consumers.discard(consumer)
                while True:
                    try:consumer.get_nowait()
                    except queue.Empty:break
                consumer.put_nowait(None)

    def read(self):
        manifest = None
        reason = 'eof'
        try:
            address, _, raw_headers = self.source['url'].partition('|')
            headers = {'User-Agent': 'mpv', 'Accept-Encoding': 'identity'}
            headers.update({k:v for k,v in parse_qsl(raw_headers) if '\r' not in k+v and '\n' not in k+v})
            if urlsplit(address).scheme not in ('http', 'https'):
                raise ValueError('Gedeelde streams vereisen HTTP of HTTPS.')
            request=Request(address,headers=headers)
            if self.store is not None:
                from .provider_endpoints import endpoints
                response=endpoints(self.store).open(request,self.source.get('account','primary'),opener=urlopen,timeout=20)
            else:
                response=urlopen(request,timeout=20)
            final_address=response.geturl() if callable(getattr(response,'geturl',None)) else None
            if isinstance(final_address,str):address=final_address
            with self.lock:
                if self.closed:
                    response.close()
                    return
                self.response = response
            first = response.read1(65536)
            if first.lstrip().startswith(b'#EXTM3U'):
                # Remux HLS packets only; credentials remain in a private manifest.
                response.close()
                if raw_headers:
                    raise ValueError('HLS met aangepaste headers wordt niet ondersteund.')
                manifest = tempfile.NamedTemporaryFile(mode='w', prefix='iptv-feed-', suffix='.ffconcat', delete=False)
                Path(manifest.name).chmod(0o600)
                manifest.write("ffconcat version 1.0\nfile '"+address.replace("'", "'\\''")+"'\noption rw_timeout 20000000\n")
                manifest.close()
                with self.lock:
                    if self.closed:
                        return
                    self.process = subprocess.Popen(['ffmpeg','-nostdin','-hide_banner','-loglevel','quiet',
                        '-f','concat','-safe','0','-protocol_whitelist','file,http,https,tcp,tls,crypto',
                        '-i',manifest.name,'-map','0:v:0?','-map','0:a?','-c','copy','-flush_packets','1',
                        '-f','mpegts','pipe:1'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                reader = self.process.stdout
            else:
                if first:
                    self.publish(first)
                reader = response
            while not self.closed:
                # read1() may return a single 188-byte TS packet. A queue bounded
                # by chunk count then holds only milliseconds of video and can
                # overflow during a harmless burst. Fill bounded 64 KiB blocks
                # instead, giving each consumer approximately 8 MiB of buffering.
                chunk = reader.read(65536)
                if not chunk:
                    break
                self.publish(chunk)
        except HTTPError as error:
            reason = 'http_'+str(error.code)
        except (TimeoutError,socket.timeout):
            reason = 'read_timeout'
        except URLError as error:
            reason = 'read_timeout' if isinstance(error.reason,TimeoutError) else 'connection_error'
        except OSError:
            reason = 'io_error'
        except ValueError:
            reason = 'unsupported_input'
        except Exception:
            reason = 'internal_error'
        finally:
            self.close(reason)
            if manifest:
                Path(manifest.name).unlink(missing_ok=True)

    def close(self, reason='closed'):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            logging.getLogger('mijntv.stream').info('stream_feed_end channel_id=%s source_id=%s account=%s role_version=2 reason=%s bytes=%s duration_seconds=%.1f idle_seconds=%.1f',
                self.channel['id'], self.source['id'], self.source.get('account', 'primary'),
                reason, self.bytes_read, time.monotonic()-self.created_at, time.monotonic()-self.last_data)
            for consumer in self.consumers:
                if consumer.full():
                    try:
                        consumer.get_nowait()
                    except queue.Empty:
                        pass
                consumer.put_nowait(None)
            self.consumers.clear()
            response, process = self.response, self.process
        if response:
            try:
                response.fp.raw._sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass
            # Closing a blocking read must not hold the GUI or hub lock.
            threading.Thread(target=response.close, daemon=True).start()
        if process and process.poll() is None:
            process.terminate()
            def reap():
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            threading.Thread(target=reap, daemon=True).start()


class StreamHub:
    def __init__(self, store=None):
        self.store = store
        self.mobile = None
        self.external_accounts = {}
        self.lock = threading.RLock()
        self.feeds = {}
        self.slots = {}
        self.viewer = None
        hub = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                with hub.lock:
                    feed = hub.feeds.get(self.path.removeprefix('/stream/')) if self.path.startswith('/stream/') else None
                    consumer = feed.subscribe() if feed else None
                if consumer is None:
                    self.send_error(404)
                    return
                self.connection.settimeout(5)
                try:
                    self.send_response(200)
                    self.send_header('Content-Type','video/mp2t')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Connection','close')
                    self.end_headers()
                    while True:
                        try:
                            chunk = consumer.get(timeout=1)
                        except queue.Empty:
                            continue
                        if chunk is None:
                            break
                        self.wfile.write(chunk)
                except (OSError, ValueError):
                    pass
                finally:
                    feed.unsubscribe(consumer)
        self.server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def url(self, feed):
        return f'http://127.0.0.1:{self.server.server_port}/stream/{feed.token}'

    def account_key(self, account):
        setting = {'primary':'source', 'backup':'backup_source', 'recording':'recording_source'}[account]
        address = self.store.setting(setting) if self.store else ''
        params = parse_qs(urlsplit(address).query)
        # Aliases of the same login share a reservation, even across server hostnames.
        if params.get('username') and params.get('password'):
            return hashlib.sha256((params['username'][0]+'\0'+params['password'][0]).encode()).hexdigest()
        return account

    def occupied_accounts(self, include_probes=True):
        with self.lock:
            accounts = {(getattr(f, 'account_key', None) or self.account_key(
                            f.source.get('account', 'recording' if slot=='secondary' else 'primary')))
                        for slot,f in self.slots.items() if (include_probes or slot != 'primary-check')
                        and (not f.closed or f.recording)}
            accounts.update(self.external_accounts.values())
            # Keep the dedicated recording login available, including when idle.
            if self.store and self.store.setting('recording_source'):
                accounts.add(self.account_key('recording'))
            return accounts

    def preempt_mobile(self, account):
        with self.lock:
            if self.mobile and self.mobile['key'] == self.account_key(account):
                self.mobile['stop']()
                self.mobile = None

    def stop_probe(self, account):
        """Real viewers and recordings always take priority over diagnostics."""
        with self.lock:
            probe = self.slots.get('primary-check')
            if probe and probe.account_key == self.account_key(account):
                probe.close()
                self.slots.pop('primary-check', None)
                self.feeds.pop(probe.token, None)

    def reserve_account(self, owner, account):
        with self.lock:
            self.stop_probe(account)
            self.preempt_mobile(account)
            self.external_accounts[owner] = self.account_key(account)

    def release_account(self, owner):
        with self.lock:
            self.external_accounts.pop(owner, None)

    def acquire(self, slot, channel, source, recording=False):
        with self.lock:
            if slot != 'primary-check':
                self.stop_probe(source.get('account', 'recording' if slot == 'secondary' else 'primary'))
            current = self.slots.get(slot)
            if current and current.recording:
                if current.channel['id'] != channel['id']:
                    raise RecordingConflict('Er loopt een opname op '+current.channel['label']+'.')
                if current.closed:
                    raise RecordingConflict('De opnamebron is onderbroken. Stop de opname voordat je opnieuw verbindt.')
                return current
            account = source.get('account', 'recording' if slot=='secondary' else 'primary')
            from .account_health import usable
            if self.store and not usable(self.store,account):
                raise RecordingConflict('Dit provideraccount is verlopen of geblokkeerd.')
            key = self.account_key(account)
            self.preempt_mobile(account)
            for other_slot, feed in self.slots.items():
                if other_slot == slot or (feed.closed and not feed.recording):
                    continue
                other_key = getattr(feed, 'account_key', None) or self.account_key(
                    feed.source.get('account', 'recording' if other_slot=='secondary' else 'primary'))
                if other_key == key:
                    if not feed.closed and feed.channel['id'] == channel['id']:
                        if current and current is not feed:
                            current.close()
                            self.feeds.pop(current.token, None)
                        feed.recording = feed.recording or recording
                        self.slots[slot] = feed
                        return feed
                    raise RecordingConflict('Dit account is al bezet door de tv of een opname.')
            if current and not current.closed and current.channel['id'] == channel['id'] and (recording or current.source['id'] == source['id']):
                current.recording = recording
                return current
            if current:
                current.close()
                self.feeds.pop(current.token,None)
            feed = Feed(channel,dict(source, account=account),self.store)
            feed.account_key = key
            feed.recording = recording
            self.slots[slot] = feed
            self.feeds[feed.token] = feed
            return feed

    def view(self, channel, source):
        with self.lock:
            feed = self.acquire('primary',channel,source)
            self.viewer = feed
            return self.url(feed)

    def stop_view(self):
        with self.lock:
            if self.viewer and not self.viewer.recording:
                self.viewer.close()
            self.viewer = None

    def release_recording(self):
        with self.lock:
            for feed in self.slots.values():
                if feed.recording:
                    feed.recording = False
                    if feed is not self.viewer:
                        feed.close()

    def required_channel(self):
        with self.lock:
            feed = self.slots.get('primary')
            return dict(feed.channel,stream_token=None if feed.closed else feed.token) if feed and feed.recording else None

    def close(self):
        with self.lock:
            for feed in self.slots.values():
                feed.close()
        self.server.shutdown()
        self.server.server_close()
