import tempfile
import io
import threading
import time
import unittest
from unittest.mock import patch

from mijntv.store import Store, PlaylistTooLarge, parse_m3u, xtream_playlist_url
from urllib.parse import parse_qs, urlsplit


def playlist(token='old'):
    return '#EXTM3U\n#EXTINF:-1 tvg-id="one" group-title="NL, HD",NPO 1\nhttps://example.test/' + token + '/1\n#EXTINF:-1 tvg-id="two" group-title="NL",NPO 2\nhttps://example.test/' + token + '/2\n'


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(self.directory.name)

    def test_explicit_alternatives_work_without_shared_epg_and_respect_blocks(self):
        self.store.import_playlist('#EXTM3U\n'
            '#EXTINF:-1 tvg-id="npo1.nl" group-title="NL",NPO 1\nhttps://example.test/1\n'
            '#EXTINF:-1 tvg-id="" group-title="NL",NPO 1 HD\nhttps://example.test/2\n'
            '#EXTINF:-1 tvg-id="NPO1.nl" group-title="Other",NPO 1 UHD\nhttps://example.test/3\n')
        items = self.store.catalog()['items']
        first = next(c for c in items if c['name']=='NPO 1')
        others = [c for c in items if c['id']!=first['id']]
        self.store.add_favorite(first['id'])
        self.assertEqual(self.store.favorites()[0]['source_count'],1)
        with self.store.connect() as db:
            db.executemany('INSERT INTO favorite_backups VALUES (?,?)',[(first['id'],c['id']) for c in others])
        self.assertEqual(self.store.favorites()[0]['source_count'],3)
        self.store.block_source(others[0]['id'])
        sources = self.store.favorites(playback=True)[0]['sources']
        self.assertEqual(len(sources),2)
        self.assertNotIn(others[0]['id'],[s['id'] for s in sources])

    def test_oversized_xtream_playlist_import_and_refresh_use_live_api(self):
        source='https://example.test/get.php?username=test&password=private'
        with patch('mijntv.store.fetch_playlist',side_effect=PlaylistTooLarge()), patch(
                'mijntv.xtream.live_playlist',side_effect=lambda source: io.StringIO(playlist('live'))):
            self.assertEqual(self.store.import_url(source),2)
            self.store.add_favorite(self.store.catalog()['items'][0]['id'])
            self.assertEqual(self.store.refresh_source(),2)
        self.assertEqual(len(self.store.favorites()),1)

    def test_refresh_preserves_renamed_favorites_and_updates_tokens(self):
        self.store.import_playlist(playlist(), 'https://example.test/list')
        rows = self.store.catalog()['items']
        self.store.add_favorite(rows[0]['id'])
        self.store.add_favorite(rows[1]['id'])
        self.store.rename(rows[0]['id'], 'Nederland 1')
        self.store.reorder([rows[1]['id'], rows[0]['id']])
        self.store.import_playlist(playlist('new'), 'https://example.test/list')
        favorites = self.store.favorites(playback=True)
        self.assertEqual([f['label'] for f in favorites], ['NPO 2', 'Nederland 1'])
        self.assertTrue(all('/new/' in f['url'] for f in favorites))
        self.assertNotIn('url', self.store.favorites()[0])

    def test_blocked_source_survives_refresh_and_cannot_be_remembered(self):
        self.store.import_playlist(playlist())
        channel = self.store.catalog()['items'][0]['id']
        self.store.add_favorite(channel)
        self.store.remember_source(channel, channel)
        self.store.block_source(channel)
        self.store.import_playlist(playlist('new'))
        self.store.remember_source(channel, channel)
        favorite = self.store.favorites(playback=True)[0]
        self.assertFalse(favorite['available'])
        self.assertEqual(favorite['sources'], [])
        self.assertEqual(favorite['url'], '')
        with self.store.connect() as db:
            self.assertIsNone(db.execute('SELECT * FROM favorite_source').fetchone())

    def test_blocking_alternative_keeps_favorite_and_other_sources(self):
        text = playlist() + '#EXTINF:-1 tvg-id="one" group-title="Canal",NPO 1 HD\nhttps://example.test/canal/1\n'
        self.store.import_playlist(text)
        rows = self.store.catalog()['items']
        canonical = next(r['id'] for r in rows if r['name'] == 'NPO 1')
        alternative = next(r['id'] for r in rows if r['name'] == 'NPO 1 HD')
        self.store.add_favorite(canonical)
        self.store.remember_source(canonical, alternative)
        self.store.block_source(alternative)
        self.store.import_playlist(text)
        favorite = self.store.favorites(playback=True)[0]
        self.assertEqual([s['id'] for s in favorite['sources']], [canonical])
        self.assertTrue(favorite['available'])

    def test_missing_favorite_returns_when_channel_returns(self):
        self.store.import_playlist(playlist())
        row = self.store.catalog()['items'][0]
        self.store.add_favorite(row['id'])
        self.store.import_playlist('#EXTM3U\n#EXTINF:-1,Other\nhttps://example.test/other')
        self.assertFalse(self.store.favorites()[0]['available'])
        self.store.import_playlist(playlist('new'))
        self.assertTrue(self.store.favorites()[0]['available'])

    def test_bad_import_preserves_catalog_source_and_manual_channel(self):
        self.store.import_playlist(playlist(), 'https://example.test/list')
        self.store.manual('Eigen zender', 'https://example.test/manual')
        with self.assertRaises(ValueError):
            self.store.import_playlist('not a playlist')
        self.assertEqual(self.store.catalog()['total'], 3)
        self.assertEqual(self.store.setting('source'), 'https://example.test/list')
        self.store.import_playlist(playlist('new'))
        self.assertEqual(self.store.catalog()['total'], 3)

    def test_duplicate_identity_and_quoted_commas(self):
        text = playlist() + '#EXTINF:-1 tvg-id="one" group-title="NL, HD",NPO 1\nhttps://example.test/duplicate'
        rows = parse_m3u('\ufeff' + text)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][2], 'NL, HD')
        self.assertEqual(len({r[0] for r in rows}), 3)

    def test_50000_channels_pagination_and_search(self):
        text = '#EXTM3U\n' + ''.join(f'#EXTINF:-1 tvg-id="{i}" group-title="NL",Zender {i:05d}\nhttps://example.test/{i}\n' for i in range(50000))
        started = time.monotonic()
        self.assertEqual(self.store.import_playlist(text), 50000)
        self.assertEqual(self.store.catalog(offset=49900)['total'], 50000)
        self.assertEqual(len(self.store.catalog(offset=49900)['items']), 100)
        self.assertEqual(self.store.catalog(search='Zender 12345')['total'], 1)
        print(f'\n50.000 zenders importeren en doorzoeken: {time.monotonic()-started:.2f}s')

    def test_literal_search_and_invalid_order(self):
        self.store.import_playlist(playlist())
        self.assertEqual(self.store.catalog(search='%')['total'], 0)
        row = self.store.catalog()['items'][0]
        self.store.add_favorite(row['id'])
        with self.assertRaises(ValueError):
            self.store.reorder([])
        with self.assertRaises(ValueError):
            self.store.manual('Test', 'file:///etc/passwd')

    def test_refresh_failure_and_concurrent_source_change(self):
        self.store.import_playlist(playlist(), 'https://example.test/old')
        self.store.add_favorite(self.store.catalog()['items'][0]['id'])
        with patch('mijntv.store.fetch_playlist', side_effect=ValueError('Netwerkfout')):
            with self.assertRaises(ValueError):
                self.store.refresh_source()
        self.assertEqual(self.store.catalog()['total'], 2)
        def replace_source(source, directory=None):
            self.store.import_playlist(playlist('fresh'), 'https://example.test/new')
            return io.StringIO(playlist('outdated'))
        with patch('mijntv.store.fetch_playlist', side_effect=replace_source):
            with self.assertRaises(ValueError):
                self.store.refresh_source()
        self.assertEqual(self.store.setting('source'), 'https://example.test/new')
        self.assertIn('/fresh/', self.store.favorites(playback=True)[0]['url'])

    def test_automatic_refresh_rejects_vod_only_catalog_and_can_retry(self):
        self.store.import_playlist(playlist(),'https://example.test/list')
        for row in self.store.catalog()['items']: self.store.add_favorite(row['id'])
        before=self.store.favorites(playback=True)
        refreshed=self.store.setting('refreshed_at')
        vod='#EXTM3U\n'+''.join('#EXTINF:-1 group-title="Films",Film '+str(i)+'\nhttps://example.test/vod/'+str(i)+'\n' for i in range(200))
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(vod)):
            with self.assertRaisesRegex(ValueError,'vorige zenderlijst'): self.store.refresh_source()
        self.assertEqual(self.store.favorites(playback=True),before)
        self.assertEqual(self.store.setting('refreshed_at'),refreshed)
        self.assertEqual(self.store.catalog()['total'],2)
        with self.store.connect() as db:
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'channels_import_%'").fetchall())
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(playlist('recovered'))):
            self.store.refresh_source()
        self.assertTrue(all('/recovered/' in f['url'] for f in self.store.favorites(playback=True)))

    def test_automatic_refresh_accepts_metadata_repair_and_individual_removal(self):
        self.store.import_playlist(playlist(),'https://example.test/list')
        for row in self.store.catalog()['items']: self.store.add_favorite(row['id'])
        without_ids=playlist('fresh').replace('tvg-id="one"','tvg-id=""').replace('tvg-id="two"','tvg-id=""')
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(without_ids)):
            self.store.refresh_source()
        self.assertTrue(all(f['available'] for f in self.store.favorites()))
        one='#EXTM3U\n#EXTINF:-1 tvg-id="one" group-title="NL, HD",NPO 1\nhttps://example.test/one\n'
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(one)):
            self.store.refresh_source()
        self.assertEqual(sum(f['available'] for f in self.store.favorites()),1)

    def test_refresh_remembers_favorites_without_epg_when_provider_adds_metadata(self):
        original=playlist().replace('tvg-id="one"','tvg-id=""').replace('tvg-id="two"','tvg-id=""')
        self.store.import_playlist(original,'https://example.test/list')
        for row in self.store.catalog()['items']: self.store.add_favorite(row['id'])
        ids=[f['id'] for f in self.store.favorites()]
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(playlist('fresh'))):
            self.store.refresh_source()
        self.assertEqual([f['id'] for f in self.store.favorites()],ids)
        self.assertTrue(all(f['available'] for f in self.store.favorites()))

    def test_refresh_protects_remembered_favorites_even_if_current_catalog_is_broken(self):
        self.store.import_playlist(playlist(),'https://example.test/list')
        for row in self.store.catalog()['items']: self.store.add_favorite(row['id'])
        self.store=Store(self.directory.name)
        with self.store.connect() as db: db.execute('DELETE FROM channels')
        vod='#EXTM3U\n#EXTINF:-1 group-title="Films",Film\nhttps://example.test/vod\n'
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(vod)):
            with self.assertRaises(ValueError): self.store.refresh_source()
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(playlist('recovered'))):
            self.store.refresh_source()
        self.assertTrue(all(f['available'] for f in self.store.favorites()))

    def test_xtream_special_characters_and_server_paths(self):
        for base in ('https://example.test:8443/portal/', 'https://example.test:8443/portal/get.php',
                     'https://example.test:8443/portal/player_api.php'):
            parsed = urlsplit(xtream_playlist_url(base, 'user+&é', ' pass?#&+ '))
            self.assertEqual(parsed.path, '/portal/get.php')
            self.assertEqual(parse_qs(parsed.query), {'username':['user+&é'], 'password':[' pass?#&+ '],
                                                     'type':['m3u_plus'], 'output':['ts']})

    def test_xtream_rejects_invalid_input_without_exposing_secrets(self):
        for base in ('file:///etc/passwd', 'https://user:secret@example.test',
                     'https://example.test?password=secret', 'https://example.test:bad', 'https://[bad'):
            with self.assertRaises(ValueError) as error:
                xtream_playlist_url(base, 'user', 'secret')
            self.assertNotIn('secret', str(error.exception))
        for values in (('https://example.test','','secret'),('https://example.test','user',''),
                       ('https://example.test','user',None)):
            with self.assertRaises(ValueError):
                xtream_playlist_url(*values)

    def test_favorites_remain_writable_during_background_import(self):
        self.store.import_playlist(playlist())
        ids = [row['id'] for row in self.store.catalog()['items']]
        for channel_id in ids:
            self.store.add_favorite(channel_id)
        staging_ready, proceed = threading.Event(), threading.Event()
        errors = []
        def slow_playlist():
            # Pause after the first batch was inserted, as a large parser would.
            for i in range(1000):
                yield f'#EXTINF:-1,Nieuw {i}\n'
                yield f'https://example.test/{i}\n'
            staging_ready.set()
            if not proceed.wait(10):
                raise RuntimeError('Test timeout')
            yield from playlist('fresh').splitlines(keepends=True)
        def import_list():
            try:
                self.store.import_playlist(slow_playlist(),'https://example.test/source')
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=import_list)
        thread.start()
        try:
            self.assertTrue(staging_ready.wait(5))
            self.store.reorder(ids[::-1])
            self.store.rename(ids[0],'Nieuwe naam')
            self.assertEqual(self.store.catalog()['total'],2, 'Oude catalogus blijft tijdens import actief')
            self.assertEqual([f['id'] for f in self.store.favorites()],ids[::-1])
        finally:
            proceed.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors,[])
        self.assertEqual(self.store.catalog()['total'],1002)
        self.assertEqual([f['id'] for f in self.store.favorites()],ids[::-1])
        self.assertEqual(self.store.favorites()[1]['label'],'Nieuwe naam')

    def test_logo_backfill_preserves_current_catalog_and_favorite_order(self):
        self.store.import_playlist(playlist(),'https://example.test/list')
        ids=[row['id'] for row in self.store.catalog()['items']]
        for channel_id in ids: self.store.add_favorite(channel_id)
        self.store.reorder(ids[::-1]); self.store.rename(ids[0],'Eigen naam')
        text=playlist().replace('tvg-id="one"','tvg-id="one" tvg-logo="https://example.test/npo1.png"')
        with patch('mijntv.store.fetch_playlist',return_value=io.StringIO(text)):
            self.assertEqual(self.store.backfill_favorite_logos(),1)
        self.assertEqual(self.store.catalog()['total'],2)
        self.assertEqual([f['id'] for f in self.store.favorites()],ids[::-1])
        self.assertEqual(self.store.favorites()[1]['label'],'Eigen naam')
        self.assertEqual(self.store.channel_logo(ids[0]),'https://example.test/npo1.png')
        self.assertIn('/api/logos/',self.store.favorites()[1]['logo'])

    def test_startup_recovers_abandoned_imports_without_losing_favorites(self):
        self.store.import_playlist(playlist())
        channel = self.store.catalog()['items'][0]['id']
        self.store.add_favorite(channel, 'Bewaren')
        with self.store.connect() as db:
            db.execute('CREATE TABLE channels_import_' + 'a'*32 + ' (id TEXT)')
            db.execute('CREATE TABLE channels_previous_' + 'b'*32 + ' (id TEXT)')
            db.execute('CREATE TABLE unrelated_backup (id TEXT)')
        self.assertEqual(self.store.cleanup_imports(), 2)
        self.assertEqual(self.store.cleanup_imports(), 0)
        self.assertEqual(self.store.catalog()['total'], 2)
        self.assertEqual(self.store.favorites()[0]['label'], 'Bewaren')
        with self.store.connect() as db:
            self.assertIsNotNone(db.execute("SELECT name FROM sqlite_master WHERE name='unrelated_backup'").fetchone())


if __name__ == '__main__':
    unittest.main()
