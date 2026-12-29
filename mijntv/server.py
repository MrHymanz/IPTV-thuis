"""Authenticated LAN administration. No stream URL appears in API responses or logs."""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .browser_auth import BrowserSessions, same_origin
from .store import MAX_PLAYLIST, xtream_playlist_url
from .backup import BackupAccount
from .logos import LogoCache
from .epg import EPG
from .display import Display
from .audio import Audio
from .kodi import KodiBoot
from .network_control import NetworkControl
from .search import UnifiedSearch
from .catalog_management import CatalogManagement
from .recordings import Recordings
from .streams import StreamHub
from .mobile import MobilePlayback
from .vod import VOD
from .vod_accounts import VODAccounts
from .thumbnails import RecordingThumbnails
from .artwork import Artwork, ArtworkWarmer
from .previews import LivePreviews
from .library import Library
from .account_health import AccountHealth


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 200000).hex()


def credentials(directory, password=None):
    path = Path(directory) / 'admin.json'
    generated = None
    if password is not None or not path.exists():
        password = password or secrets.token_urlsafe(18)
        if len(password) < 12:
            raise ValueError('Gebruik een beheerwachtwoord met minimaal 12 tekens.')
        salt = secrets.token_hex(16)
        data = {'salt': salt, 'hash': hash_password(password, salt)}
        with os.fdopen(os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
            json.dump(data, file)
        os.chmod(path, 0o600)
        generated = password
    with path.open() as file:
        return json.load(file), generated


class AdminServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, store, auth, web_directory):
        self.store, self.auth, self.web_directory = store, auth, Path(web_directory)
        self.browser_auth = BrowserSessions('iptv_session')
        self.logos = LogoCache(Path(store.path).parent, store)
        self.epg = EPG(store)
        self.display = Display(store)
        super().__init__(address, Handler)
        self.streams = StreamHub(store)
        self.previews = LivePreviews(store, self.streams)
        self.recordings = Recordings(store,self.streams)
        self.vod = VODAccounts(VOD(store, self.recordings.catchup))
        self.artwork = Artwork(store, self.vod, self.logos)
        self.thumbnails = RecordingThumbnails(self.recordings, Path(store.path).parent)
        self.mobile = MobilePlayback(store, self.recordings, self.streams, self.vod)
        self.previews.mobile = self.mobile
        self.library = Library(store, self.vod, self.recordings, self.mobile)
        self.artwork_warmer = ArtworkWarmer(self.artwork)
        self.search = UnifiedSearch(store,self.vod,self.recordings)
        self.catalog_management = CatalogManagement(self.vod,self.streams,self.artwork)
        self.network_control = NetworkControl()
        from .reliability import Reliability
        self.reliability=Reliability(store)
        self.account_health=AccountHealth(store)
        self.logos.start()

    def server_close(self):
        if hasattr(self,'catalog_management'):self.catalog_management.close()
        if hasattr(self,'reliability'):self.reliability.close()
        if hasattr(self,'account_health'):self.account_health.close()
        if hasattr(self, 'previews'):
            self.previews.close()
        if hasattr(self, 'logos'):
            self.logos.close()
        if hasattr(self, 'artwork_warmer'):
            self.artwork_warmer.close()
        if hasattr(self, 'thumbnails'):
            self.thumbnails.close()
        if hasattr(self, 'vod'):
            self.vod.close()
        if hasattr(self,'mobile'):
            self.mobile.close()
        if hasattr(self,'streams'):
            self.streams.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = 'MijnTV'

    def log_message(self, *args):
        pass  # URLs and playlist credentials must never enter request logs.

    def reply(self, status, data, content_type='application/json; charset=utf-8', extra=None):
        payload = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' https://www.themoviedb.org/assets/; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def verify_browser_credentials(self, username, password):
        return username == 'admin' and hmac.compare_digest(hash_password(password, self.server.auth['salt']), self.server.auth['hash'])

    def authorized(self):
        browser = self.server.browser_auth
        if browser.authenticated(self): return True
        if browser.cookie(self) is not None: return browser.require(self)
        try:
            kind, value = self.headers.get('Authorization', '').split(' ', 1)
            user, password = base64.b64decode(value, validate=True).decode().split(':', 1)
            candidate = hash_password(password, self.server.auth['salt'])
            if kind.lower() == 'basic' and user == 'admin' and hmac.compare_digest(candidate, self.server.auth['hash']):
                return True
        except (ValueError, UnicodeError):
            pass
        # Native TV/stream clients may need a Basic challenge; web browsers use the form.
        web_browser = ('Mozilla' in self.headers.get('User-Agent', '') or
                       bool(self.headers.get('Sec-Fetch-Mode')) or
                       'text/html' in self.headers.get('Accept', ''))
        if not web_browser:
            self.reply(401, {'error': 'Log in als admin.'}, extra={'WWW-Authenticate': 'Basic realm="Mijn TV beheer", charset="UTF-8"'})
            return False
        return browser.require(self)

    def do_GET(self):
        if self.server.browser_auth.route(self, self.verify_browser_credentials, 'IPTV thuis'): return
        if not self.authorized():
            return
        parts = urlsplit(self.path)
        params = parse_qs(parts.query)
        store = self.server.store
        try:
            if parts.path == '/api/mobile/status':
                self.reply(200, self.server.mobile.status(params.get('token', [''])[0]))
            elif parts.path == '/api/mobile/live-preview':
                try:
                    self.reply(200, self.server.previews.get(params.get('id', [''])[0]), 'image/jpeg')
                except ValueError:
                    self.reply(404, {'error': 'Geen momentopname beschikbaar.'})
            elif parts.path == '/api/mobile/library':
                self.reply(200, self.server.library.snapshot(params.get('profile', ['home'])[0]))
            elif parts.path == '/api/mobile/home':
                self.reply(200, self.server.vod.home_context())
            elif parts.path == '/api/mobile/vod':
                kind = params.get('kind', ['movie'])[0]
                options = {key:params[key][0] for key in ('genre', 'year', 'min_rating', 'length') if key in params}
                result = self.server.vod.catalog(kind, params.get('category', [''])[0], params.get('q', [''])[0], params.get('offset', ['0'])[0], params.get('sort', ['title'])[0], **options)
                if result.get('signature'):
                    self.server.artwork_warmer.request_page(result, kind)
                self.reply(200, result)
            elif parts.path == '/api/mobile/recording-cover':
                try:
                    data = self.server.thumbnails.get(params.get('id', [''])[0])
                    self.reply(200, data, 'image/jpeg')
                except (ValueError, OSError):
                    self.reply(404, {'error': 'Thumbnail nog niet beschikbaar.'})
            elif parts.path == '/api/mobile-library':
                self.reply(200, self.server.vod.settings(params.get('refresh', ['0'])[0] == '1'))
            elif parts.path == '/api/image-cache':
                self.reply(200, self.server.logos.status())
            elif parts.path == '/api/artwork-settings':
                self.reply(200, self.server.artwork.status())
            elif parts.path == '/api/mobile/vod/alternatives':
                self.reply(200,self.server.mobile.vod_backups.offers(params.get('kind',['movie'])[0],params.get('id',[''])[0]))
            elif parts.path == '/api/mobile/vod/detail':
                kind, key = params.get('kind', ['movie'])[0], params.get('id', [''])[0]
                detail = self.server.vod.detail(kind, key)
                if detail.get('id'):
                    detail['variants'] = self.server.vod.variants(kind, key, params.get('category', [''])[0])
                self.reply(200, detail)
            elif parts.path == '/api/mobile/vod/cover':
                kind, key = params.get('kind', ['movie'])[0], params.get('id', [''])[0]
                asset = params.get('asset', ['poster'])[0]
                if asset not in ('poster', 'backdrop'):
                    raise ValueError('Ongeldig afbeeldingstype.')
                try:
                    data, mime = self.server.artwork.get(kind, key, asset)
                    self.reply(200, data, mime)
                except ValueError:
                    self.reply(404, {'error': 'Afbeelding niet beschikbaar.'})
            elif parts.path == '/api/mobile/guide':
                guide = self.server.recordings.catchup.guide(params.get('id', [''])[0])
                fields = ('start', 'end', 'title', 'description', 'archive', 'archive_days')
                self.reply(200, {'notice': guide.get('notice', ''), 'days': guide.get('days', 0),
                                 'programmes': [{k: p[k] for k in fields if k in p}
                                                for p in guide.get('programmes', [])]})
            elif parts.path.startswith('/api/mobile/hls/'):
                segments = parts.path.split('/')
                if len(segments) != 6:
                    raise ValueError('Ongeldig videobestand.')
                data, mime = self.server.mobile.asset(segments[4], segments[5])
                self.reply(200, data, mime)
            elif parts.path.startswith('/api/logos/'):
                url = store.channel_logo(parts.path[len('/api/logos/'):])
                if not url:
                    self.reply(404, {'error': 'Geen zenderlogo.'}); return
                try:
                    data, mime = self.server.logos.get(url)
                    self.reply(200, data, mime)
                except ValueError:
                    self.reply(404, {'error': 'Logo niet beschikbaar.'})
            elif parts.path == '/api/storage':
                self.reply(200, self.server.recordings.storage())
            elif parts.path == '/api/recordings':
                self.reply(200, self.server.recordings.list())
            elif parts.path == '/api/account-quality':
                self.reply(200,self.server.reliability.status(params.get('days',['14'])[0]))
            elif parts.path == '/api/provider-endpoints':
                from .provider_endpoints import endpoints
                self.reply(200,endpoints(store).status())
            elif parts.path == '/api/backup-account':
                self.reply(200, BackupAccount(store).status())
            elif parts.path == '/api/recording-input':
                self.reply(200,self.server.recordings.input_settings())
            elif parts.path == '/api/guide':
                self.reply(200, self.server.recordings.guide(params.get('id', [''])[0]))
            elif parts.path.startswith('/api/recordings/file/'):
                file = self.server.recordings.playback(parts.path.rsplit('/', 1)[-1])
                with file.open('rb') as stream:
                    size = os.fstat(stream.fileno()).st_size
                    self.send_response(200)
                    self.send_header('Content-Type', 'video/mp2t')
                    self.send_header('Content-Length', str(size))
                    self.send_header('Content-Disposition', 'attachment; filename="' + file.name + '"')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.end_headers()
                    remaining = size
                    while remaining > 0:
                        chunk = stream.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            elif parts.path == '/api/search':
                self.reply(200,self.server.search.search(params.get('q',[''])[0]))
            elif parts.path == '/api/vod-sources':
                self.reply(200,self.server.catalog_management.sources(params.get('kind',['movie'])[0],params.get('id',[''])[0]))
            elif parts.path == '/api/series-status':
                self.reply(200,self.server.catalog_management.series_status(params.get('id',[''])[0],compare=params.get('compare',['1'])[0]=='1'))
            elif parts.path == '/api/network':
                self.reply(200,self.server.network_control.request())
            elif parts.path == '/api/system/kodi':
                self.reply(200, KodiBoot(store).status())
            elif parts.path == '/api/audio':
                self.reply(200, Audio(store).status())
            elif parts.path == '/api/display':
                self.reply(200, self.server.display.status())
            elif parts.path == '/api/status':
                self.reply(200, {'channels': store.catalog(limit=0)['total'], 'favorites': len(store.favorites()),
                                 'has_source': bool(store.setting('source')),
                                 'revision': os.environ.get('IPTV_REVISION', 'local'),
                                 'has_epg_source': bool(self.server.epg.configuration()[0]),
                                 'epg_updated_at': float(store.setting('epg_refreshed_at', '0'))})
            elif parts.path == '/api/channels':
                offset = max(0, int(params.get('offset', ['0'])[0]))
                self.reply(200, store.catalog(params.get('q', [''])[0], params.get('group', [''])[0], offset))
            elif parts.path == '/api/groups':
                self.reply(200, store.groups())
            elif parts.path == '/api/favorites':
                self.reply(200, store.favorites())
            elif parts.path in ('/', '/admin', '/admin/', '/admin.js', '/admin.css', '/theme.js', '/theme.css', '/tv', '/tv/', '/tv.js', '/tv.css', '/mobile', '/mobile/', '/mobile.js', '/mobile-copy.js', '/mobile.css', '/hls.min.js', '/catchup', '/catchup/', '/catchup.css', '/catchup.js', '/catchup-data.js'):
                filename = {'/hls.min.js': 'hls.min.js', '/catchup': 'catchup.html', '/catchup/': 'catchup.html', '/catchup.css': 'catchup.css', '/catchup.js': 'catchup.js', '/catchup-data.js': 'catchup-data.js', '/mobile': 'mobile.html', '/mobile/': 'mobile.html', '/mobile.js': 'mobile.js', '/mobile-copy.js': 'mobile-copy.js', '/mobile.css': 'mobile.css', '/theme.js': 'theme.js', '/theme.css': 'theme.css', '/admin.js': 'admin.js', '/admin.css': 'admin.css', '/tv': 'tv.html', '/tv/': 'tv.html', '/tv.js': 'tv.js', '/tv.css': 'tv.css'}.get(parts.path, 'admin.html')
                mime = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}[Path(filename).suffix]
                self.reply(200, (self.server.web_directory / filename).read_bytes(), mime + '; charset=utf-8')
            else:
                self.reply(404, {'error': 'Niet gevonden.'})
        except (BrokenPipeError, ConnectionResetError):
            return
        except ValueError as error:
            self.reply(400, {'error': str(error) if parts.path.startswith('/api/mobile/') or parts.path == '/api/mobile-library' else 'Ongeldige zoekopdracht.'})
        except Exception:
            self.reply(500, {'error': 'Er ging iets mis bij het lezen. Probeer opnieuw.'})

    def do_POST(self):
        if self.server.browser_auth.route(self, self.verify_browser_credentials, 'IPTV thuis'): return
        if self.server.browser_auth.authenticated(self) and not same_origin(self):
            self.reply(403, {'error': 'Ongeldige aanvraag.'}); return
        if not self.authorized():
            return
        # A custom header and JSON force cross-origin browser requests to preflight;
        # no CORS permission is given. Origin check also protects cached Basic auth.
        origin = self.headers.get('Origin')
        path = urlsplit(self.path).path
        expected_type = 'application/octet-stream' if path == '/api/import/file' else 'application/json'
        if (self.headers.get('X-MijnTV') != '1' or
                self.headers.get('Content-Type', '').split(';')[0] != expected_type or
                (origin and urlsplit(origin).netloc != self.headers.get('Host'))):
            self.reply(403, {'error': 'Open de beheerpagina op dit apparaat.'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            limit = 256*1024 if path.startswith('/api/mobile-library') or path == '/api/mobile/library/import' else 16384 if path.startswith(('/api/mobile/', '/api/artwork-settings')) else MAX_PLAYLIST if path == '/api/import/file' else MAX_PLAYLIST * 2
            if path.startswith(('/api/network','/api/vod-sources','/api/series-refresh','/api/provider-endpoints','/api/backup-account/preference')):limit=16384
            if not 0 < length <= limit:
                self.reply(413, {'error': 'Aanvraag te groot.' if path.startswith(('/api/mobile/', '/api/artwork-settings')) else 'Upload te groot (maximaal 512 MB M3U).'}); return
            if path == '/api/import/file':
                self.reply(200, {'ok': True, 'imported': self.server.store.import_file(self.rfile, length)})
                return
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('Ongeldige aanvraag.')
            store = self.server.store
            result = {'ok': True}
            if path == '/api/mobile/play':
                profile=self.server.library.profile(data.get('profile', 'home'))
                result['player'] = self.server.mobile.start(dict(data,subtitle_language=profile['preferences']['subtitle_language']))
                if result['player'].get('kind') and result['player'].get('id') is not None:
                    try:
                        self.server.library.bind(result['player'], data.get('profile', 'home'))
                    except Exception:
                        self.server.mobile.stop(result['player']['token'])
                        raise
            elif path == '/api/mobile/library':
                result.update(self.server.library.save(data))
            elif path == '/api/mobile/history/remove':
                result.update(self.server.library.remove_continue(data))
            elif path == '/api/mobile/library/import':
                result.update(self.server.library.import_local(data))
            elif path == '/api/mobile/progress':
                result.update(self.server.library.progress(data))
            elif path == '/api/mobile/tracks':
                result['player'] = self.server.mobile.select_tracks(data)
            elif path == '/api/mobile/diagnostic':
                result.update(self.server.mobile.diagnostic(data))
            elif path == '/api/mobile/preferences':
                result['profile'] = self.server.library.preferences(data.get('profile', 'home'), data.get('preferences'))
            elif path == '/api/mobile-library':
                self.server.vod.save_selection(data.get('selection'))
            elif path == '/api/mobile-library/imdb':
                result['count'] = self.server.vod.chart.save(data.get('entries'))
            elif path == '/api/image-cache':
                result.update(self.server.logos.configure(data.get('limit_gb')))
            elif path == '/api/artwork-settings':
                result['artwork'] = self.server.artwork.configure(data.get('key'))
            elif path == '/api/artwork-settings/test':
                result.update(self.server.artwork.test())
            elif path == '/api/mobile/resume':
                result['items'] = self.server.vod.resume_items(data)
            elif path == '/api/mobile/pause':
                result['player'] = self.server.mobile.pause(data.get('token'), data.get('paused'))
            elif path == '/api/mobile/stop':
                self.server.mobile.stop(data.get('token'))
            elif path == '/api/import/xtream':
                source = xtream_playlist_url(data['server'], data['username'], data['password'])
                result['imported'] = store.import_url(source)
            elif path == '/api/import':
                if data.get('url'):
                    result['imported'] = store.import_url(data['url'])
                else:
                    text = data.get('text', '')
                    if not isinstance(text, str) or len(text.encode()) > MAX_PLAYLIST:
                        raise ValueError('Ongeldige of te grote M3U.')
                    result['imported'] = store.import_playlist(text)
            elif path == '/api/provider-endpoints':
                from .provider_endpoints import endpoints
                result['endpoints']=endpoints(store).save(data.get('role'),data.get('urls',[]))
            elif path == '/api/provider-endpoints/test':
                from .provider_endpoints import endpoints
                result.update(endpoints(store).test(data.get('role')))
            elif path == '/api/backup-account':
                source = xtream_playlist_url(data['server'], data['username'], data['password']) if data.get('server') else data.get('url', '')
                result['backup'] = BackupAccount(store).save(source)
            elif path == '/api/backup-account/preference':
                from .live_accounts import save
                save(store,data.get('account'))
                result['backup']=BackupAccount(store).status()
            elif path == '/api/backup-account/refresh':
                result['backup'] = BackupAccount(store).refresh()
            elif path == '/api/storage':
                result['storage'] = self.server.recordings.save_storage(data['directory'])
            elif path == '/api/recording-input':
                source = xtream_playlist_url(data['server'],data['username'],data['password']) if data.get('server') else data.get('url','')
                result['input'] = self.server.recordings.save_input(source)
            elif path == '/api/recording-input/refresh':
                source=store.setting('recording_source')
                if not source:
                    raise ValueError('Stel eerst een apart opnameaccount in.')
                result['input']=self.server.recordings.save_input(source)
            elif path == '/api/recordings/schedule':
                result['id'] = self.server.recordings.schedule(data['channel_id'], data.get('start'))
            elif path == '/api/recordings/cancel':
                self.server.recordings.cancel(data['id'])
            elif path == '/api/recordings/resume':
                result['id']=self.server.recordings.resume(data['id'])
            elif path == '/api/recordings/delete':
                self.server.recordings.delete(data['id'])
            elif path == '/api/display/overscan':
                current = self.server.display.settings()
                self.server.display.save(current['resolution'], current['margin'],
                                         overscan_x=data['overscan_x'], overscan_y=data['overscan_y'])
                result['native'] = self.server.display.native
            elif path == '/api/network':
                action=data.get('action')
                if action not in ('scan','connect','test'):raise ValueError('Onbekende netwerkopdracht.')
                result.update(self.server.network_control.request(action,**{k:data[k] for k in ('service','password') if k in data}))
            elif path == '/api/vod-sources/block':
                if data.get('signature')!=self.server.vod.configuration_for(data.get('id'))[2][:16]:raise ValueError('Het provideraccount is gewijzigd. Open de titel opnieuw.')
                self.server.vod.block_source(data.get('kind'),data.get('id'),data.get('blocked'))
            elif path == '/api/vod-sources/probe':
                if data.get('signature')!=self.server.vod.configuration_for(data.get('id'))[2][:16]:raise ValueError('Het provideraccount is gewijzigd. Open de titel opnieuw.')
                result['job']=self.server.catalog_management.probe(data.get('kind'),data.get('id'))
            elif path == '/api/series-refresh':
                if data.get('signature')!=self.server.vod.configuration_for(data.get('id'))[2][:16]:raise ValueError('Het provideraccount is gewijzigd. Open de titel opnieuw.')
                result.update(self.server.catalog_management.series_status(data.get('id'),refresh=True,compare=data.get('compare') is True))
            elif path == '/api/system/kodi':
                result.update(KodiBoot(store).request())
            elif path == '/api/audio':
                Audio(store).save(data.get('device'))
                result['native'] = self.server.display.native
            elif path == '/api/display':
                self.server.display.save(data['resolution'], data['margin'], data.get('decoder'), data.get('show_fps'), data.get('refresh_rate'))
                result['native'] = self.server.display.native
            elif path == '/api/epg/refresh':
                result['programmes'] = self.server.epg.refresh()
            elif path == '/api/refresh':
                result['imported'] = store.refresh_source()
            elif path == '/api/favorites/add':
                store.add_favorite(data['id'], data.get('label', ''))
            elif path == '/api/favorites/rename':
                store.rename(data['id'], data['label'])
            elif path == '/api/favorites/remove':
                store.remove(data['id'])
            elif path == '/api/favorites/order':
                store.reorder(data['ids'])
            elif path == '/api/favorites/manual':
                store.manual(data['label'], data['url'])
            else:
                self.reply(404, {'error': 'Niet gevonden.'}); return
            self.reply(200, result)
        except (KeyError, TypeError, json.JSONDecodeError):
            self.reply(400, {'error': 'Ongeldige aanvraag.'})
        except ValueError as error:
            self.reply(400, {'error': str(error)})
        except Exception as error:
            if path == '/api/mobile/play':
                locations=[]
                frame=error.__traceback__
                while frame:
                    locations.append(frame.tb_frame.f_code.co_name)
                    frame=frame.tb_next
                logging.getLogger('mijntv.stream').error(
                    'mobile_request_failed error_type=%s sqlite_code=%s location=%s',
                    type(error).__name__,getattr(error,'sqlite_errorcode',0),'/'.join(locations))
            self.reply(500, {'error': 'De wijziging kon niet worden opgeslagen. Probeer opnieuw.'})
