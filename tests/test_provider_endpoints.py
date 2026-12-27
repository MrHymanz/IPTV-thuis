import hashlib
import json
from pathlib import Path
import socket
import ssl
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request
from mijntv.store import Store
from mijntv.provider_endpoints import endpoints, role_for
from mijntv.account_health import AccountStore
from mijntv.vod_backup import BackupStore


class ProviderEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name)
        self.primary='https://primary.test/get.php?username=main&password=main-secret'
        self.backup='http://backup.test:8080/get.php?username=other&password=backup-secret'
        self.store.set_setting('source',self.primary)
        self.store.set_setting('backup_source',self.backup)
        self.manager=endpoints(self.store)
        self.manager.save('primary',['https://alias1.test','https://alias2.test:8443'])
        self.manager.save('backup',['http://backup-alias.test:8880'])
        self.address='https://primary.test/live/main/main-secret/42.ts?extension=ts'

    def dns(self):return URLError(socket.gaierror(socket.EAI_NONAME,'private DNS details'))

    def test_save_normalizes_deduplicates_and_does_not_expose_credentials(self):
        status=self.manager.save('primary','https://ALIAS1.test/\nhttps://alias1.test\nhttps://primary.test')
        self.assertEqual(status['primary']['urls'],['https://alias1.test'])
        self.assertNotIn('secret',str(status));self.assertNotIn('username',str(status))
        self.assertEqual(self.store.setting('source'),self.primary)
        self.assertEqual(self.store.setting('backup_source'),self.backup)

    def test_refuses_secrets_paths_downgrades_and_too_many_alternates(self):
        for urls in [['https://a.test']*4,['https://user:pass@a.test'],['https://a.test/get.php'],
                     ['https://a.test?password=secret'],['https://@a.test'],['https://a.test\x00'],['https://a.test/#x'],['http://a.test'],['file:///tmp/file'],['https://a.test\nheader']]:
            with self.subTest(urls=urls),self.assertRaises(ValueError):self.manager.save('primary',urls)
        for role in (None,[], 'recording'):
            with self.assertRaises(ValueError):self.manager.save(role,[])

    def test_account_replacement_invalidates_only_that_accounts_alternates(self):
        self.store.set_setting('source',self.primary.replace('main-secret','new-password'))
        self.assertEqual(self.manager.status()['primary']['urls'],[])
        self.assertEqual(len(self.manager.status()['backup']['urls']),1)

    def test_dns_failover_preserves_path_query_headers_and_credentials(self):
        response=Mock();opener=Mock(side_effect=[self.dns(),response])
        request=Request(self.address,headers={'Range':'bytes=10-','Host':'primary.test'})
        self.assertIs(self.manager.open(request,opener=opener,timeout=20),response)
        first,second=[c.args[0] for c in opener.call_args_list]
        self.assertEqual(first.full_url,self.address)
        self.assertEqual(second.full_url,self.address.replace('primary.test','alias1.test'))
        self.assertEqual(second.get_header('Range'),'bytes=10-')
        self.assertIsNone(second.get_header('Host'))
        self.assertLessEqual(opener.call_args_list[1].kwargs['timeout'],8)
        self.assertEqual(self.manager.status()['primary']['active_index'],1)

    def test_all_alternates_fail_before_account_is_exhausted(self):
        opener=Mock(side_effect=self.dns())
        with self.assertRaises(URLError):self.manager.open(Request(self.address),opener=opener,timeout=20)
        hosts=[urlsplit(c.args[0].full_url).hostname for c in opener.call_args_list]
        self.assertEqual(hosts,['primary.test','alias1.test','alias2.test'])
        self.assertTrue(self.manager.exhausted('primary'))
        self.assertNotIn('backup.test',hosts)

    def test_provider_playlists_may_already_contain_an_approved_alternate(self):
        address=self.address.replace('primary.test','alias1.test')
        opener=Mock(side_effect=[self.dns(),self.dns(),Mock()])
        self.manager.open(Request(address),opener=opener)
        self.assertEqual([urlsplit(c.args[0].full_url).hostname for c in opener.call_args_list],
                         ['alias1.test','primary.test','alias2.test'])
        self.assertEqual(self.manager.status()['primary']['active_index'],2)

    def test_expired_login_and_non_dns_errors_do_not_try_alternate_origins(self):
        for error in [HTTPError(self.address,403,'denied',{},None),URLError(TimeoutError())]:
            opener=Mock(side_effect=error)
            with self.assertRaises(type(error)):self.manager.open(Request(self.address),opener=opener)
            self.assertEqual(opener.call_count,1)
            self.assertFalse(self.manager.exhausted('primary'))

    def test_other_hosts_never_receive_account_alternates(self):
        opener=Mock(side_effect=self.dns())
        with self.assertRaises(URLError):self.manager.open(Request('https://cdn.test/live/42.ts'),opener=opener)
        self.assertEqual(opener.call_count,1)
        self.assertFalse(self.manager.exhausted('primary'))

    def test_successful_alternate_is_cached_but_does_not_get_an_infinite_lease(self):
        with patch('mijntv.provider_endpoints.time.monotonic',return_value=100):
            self.manager.open(Request(self.address),opener=Mock(side_effect=[self.dns(),Mock()]))
        with patch('mijntv.provider_endpoints.time.monotonic',return_value=150):
            opener=Mock(return_value=Mock())
            self.manager.open(Request(self.address),opener=opener)
            self.assertIn('alias1.test',opener.call_args.args[0].full_url)
        with patch('mijntv.provider_endpoints.time.monotonic',return_value=191):
            self.assertEqual(self.manager.route(self.address,'primary'),self.address)

    def test_backup_wrappers_share_the_correct_manager_and_role(self):
        for store in [AccountStore(self.store,'backup'),BackupStore(self.store)]:
            self.assertIs(endpoints(store),self.manager)
            self.assertEqual(role_for(store),'backup')
        opener=Mock(side_effect=[self.dns(),Mock()])
        self.manager.open(Request('http://backup.test:8080/series/other/backup-secret/8.mp4'),'backup',opener=opener)
        self.assertIn('backup-alias.test:8880',opener.call_args.args[0].full_url)
        self.assertNotIn('alias1.test',opener.call_args.args[0].full_url)

    def test_direct_video_preparation_resolves_an_alternate_without_fetching_media(self):
        def resolve(host,*args,**kwargs):
            if host=='primary.test':raise socket.gaierror(socket.EAI_NONAME,'dns')
            return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]
        with patch('mijntv.provider_endpoints.socket.getaddrinfo',side_effect=resolve):
            self.assertEqual(self.manager.resolve(self.address,'primary'),self.address.replace('primary.test','alias1.test'))

    def test_busy_catalog_does_not_block_recovery_configuration(self):
        import sqlite3
        before=self.manager.config('primary')
        with patch.object(self.store,'connect',side_effect=sqlite3.OperationalError('database is locked')) as connect:
            self.assertEqual(self.manager.config('primary'),before)
        connect.assert_called_once_with(timeout=.1)

    def test_playlist_refresh_routes_requests_but_keeps_favorites_and_source(self):
        import io
        playlist='#EXTM3U\n#EXTINF:-1 tvg-id="npo1.nl",NPO 1\n'+self.address+'\n'
        self.store.import_playlist(playlist,self.primary)
        identifier=self.store.catalog()['items'][0]['id'];self.store.add_favorite(identifier)
        changed=playlist.replace('primary.test','alias1.test')
        response=io.BytesIO(changed.encode());response.headers={};response.geturl=lambda:'https://alias1.test/get.php'
        with patch('mijntv.store.urlopen',side_effect=[self.dns(),response]) as opener:
            self.assertEqual(self.store.refresh_source(),1)
        self.assertIn('alias1.test',opener.call_args.args[0].full_url)
        self.assertEqual(self.store.favorites()[0]['id'],identifier)
        self.assertEqual(self.store.setting('source'),self.primary)

    def test_backup_api_uses_backup_alternates_and_keeps_login_query(self):
        import io
        from mijntv.catchup import Catchup
        for wrapper in (AccountStore(self.store,'backup'),BackupStore(self.store)):
            self.manager.routes.clear()
            provider=Catchup(wrapper)
            with patch('mijntv.catchup.urlopen',side_effect=[self.dns(),io.BytesIO(b'{"user_info":{"auth":1}}')]) as opener:
                self.assertEqual(provider.request(provider.configuration())['user_info']['auth'],1)
            address=opener.call_args.args[0].full_url
            self.assertIn('backup-alias.test:8880/player_api.php',address)
            self.assertIn('username=other',address)
            self.assertIn('password=backup-secret',address)
            self.assertNotIn('main-secret',address)

    def test_manual_test_checks_tls_and_returns_only_safe_states(self):
        with patch('mijntv.provider_endpoints.socket.create_connection',side_effect=ssl.SSLCertVerificationError('private detail')):
            result=self.manager.test('primary')
        self.assertEqual([r['state'] for r in result['results']],['tls_failed']*3)
        self.assertNotIn('private',str(result))
        connection=Mock();context=Mock();context.wrap_socket.return_value=Mock(__enter__=Mock(),__exit__=Mock())
        with patch('mijntv.provider_endpoints.socket.create_connection',return_value=Mock(__enter__=Mock(return_value=connection),__exit__=Mock())), patch('mijntv.provider_endpoints.ssl.create_default_context',return_value=context):
            self.manager.test('primary')
        self.assertEqual(context.wrap_socket.call_count,3)
        self.assertEqual({c.kwargs['server_hostname'] for c in context.wrap_socket.call_args_list},{'primary.test','alias1.test','alias2.test'})
