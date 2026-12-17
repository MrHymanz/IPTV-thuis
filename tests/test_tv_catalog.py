"""Catalogue reuse must preserve current permissions and bounded navigation."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import unittest
from unittest.mock import Mock

from test_tv_vod import VODFixture
from mijntv.tv_catalog import TVCatalogCache


class TVCatalogTests(VODFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cache = TVCatalogCache(self.services)

    def test_adjacent_tv_pages_reuse_one_backend_chunk(self):
        self.vod.catalog = Mock(wraps=self.vod.catalog)
        first = self.cache.catalog('movie')
        second = self.cache.catalog('movie', offset=7)
        back = self.cache.catalog('movie')
        self.assertEqual(self.vod.catalog.call_count, 1)
        self.assertEqual(len(first['items']), 7)
        self.assertFalse({i['id'] for i in first['items']} & {i['id'] for i in second['items']})
        self.assertEqual(first, back)
        first['featured'].clear()
        self.assertTrue(self.cache.catalog('movie')['featured'])

    def test_tv_page_spanning_backend_boundary_is_filled(self):
        self.movies[:] = [dict(self.movies[0], stream_id=i, name=f'Film {i:03} (2001)') for i in range(1,131)]
        with self.store.connect() as db:
            db.execute("DELETE FROM vod_meta WHERE kind='movie'")
        expected = self.vod.catalog('movie', offset=56)['items'][:7]
        self.vod.catalog = Mock(wraps=self.vod.catalog)
        result = self.cache.catalog('movie', offset=56)
        self.assertEqual([i['id'] for i in result['items']], [i['id'] for i in expected])
        self.assertEqual(self.vod.catalog.call_count, 2)
        self.cache.catalog('movie', offset=57)
        self.assertEqual(self.vod.catalog.call_count, 2)
        grid = self.cache.catalog('movie', offset=56, limit=21)
        self.assertEqual(len(grid['items']),21)
        self.assertEqual(len({i['id'] for i in grid['items']}),21)
        self.assertEqual(self.vod.catalog.call_count,2)

    def test_admin_group_change_invalidates_cached_titles(self):
        self.assertTrue(self.cache.catalog('movie')['items'])
        signature = self.vod.configuration()[2]
        self.store.set_setting('mobile_vod_selection:'+signature,json.dumps({'movie':[], 'series':['1']}))
        self.vod.start_sync = Mock()
        result = self.cache.catalog('movie')
        self.assertEqual(result['items'], [])
        self.assertEqual(result['total'], 0)

    def test_provider_change_cannot_reuse_old_catalogue(self):
        first = self.cache.catalog('movie')
        self.store.set_setting('source','https://provider.test/get.php?username=new&password=example')
        second = self.cache.catalog('movie')
        self.assertNotEqual(first['signature'], second['signature'])

    def test_concurrent_prefetch_and_navigation_share_one_lookup(self):
        ready,release = threading.Event(),threading.Event()
        result = self.vod.catalog('movie')
        def load(*args,**kwargs):
            ready.set();release.wait(2)
            return result
        self.vod.catalog = Mock(side_effect=load)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.cache.catalog, 'movie')
            self.assertTrue(ready.wait(1))
            second = pool.submit(self.cache.catalog, 'movie', offset=7)
            release.set()
            self.assertEqual(len(first.result()['items']), 7)
            self.assertEqual(len(second.result()['items']), 7)
        self.vod.catalog.assert_called_once()

    def test_manual_refresh_and_metadata_updates_invalidate_chunks(self):
        self.vod.catalog = Mock(wraps=self.vod.catalog)
        self.cache.catalog('movie')
        self.cache.clear()
        self.cache.catalog('movie')
        self.assertEqual(self.vod.catalog.call_count, 2)
        with self.store.connect() as db:
            db.execute("UPDATE vod_meta SET updated=updated+1 WHERE kind='movie'")
        self.cache.catalog('movie')
        self.assertEqual(self.vod.catalog.call_count, 3)

    def test_shared_library_is_short_lived_and_permissions_invalidate_it(self):
        self.library.snapshot = Mock(wraps=self.library.snapshot)
        self.cache.snapshot();self.cache.snapshot()
        self.library.snapshot.assert_called_once()
        signature = self.vod.configuration()[2]
        self.store.set_setting('mobile_vod_selection:'+signature, json.dumps({'movie':[], 'series':[]}))
        self.cache.snapshot()
        self.assertEqual(self.library.snapshot.call_count, 2)

    def test_prefetched_tab_matches_explicit_empty_ui_filters(self):
        self.vod.catalog=Mock(wraps=self.vod.catalog)
        self.cache.catalog('series')
        self.cache.catalog('series',genre='',year='',min_rating='',length='')
        self.vod.catalog.assert_called_once()
