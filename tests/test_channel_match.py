import io
import tempfile
import unittest
from unittest.mock import patch
from mijntv.store import Store
from mijntv.backup import BackupAccount
from mijntv.channel_match import ziggo_number, compatible


def playlist():
    return '''#EXTM3U
#EXTINF:-1 tvg-id="ziggosport.nl" group-title="4K",NL| ZIGGO SPORT 4K
http://example.test/one
#EXTINF:-1 tvg-id="ziggosport.nl" group-title="Canal RAW",PLAY+| ZIGGO SPORT 6 ᴿᴬᵂ
http://example.test/six
#EXTINF:-1 tvg-id="ziggosportgolf.nl" group-title="Sports",NL| ZIGGO SPORT 6 FHD
http://example.test/six-correct-epg
#EXTINF:-1 tvg-id="ziggosportracing.nl" group-title="4K",NL| ZIGGO SPORT 4 ULTRA 4K
http://example.test/four
#EXTINF:-1 tvg-id="ziggosportdocu.nl" group-title="8K",NL| ZIGGO SPORT 3 UHD 8K
http://example.test/three
'''


class NumberedChannelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name);self.store.import_playlist(playlist())
        self.ids={c['name']:c['id'] for c in self.store.catalog()['items']}

    def test_renamed_manual_input_is_not_lost_but_conflicting_numbers_are_rejected(self):
        favorite={'id':'manual','label':'ZIGGO SPORT 1','name':'My stream'}
        self.assertTrue(compatible(favorite,{'id':'manual','name':'My stream'}))
        self.assertFalse(compatible(favorite,{'id':'automatic','name':'Unknown'}))
        self.assertFalse(compatible(favorite,{'id':'manual','name':'ZIGGO SPORT 6'}))

    def test_quality_markers_are_not_channel_numbers(self):
        self.assertEqual(ziggo_number('NL| ZIGGO SPORT 4K'),1)
        self.assertEqual(ziggo_number('PLAY+| ZIGGO SPORT 6 ᴿᴬᵂ'),6)
        self.assertEqual(ziggo_number('NL| ZIGGO SPORT 4 ULTRA 4K'),4)
        self.assertIsNone(ziggo_number('NL| ZIGGO SPORT FHD ²'))
        self.assertIsNone(ziggo_number('ESPN 4 HD'))

    def test_same_epg_does_not_merge_different_numbered_favorites(self):
        self.store.add_favorite(self.ids['NL| ZIGGO SPORT 4K'],'ZIGGO SPORT 1')
        self.store.add_favorite(self.ids['PLAY+| ZIGGO SPORT 6 ᴿᴬᵂ'],'ZIGGO SPORT 6')
        favorites=self.store.favorites(True)
        self.assertEqual(len(favorites),2)
        self.assertTrue(all(ziggo_number(s['name'])==1 for s in favorites[0]['sources']))
        self.assertTrue(all(ziggo_number(s['name'])==6 for s in favorites[1]['sources']))
        self.store.import_playlist(playlist())
        self.assertEqual(len(self.store.favorites()),2)

    def test_stale_saved_source_and_pin_cannot_override_channel_number(self):
        one=self.ids['NL| ZIGGO SPORT 4K'];six=self.ids['PLAY+| ZIGGO SPORT 6 ᴿᴬᵂ']
        self.store.add_favorite(one,'ZIGGO SPORT 1')
        with self.store.connect() as db:
            db.execute('INSERT INTO favorite_backups VALUES (?,?)',(one,six))
            db.execute('INSERT INTO favorite_source VALUES (?,?)',(one,six))
        for refresh in (False,True):
            if refresh:self.store.import_playlist(playlist())
            self.assertNotIn(six,[s['id'] for s in self.store.favorites(True)[0]['sources']])

    def test_wrong_provider_epg_still_routes_six_sources_to_six(self):
        self.store.add_favorite(self.ids['NL| ZIGGO SPORT 4K'],'ZIGGO SPORT 1')
        self.store.add_favorite(self.ids['NL| ZIGGO SPORT 6 FHD'],'ZIGGO SPORT 6')
        six=self.store.favorites(True)[1]
        self.assertIn(self.ids['PLAY+| ZIGGO SPORT 6 ᴿᴬᵂ'],[s['id'] for s in six['sources']])

    def test_missing_canonical_uses_favorite_number_and_indexed_legacy_pool(self):
        with self.store.connect() as db:
            db.execute('INSERT INTO favorites VALUES (?,?,?)',('missing','ZIGGO SPORT 3',0))
            db.execute('INSERT INTO favorite_epg VALUES (?,?)',('missing','ziggosportracing.nl'))
        sources=self.store.favorites(True)[0]['sources']
        self.assertEqual([s['name'] for s in sources],['NL| ZIGGO SPORT 3 UHD 8K'])
        text='''#EXTM3U
#EXTINF:-1 tvg-id="ziggosportracing.nl" group-title="NL| TV",NL: ZIGGO SPORT 4 RAW
http://backup.test/four
#EXTINF:-1 tvg-id="ziggosport.nl" group-title="NL| TV",NL: ZIGGO SPORT 3 RAW
http://backup.test/three
'''
        self.store.set_setting('source','https://primary.test/get.php?username=one&password=private')
        with patch('mijntv.backup.live_playlist',return_value=io.StringIO(text)):
            BackupAccount(self.store).save('https://backup.test/get.php?username=two&password=private')
        sources=self.store.favorites(True)[0]['sources']
        self.assertEqual([s['name'] for s in sources if s['account']=='backup'],['NL: ZIGGO SPORT 3 RAW'])
