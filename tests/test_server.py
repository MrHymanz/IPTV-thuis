import base64
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from mijntv.server import AdminServer, credentials
from mijntv.store import Store


class ServerTests(unittest.TestCase):
    def test_mobile_binding_failure_releases_session_and_logs_no_error_text(self):
        player={'token':'private-session','kind':'episode','id':'7'}
        with patch.object(self.server.mobile,'start',return_value=player), \
             patch.object(self.server.library,'bind',side_effect=RuntimeError('https://provider.test/private-password')), \
             patch.object(self.server.mobile,'stop') as stop, \
             self.assertLogs('mijntv.stream',level='ERROR') as logs:
            status,body=self.request('POST','/api/mobile/play',{'kind':'episode','id':'7'})
        self.assertEqual(status,500)
        stop.assert_called_once_with('private-session')
        self.assertIn('error_type=RuntimeError',' '.join(logs.output))
        for secret in ['private-session','private-password','https://']:
            self.assertNotIn(secret,str(logs.output)+body.decode())

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(self.directory.name)
        self.auth, _ = credentials(self.directory.name, 'test-password-123')
        self.server = AdminServer(('127.0.0.1', 0), self.store, self.auth, Path(__file__).resolve().parents[1]/'mijntv/web')
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.addCleanup(self.cleanup)

    def test_live_preference_changes_only_the_requested_setting(self):
        original='https://primary.test/get.php?username=one&password=private'
        self.store.set_setting('source',original)
        self.store.set_setting('backup_source','https://extra.test/get.php?username=two&password=private')
        status,body=self.request('POST','/api/backup-account/preference',{'account':'backup'})
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['backup']['preferred'],'backup')
        self.assertEqual(self.store.setting('source'),original)
        self.assertEqual(self.store.setting('live_preferred_account'),'backup')

    def test_alternate_endpoints_api_requires_admin_and_does_not_change_accounts(self):
        self.store.set_setting('source','https://primary.test/get.php?username=main&password=private')
        status,_=self.request('GET','/api/provider-endpoints',auth=False)
        self.assertEqual(status,401)
        status,data=self.request('POST','/api/provider-endpoints',{'role':'primary','urls':'https://alias.test'})
        self.assertEqual(status,200)
        data=json.loads(data)
        self.assertEqual(data['endpoints']['primary']['urls'],['https://alias.test'])
        self.assertNotIn('private',str(data))
        self.assertIn('primary.test',self.store.setting('source'))
        status,_=self.request('POST','/api/provider-endpoints',{'role':'primary','urls':['http://alias.test']})
        self.assertEqual(status,400)

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.directory.cleanup()

    def request(self, method, path, body=None, auth=True, origin=None, custom=True):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=5)
        headers = {}
        if auth:
            headers['Authorization'] = 'Basic ' + base64.b64encode(b'admin:test-password-123').decode()
        if body is not None:
            body = json.dumps(body)
            headers['Content-Type'] = 'application/json'
            if custom:
                headers['X-MijnTV'] = '1'
        if origin:
            headers['Origin'] = origin
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        status, result = response.status, response.read()
        connection.close()
        return status, result

    def test_management_routes_require_admin_and_csrf(self):
        for path in ('/api/network','/api/search?q=test','/api/vod-sources?kind=movie&id=7','/api/series-status?id=7','/api/provider-endpoints'):
            self.assertEqual(self.request('GET',path,auth=False)[0],401)
        for path in ('/api/network','/api/vod-sources/block','/api/vod-sources/probe','/api/series-refresh','/api/provider-endpoints','/api/provider-endpoints/test','/api/backup-account/preference'):
            self.assertEqual(self.request('POST',path,{},auth=False)[0],401)
            self.assertEqual(self.request('POST',path,{},custom=False)[0],403)
            self.assertEqual(self.request('POST',path,{},origin='https://other.invalid')[0],403)
        with patch.object(self.server.network_control,'request',return_value={'accepted':True}) as request:
            self.assertEqual(self.request('POST','/api/network',{'action':'connect','service':'wifi_a_b_managed_psk','password':'private-test-password'})[0],200)
            request.assert_called_once_with('connect',service='wifi_a_b_managed_psk',password='private-test-password')

    def test_kodi_route_requires_admin_and_csrf(self):
        self.assertEqual(self.request('GET', '/api/system/kodi', auth=False)[0], 401)
        self.assertEqual(self.request('POST', '/api/system/kodi', {}, auth=False)[0], 401)
        self.assertEqual(self.request('POST', '/api/system/kodi', {}, custom=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/system/kodi', {}, origin='https://other.invalid')[0], 403)
        with patch('mijntv.server.KodiBoot') as control:
            control.return_value.status.return_value = {'available': True, 'pending': False}
            control.return_value.request.return_value = {'pending': True}
            self.assertEqual(json.loads(self.request('GET', '/api/system/kodi')[1])['available'], True)
            self.assertEqual(json.loads(self.request('POST', '/api/system/kodi', {})[1])['pending'], True)
            control.return_value.request.assert_called_once()

    def test_home_previews_cache_and_resume_routes_require_auth_and_csrf(self):
        for path in ('/api/mobile/home', '/api/mobile/live-preview?id=one', '/api/image-cache'):
            self.assertEqual(self.request('GET', path, auth=False)[0], 401)
        self.assertEqual(self.request('GET', '/api/mobile/home')[0], 200)
        self.assertEqual(self.request('GET', '/api/mobile/live-preview?id=one')[0], 404)
        self.assertEqual(self.request('POST', '/api/image-cache', {'limit_gb':1}, custom=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/image-cache', {'limit_gb':1})[0], 200)
        self.assertEqual(json.loads(self.request('GET', '/api/image-cache')[1])['limit_gb'], 1)
        self.assertEqual(self.store.setting('image_cache_gb'), '1')
        self.assertEqual(self.request('POST', '/api/mobile/resume', {'signature':'old','items':[]}, custom=False)[0], 403)

    def test_shared_library_and_language_routes_require_login_and_same_origin(self):
        self.assertEqual(self.request('GET','/api/mobile/library',auth=False)[0],401)
        status,raw=self.request('GET','/api/mobile/library')
        self.assertEqual(status,200);self.assertEqual(json.loads(raw)['profile']['name'],'Thuis')
        for path in ('/api/mobile/history/remove','/api/mobile/library','/api/mobile/library/import','/api/mobile/progress','/api/mobile/preferences','/api/mobile/tracks','/api/mobile/diagnostic'):
            self.assertEqual(self.request('POST',path,{},auth=False)[0],401)
            self.assertEqual(self.request('POST',path,{},custom=False)[0],403)
        self.assertEqual(self.request('GET','/api/mobile/library?profile=unknown')[0],400)
        with patch.object(self.server.library,'remove_continue',return_value={'history':[]}) as remove:
            body={'kind':'movie','id':'7','signature':'test'}
            self.assertEqual(self.request('POST','/api/mobile/history/remove',body)[0],200)
            remove.assert_called_once_with(body)
        status,raw=self.request('POST','/api/mobile/preferences',{'preferences':{'autoplay_next':False,'subtitle_language':'off'}})
        self.assertEqual(status,200);self.assertFalse(json.loads(raw)['profile']['preferences']['autoplay_next'])
        with patch.object(self.server.mobile,'select_tracks',return_value={'token':'safe','tracks':{}}) as choose:
            body={'token':'safe','position':100,'audio':2,'subtitle':None}
            self.assertEqual(self.request('POST','/api/mobile/tracks',body)[0],200)
            choose.assert_called_once_with(body)

    def test_backup_match_route_is_private_and_keeps_canonical_scope(self):
        self.assertEqual(self.request('GET','/api/mobile/vod/alternatives?kind=movie&id=7',auth=False)[0],401)
        with patch.object(self.server.mobile.vod_backups,'offers',return_value={'state':'ready','items':[]}) as offers:
            self.assertEqual(self.request('GET','/api/mobile/vod/alternatives?kind=movie&id=7')[0],200)
            offers.assert_called_once_with('movie','7')

    def test_discovery_filter_and_variant_routes_pass_validated_scope(self):
        with patch.object(self.server.vod, 'catalog', return_value={'items':[], 'categories':[]}) as catalog:
            self.assertEqual(self.request('GET', '/api/mobile/vod?kind=movie&genre=Drama&year=2001&min_rating=8&length=medium')[0], 200)
            catalog.assert_called_once_with('movie', '', '', '0', 'title', genre='Drama', year='2001', min_rating='8', length='medium')
        with patch.object(self.server.vod, 'detail', return_value={'id':'7','title':'Test'}) as detail, \
                patch.object(self.server.vod, 'variants', return_value=[{'id':'7'},{'id':'8'}]) as variants:
            status, body = self.request('GET', '/api/mobile/vod/detail?kind=movie&id=7&category=1')
            self.assertEqual(status, 200)
            self.assertEqual(len(json.loads(body)['variants']), 2)
            variants.assert_called_once_with('movie', '7', '1')

    def test_admin_requires_auth_including_static_files(self):
        for path in ('/admin', '/admin.js', '/theme.js', '/theme.css', '/api/favorites', '/api/status', '/api/backup-account', '/tv', '/tv.js', '/tv.css', '/mobile', '/mobile.js', '/mobile.css', '/hls.min.js', '/api/mobile/status', '/catchup', '/catchup.js', '/catchup-data.js', '/catchup.css'):
            self.assertEqual(self.request('GET', path, auth=False)[0], 401)
        self.assertEqual(self.request('GET', '/admin')[0], 200)
        self.assertEqual(self.request('GET', '/api/channels?offset=no')[0], 400)

    def test_browser_form_session_and_logout_preserve_native_basic_auth(self):
        import re
        from urllib.parse import urlencode
        origin = 'https://127.0.0.1:'+str(self.port)
        def request(method, path, body=None, cookie='', basic=False, browser=True):
            c=HTTPConnection('127.0.0.1',self.port,timeout=5)
            headers={'X-Forwarded-Proto':'https'}
            if browser: headers['User-Agent']='Mozilla/5.0'
            if cookie: headers['Cookie']=cookie
            if basic: headers['Authorization']='Basic '+base64.b64encode(b'admin:test-password-123').decode()
            if body is not None:
                body=urlencode(body);headers.update({'Origin':origin,'Content-Type':'application/x-www-form-urlencoded'})
            c.request(method,path,body,headers);r=c.getresponse();result=(r.status,r.getheaders(),r.read());c.close();return result
        status,headers,body=request('GET','/auth/login')
        csrf=re.search(rb'name="csrf" value="([^"]+)"',body)[1].decode()
        challenge=next(v.split(';')[0] for k,v in headers if k.lower()=='set-cookie')
        self.assertEqual(status,200)
        self.assertNotIn('WWW-Authenticate',dict(request('GET','/api/status')[1]))
        self.assertIn('WWW-Authenticate',dict(request('GET','/api/status',browser=False)[1]))
        status,headers,_=request('POST','/auth/login',{'username':'admin','password':'test-password-123','csrf':csrf},challenge)
        self.assertEqual(status,303)
        cookie=next(v.split(';')[0] for k,v in headers if k.lower()=='set-cookie' and v.startswith('__Host-iptv_session='))
        self.assertEqual(request('GET','/api/status',cookie=cookie)[0],200)
        status,headers,_=request('POST','/auth/logout',{},cookie)
        self.assertEqual(status,303)
        tombstone=next(v.split(';')[0] for k,v in headers if k.lower()=='set-cookie')
        self.assertEqual(request('GET','/api/status',cookie=tombstone,basic=True)[0],401)
        self.assertEqual(request('GET','/api/status',basic=True,browser=False)[0],200)

    def test_backup_account_setup_status_refresh_and_remove(self):
        playlist = '#EXTM3U\n#EXTINF:-1 tvg-id="npo1" group-title="NL| TV",NL| NPO 1 HD\nhttps://backup.test/private-stream\n'
        self.store.import_playlist(playlist.replace('backup.test', 'primary.test'))
        self.store.add_favorite(self.store.catalog()['items'][0]['id'])
        with patch('mijntv.backup.live_playlist', side_effect=lambda *a, **kw: io.StringIO(playlist)):
            status, body = self.request('POST', '/api/backup-account',
                                        {'server':'https://backup.test','username':'private-user','password':'private-password'})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)['backup']['matched'], 1)
            status, body = self.request('POST', '/api/backup-account/refresh', {})
            self.assertEqual(status, 200)
        status, body = self.request('GET', '/api/backup-account')
        self.assertEqual(status, 200)
        self.assertNotIn(b'private-user', body)
        self.assertNotIn(b'private-password', body)
        self.assertNotIn(b'private-stream', body)
        self.assertEqual(self.request('POST','/api/backup-account',{'url':''})[0],200)
        self.assertFalse(json.loads(self.request('GET','/api/backup-account')[1])['configured'])
        self.assertEqual(len(self.store.favorites()), 1)

    def test_tv_preview_is_served_with_external_scripts(self):
        for path in ('/tv', '/tv/', '/tv.js', '/tv.css'):
            status, body = self.request('GET', path)
            self.assertEqual(status, 200)
            self.assertTrue(body)
        html = self.request('GET', '/tv')[1]
        self.assertIn(b'src="/tv.js"', html)
        self.assertNotIn(b'<script>', html)
        self.assertIn(b'href="/admin"', html)

    def test_mobile_frontend_is_served(self):
        for path in ('/mobile', '/mobile/', '/mobile.js', '/mobile.css', '/theme.js', '/theme.css'):
            status, body = self.request('GET', path)
            self.assertEqual(status, 200)
            self.assertTrue(body)
        html = self.request('GET', '/mobile')[1]
        self.assertIn(b'viewport-fit=cover', html)
        self.assertIn(b'src="/mobile.js"', html)
        self.assertIn(b'href="/mobile.css"', html)
        self.assertIn(b'src="/theme.js"', html)
        self.assertIn(b'href="/theme.css"', html)

    def test_mobile_vod_routes_require_auth_and_keep_covers_on_server(self):
        self.store.set_setting('source', 'https://provider.test/get.php?username=test&password=test')
        for path in ('/api/mobile/vod', '/api/mobile/vod/detail', '/api/mobile/vod/cover'):
            self.assertEqual(self.request('GET', path, auth=False)[0], 401)
        with patch.object(self.server.vod, 'catalog', return_value={'items': [], 'categories': []}) as catalog:
            self.assertEqual(self.request('GET', '/api/mobile/vod?kind=series&category=12&q=Test&offset=60')[0], 200)
            catalog.assert_called_once_with('series', '12', 'Test', '60', 'title')
        with patch.object(self.server.vod, 'detail', return_value={'title': 'Testserie'}) as detail:
            self.assertEqual(self.request('GET', '/api/mobile/vod/detail?kind=series&id=7')[0], 200)
            detail.assert_called_once_with('series', '7')
        with patch.object(self.server.vod, 'cover_url', return_value='https://private.test/secret'), \
                patch.object(self.server.logos, 'get', return_value=(b'fixture', 'image/png')) as logo:
            status, body = self.request('GET', '/api/mobile/vod/cover?kind=movie&id=7')
            self.assertEqual((status, body), (200, b'fixture'))
            logo.assert_called_once_with('https://private.test/secret')
        with patch.object(self.server.vod, 'catalog', side_effect=ValueError('Stel een Xtream-login in.')):
            status, body = self.request('GET', '/api/mobile/vod')
            self.assertEqual(status, 400)
            self.assertIn(b'Xtream', body)

    def test_mobile_library_and_recording_covers_require_authentication_and_csrf_header(self):
        for path in ('/api/mobile-library', '/api/mobile/recording-cover?id=one', '/mobile-copy.js'):
            self.assertEqual(self.request('GET', path, auth=False)[0], 401)
        self.assertEqual(self.request('GET', '/mobile-copy.js')[0], 200)
        with patch.object(self.server.vod, 'save_selection') as save:
            data = {'selection': {'movie': ['1'], 'series': []}}
            self.assertEqual(self.request('POST', '/api/mobile-library', data, custom=False)[0], 403)
            self.assertEqual(self.request('POST', '/api/mobile-library', data, origin='https://other.test')[0], 403)
            save.assert_not_called()
            self.assertEqual(self.request('POST', '/api/mobile-library', data)[0], 200)
            save.assert_called_once_with(data['selection'])
        with patch.object(self.server.thumbnails, 'get', return_value=b'\xff\xd8\xfffixture'):
            self.assertEqual(self.request('GET', '/api/mobile/recording-cover?id=one'), (200, b'\xff\xd8\xfffixture'))
        with patch.object(self.server.vod, 'settings', side_effect=ValueError('Stel je Xtream-login in.')):
            self.assertIn(b'Xtream', self.request('GET', '/api/mobile-library')[1])

    def test_artwork_settings_are_private_and_do_not_echo_saved_credentials(self):
        self.assertEqual(self.request('GET', '/api/artwork-settings', auth=False)[0], 401)
        key = 'a'*32
        self.assertEqual(self.request('POST', '/api/artwork-settings', {'key': key}, custom=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/artwork-settings', {'key': key}, origin='https://other.test')[0], 403)
        status, body = self.request('POST', '/api/artwork-settings', {'key': key})
        self.assertEqual(status, 200)
        self.assertNotIn(key.encode(), body)
        self.assertEqual(self.store.setting('tmdb_key'), key)
        status, body = self.request('GET', '/api/artwork-settings')
        self.assertTrue(json.loads(body)['configured'])
        self.assertNotIn(key.encode(), body)
        with patch.object(self.server.artwork, 'test', return_value={'ok': True}) as test:
            self.assertEqual(self.request('POST', '/api/artwork-settings/test', {})[0], 200)
            test.assert_called_once()

    def test_provider_artwork_keeps_priority_and_broken_images_use_fallback(self):
        self.store.set_setting('source', 'https://provider.test/get.php?username=test&password=test')
        with patch.object(self.server.vod, 'cover_url', return_value='https://private.test/cover'), \
                patch.object(self.server.logos, 'get', return_value=(b'provider', 'image/jpeg')), \
                patch.object(self.server.artwork, 'fallback') as fallback:
            self.assertEqual(self.request('GET', '/api/mobile/vod/cover?kind=movie&id=7'), (200, b'provider'))
            fallback.assert_not_called()
        with patch.object(self.server.vod, 'cover_url', return_value='https://private.test/broken'), \
                patch.object(self.server.logos, 'get', side_effect=ValueError('Unavailable')), \
                patch.object(self.server.artwork, 'fallback', return_value=(b'tmdb', 'image/jpeg')) as fallback:
            self.assertEqual(self.request('GET', '/api/mobile/vod/cover?kind=series&id=7'), (200, b'tmdb'))
            fallback.assert_called_once_with('series', '7', 'poster')
        with patch.object(self.server.vod, 'backdrop_url', return_value=''), \
                patch.object(self.server.artwork, 'fallback', return_value=(b'backdrop', 'image/jpeg')) as fallback:
            self.assertEqual(self.request('GET', '/api/mobile/vod/cover?kind=movie&id=7&asset=backdrop'), (200, b'backdrop'))
            fallback.assert_called_once_with('movie', '7', 'backdrop')

    def test_mobile_video_and_controls_require_authentication_and_same_origin(self):
        with patch.object(self.server.mobile,'start',return_value={'token':'session','playlist':'/api/mobile/hls/session/index.m3u8'}) as start:
            body={'kind':'live','id':'favorite'}
            self.assertEqual(self.request('POST','/api/mobile/play',body,auth=False)[0],401)
            self.assertEqual(self.request('POST','/api/mobile/play',body,custom=False)[0],403)
            self.assertEqual(self.request('POST','/api/mobile/play',body,origin='https://evil.test')[0],403)
            start.assert_not_called()
            self.assertEqual(self.request('POST','/api/mobile/play',body)[0],200)
            start.assert_called_once_with(dict(body,subtitle_language='nl'))
        with patch.object(self.server.mobile,'asset',return_value=(b'#EXTM3U','application/vnd.apple.mpegurl')) as asset:
            self.assertEqual(self.request('GET','/api/mobile/hls/session/index.m3u8',auth=False)[0],401)
            asset.assert_not_called()
            self.assertEqual(self.request('GET','/api/mobile/hls/session/index.m3u8'),(200,b'#EXTM3U'))
            asset.assert_called_once_with('session','index.m3u8')

    def test_mobile_guide_only_returns_programme_metadata(self):
        with patch.object(self.server.recordings.catchup,'guide',return_value={
                'days':3,'programmes':[{'start':1,'end':2,'title':'Test','archive':True,
                                       'url':'https://private.test/secret','stream_id':'internal'}]}):
            status,body=self.request('GET','/api/mobile/guide?id=one')
        self.assertEqual(status,200)
        self.assertNotIn(b'private.test',body)
        self.assertNotIn(b'internal',body)

    def test_catchup_mockup_is_served(self):
        for path in ('/catchup', '/catchup/', '/catchup.js', '/catchup.css', '/catchup-data.js'):
            status, body = self.request('GET', path)
            self.assertEqual(status, 200)
            self.assertTrue(body)
        html = self.request('GET', '/catchup')[1]
        self.assertIn(b'src="/catchup-data.js"', html)
        self.assertIn(b'src="/catchup.js"', html)
        self.assertIn(b'id="guide-panel"', html)
        self.assertIn(b'id="recordings-dialog"', html)
        self.assertIn(b'id="programmes"', html)
        self.assertNotIn(b'id="channel"', html)
        self.assertNotIn(b'id="watch"', html)
        self.assertNotIn(b'role="tablist"', html)
        self.assertNotIn(b'id="source-overview"', html)
        self.assertIn(b'id="live-progress"', html)

    def test_cross_origin_and_missing_header_are_rejected(self):
        data = {'label':'Test', 'url':'https://example.test/secret'}
        self.assertEqual(self.request('POST', '/api/favorites/manual', data, origin='https://evil.test')[0], 403)
        self.assertEqual(self.request('POST', '/api/favorites/manual', data, custom=False)[0], 403)
        self.assertEqual(self.store.favorites(), [])

    def test_import_search_add_rename_order_remove_and_secret_redaction(self):
        text = '#EXTM3U\n#EXTINF:-1,Test\nhttps://example.test/user/password/stream'
        self.assertEqual(self.request('POST', '/api/import', {'text':text})[0], 200)
        channels = json.loads(self.request('GET','/api/channels')[1])['items']
        channel_id = channels[0]['id']
        self.assertEqual(self.request('POST','/api/favorites/add',{'id':channel_id})[0], 200)
        self.assertEqual(self.request('POST','/api/favorites/rename',{'id':channel_id,'label':'Nieuwe naam'})[0], 200)
        self.assertEqual(self.request('POST','/api/favorites/order',{'ids':[channel_id]})[0], 200)
        for path in ('/api/channels', '/api/favorites', '/api/status'):
            self.assertNotIn(b'password', self.request('GET',path)[1])
        self.assertEqual(json.loads(self.request('GET','/api/favorites')[1])[0]['label'], 'Nieuwe naam')
        self.assertEqual(self.request('POST','/api/favorites/remove',{'id':channel_id})[0],200)
        self.assertEqual(self.store.favorites(), [])

    def test_invalid_payload_does_not_destroy_data(self):
        self.assertEqual(self.request('POST','/api/import',{'text':'invalid'})[0],400)
        self.assertEqual(self.request('POST','/api/favorites/manual',{'url':'https://example.test'})[0],400)
        self.assertEqual(self.request('POST','/api/not-found',{})[0],404)

    def test_raw_file_upload_and_invalid_replacement(self):
        def upload(body):
            connection = HTTPConnection('127.0.0.1',self.port,timeout=5)
            headers={'Authorization':'Basic '+base64.b64encode(b'admin:test-password-123').decode(),
                     'Content-Type':'application/octet-stream','X-MijnTV':'1'}
            connection.request('POST','/api/import/file',body,headers)
            response=connection.getresponse()
            result=(response.status,json.loads(response.read()))
            connection.close()
            return result
        body=b'#EXTM3U\n#EXTINF:-1,Test\nhttps://example.test/stream'
        self.assertEqual(upload(body),(200,{'ok':True,'imported':1}))
        self.assertEqual(upload(b'not a playlist')[0],400)
        self.assertEqual(self.store.catalog()['total'],1)

    def test_favorite_logo_is_proxied_cached_and_auth_protected(self):
        png=b'\x89PNG\r\n\x1a\n' + b'test-raster'
        requests=[]
        class Images(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200); self.send_header('Content-Length',str(len(png)))
                self.end_headers(); self.wfile.write(png)
        image_server=ThreadingHTTPServer(('127.0.0.1',0),Images)
        threading.Thread(target=image_server.serve_forever,daemon=True).start()
        try:
            logo=f'http://127.0.0.1:{image_server.server_port}/logo.png?secret=provider-password'
            self.store.import_playlist(f'#EXTM3U\n#EXTINF:-1 tvg-logo="{logo}",Test\nhttps://example.test/stream')
            channel_id=self.store.catalog()['items'][0]['id']; self.store.add_favorite(channel_id)
            favorite=json.loads(self.request('GET','/api/favorites')[1])[0]
            self.assertNotIn('provider-password',json.dumps(favorite))
            path=favorite['logo']
            self.assertTrue(path.startswith('/api/logos/'))
            self.assertEqual(self.request('GET',path,auth=False)[0],401)
            self.assertEqual(self.request('GET',path),(200,png))
            self.assertEqual(self.request('GET',path),(200,png))
            self.assertEqual(len(requests),1)
        finally:
            image_server.shutdown(); image_server.server_close()

    def test_password_persisted_as_hash_and_not_plaintext(self):
        auth, generated = credentials(self.directory.name)
        self.assertIsNone(generated)
        self.assertEqual(auth, self.auth)
        self.assertNotIn('test-password', Path(self.directory.name, 'admin.json').read_text())

    def test_xtream_import_and_refresh_through_real_provider_endpoint(self):
        requests = []
        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                requests.append(self.path)
                body = ('#EXTM3U\n#EXTINF:-1 tvg-id="1",Test\nhttps://example.test/stream/' + str(len(requests))).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        provider = ThreadingHTTPServer(('127.0.0.1',0),Provider)
        thread = threading.Thread(target=provider.serve_forever,daemon=True)
        thread.start()
        try:
            body = {'server':f'http://127.0.0.1:{provider.server_port}', 'username':'name+&é', 'password':'secret?#&+'}
            status, result = self.request('POST','/api/import/xtream',body)
            self.assertEqual(status,200)
            self.assertEqual(json.loads(result)['imported'],1)
            self.assertEqual(urlsplit(requests[0]).path,'/get.php')
            self.assertEqual(parse_qs(urlsplit(requests[0]).query)['password'],['secret?#&+'])
            channel_id = self.store.catalog()['items'][0]['id']
            self.store.add_favorite(channel_id)
            self.store.rename(channel_id,'Eigen naam')
            self.assertEqual(self.request('POST','/api/refresh',{})[0],200)
            self.assertEqual(len(requests),2)
            self.assertEqual(self.store.favorites(playback=True)[0]['url'],'https://example.test/stream/2')
            self.assertEqual(self.store.favorites()[0]['label'],'Eigen naam')
            for path in ('/api/status','/api/channels','/api/favorites'):
                self.assertNotIn(b'secret',self.request('GET',path)[1])
        finally:
            provider.shutdown()
            provider.server_close()
            thread.join()

    def test_invalid_xtream_login_does_not_fetch_or_replace_existing_catalog(self):
        self.store.manual('Bestaand','https://example.test/stream')
        with patch('mijntv.store.fetch_playlist') as fetch:
            for body in ({'server':'file:///secret','username':'user','password':'secret'},
                         {'server':'https://example.test','username':'user'},
                         {'server':'https://example.test','username':'user','password':''}):
                self.assertEqual(self.request('POST','/api/import/xtream',body)[0],400)
            fetch.assert_not_called()
        self.assertEqual(self.store.catalog()['total'],1)

    def test_audio_output_requires_login_and_only_accepts_hardware_choices(self):
        devices=[{'id':'alsa/plughw:CARD=PCH,DEV=0','label':'Analoog / AUX','available':True,'connected':True}]
        with patch('mijntv.audio.audio_outputs',return_value=devices):
            self.assertEqual(self.request('GET','/api/audio',auth=False)[0],401)
            status,payload=self.request('GET','/api/audio')
            self.assertEqual(status,200)
            self.assertEqual(json.loads(payload)['selected'],'auto')
            body={'device':devices[0]['id']}
            self.assertEqual(self.request('POST','/api/audio',body,custom=False)[0],403)
            self.assertEqual(self.request('POST','/api/audio',body)[0],200)
            self.assertEqual(self.store.setting('audio_device'),devices[0]['id'])
            self.assertEqual(self.request('POST','/api/audio',{'device':'bad'})[0],400)
            self.assertEqual(self.store.setting('audio_device'),devices[0]['id'])

    def test_display_settings_require_login_and_validate_values(self):
        self.assertEqual(self.request('GET', '/api/display', auth=False)[0], 401)
        body = {'resolution':'3840x2160','margin':3,'decoder':'software','show_fps':False,'refresh_rate':'30'}
        self.assertEqual(self.request('POST', '/api/display', body, custom=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/display', body)[0], 200)
        status, payload = self.request('GET', '/api/display')
        result = json.loads(payload)
        self.assertEqual(status, 200)
        self.assertEqual((result['resolution'], result['margin']), ('3840x2160', 3))
        self.assertFalse(result['native'])
        self.assertEqual(self.request('POST', '/api/display', {'resolution':'1920x1080','margin':-1})[0], 400)
        self.assertEqual((result['decoder'], result['show_fps']), ('software', False))
        self.assertEqual(result['refresh_rate'],'30')
        for bad in ({**body,'decoder':'invalid'},{**body,'show_fps':'true'}):
            self.assertEqual(self.request('POST','/api/display',bad)[0],400)
        self.assertEqual(self.server.display.settings(), {**body, 'overscan_x':0, 'overscan_y':0})
        pixels = {'overscan_x':21, 'overscan_y':12}
        self.assertEqual(self.request('POST', '/api/display/overscan', pixels, auth=False)[0], 401)
        self.assertEqual(self.request('POST', '/api/display/overscan', pixels, custom=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/display/overscan', pixels)[0], 200)
        self.assertEqual(self.server.display.settings(), {**body, **pixels})
        self.assertEqual(self.request('POST', '/api/display/overscan', {**pixels, 'overscan_x':201})[0], 400)


    def test_recording_storage_and_epg_routes_are_authenticated_and_private(self):
        import time
        self.store.import_playlist('#EXTM3U\n#EXTINF:-1 tvg-id="test",Test\nhttps://example.test/stream?secret=provider-password')
        channel_id = self.store.catalog()['items'][0]['id']
        self.store.add_favorite(channel_id)
        now = int(time.time())
        with self.store.connect() as db:
            db.execute('INSERT INTO epg_programmes VALUES (?,?,?,?)', ('test',now+100,now+200,'Testprogramma'))
        for path in ('/api/storage','/api/recordings','/api/guide?id='+channel_id,'/api/recordings/file/test'):
            self.assertEqual(self.request('GET',path,auth=False)[0],401)
        directory = str(Path(self.directory.name)/'tv-recordings')
        self.assertEqual(self.request('POST','/api/storage',{'directory':directory},custom=False)[0],403)
        self.assertEqual(self.request('POST','/api/storage',{'directory':directory})[0],200)
        self.assertEqual(json.loads(self.request('GET','/api/storage')[1])['directory'],directory)
        self.assertEqual(json.loads(self.request('GET','/api/guide?id='+channel_id)[1])['programmes'][0]['title'],'Testprogramma')
        with patch('mijntv.recordings.shutil.which',return_value='/usr/bin/ffmpeg'):
            status,payload = self.request('POST','/api/recordings/schedule',{'channel_id':channel_id,'start':now+100})
        self.assertEqual(status,200)
        identifier = json.loads(payload)['id']
        self.assertNotIn(b'provider-password',self.request('GET','/api/recordings')[1])
        self.assertEqual(self.request('POST','/api/recordings/delete',{'id':identifier})[0],400)
        self.assertEqual(self.request('POST','/api/recordings/cancel',{'id':identifier})[0],200)
        Path(directory,identifier+'.ts').write_bytes(b'test-video')
        self.assertEqual(self.request('GET','/api/recordings/file/'+identifier),(200,b'test-video'))
        self.assertEqual(self.request('POST','/api/recordings/delete',{'id':identifier})[0],200)
        self.assertEqual(json.loads(self.request('GET','/api/recordings')[1]),[])

if __name__ == '__main__':
    unittest.main()
