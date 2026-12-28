import json
import tempfile
import unittest
from unittest.mock import patch

from mijntv.catchup import Catchup, ProviderRequestError
from mijntv.store import Store
from mijntv.vod import VOD, duration

SOURCE = 'https://provider.test/panel/get.php?username=viewer%26name&password=secret%2Bpass'


class VODTests(unittest.TestCase):
    def test_cached_identity_metadata_does_not_wait_for_a_background_writer(self):
        self.movie_info['info']['imdb_id']='tt1234567'
        self.catalog()
        self.vod._detail('movie','7')
        connect=self.store.connect
        with connect() as writer:
            writer.execute('BEGIN IMMEDIATE')
            with patch.object(self.store,'connect',side_effect=lambda timeout=30:connect(timeout=0)), \
                    patch.object(self.vod.discovery,'invalidate') as invalidate:
                result=self.vod._detail('movie','7')
                self.assertEqual(result['imdb_id'],'tt1234567')
                invalidate.assert_not_called()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(self.directory.name)
        self.store.set_setting('source', SOURCE)
        self.provider = Catchup(self.store)
        self.vod = VOD(self.store, self.provider)
        self.addCleanup(self.vod.close)
        self.movies = [{'stream_id': 7, 'name': 'Een film', 'category_id': '1',
                        'stream_icon': 'https://private-cover.test/secret+pass.jpg',
                        'container_extension': 'mkv', 'rating': '8.1',
                        'direct_source': 'https://private-stream.test/secret+pass'}]
        self.series = [{'series_id': 7, 'name': 'Een serie', 'category_id': '1',
                        'cover': 'https://private-cover.test/series.jpg', 'releaseDate': '2026-01-01'}]
        self.movie_info = {'info': {'plot': '<p>Een verhaal.</p>', 'duration': '01:48:00', 'genre': 'Drama'},
                           'movie_data': {'container_extension': 'mkv', 'direct_source': 'https://private.test/secret'}}
        self.series_info = {'info': {'plot': 'Een serieverhaal.'}, 'episodes': {
            '2': [{'id': '202', 'episode_num': 1, 'season': 2, 'title': 'Terugkeer', 'container_extension': 'mp4',
                   'info': {'duration_secs': 2400, 'movie_image': 'https://private.test/episode.jpg'}}],
            '1': [{'id': '101', 'episode_num': 2, 'season': 1, 'title': 'Vervolg', 'container_extension': 'mkv'},
                  {'id': '100', 'episode_num': 1, 'season': 1, 'title': 'Begin', 'info': {'duration': '00:42:00'},
                   'direct_source': 'https://private.test/secret'}]}}
        self.calls = []
        self.patcher = patch.object(self.provider, 'request', side_effect=self.request)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def request(self, configuration, action, **params):
        self.calls.append((action, params))
        return {'get_vod_categories': [{'category_id': '1', 'category_name': 'HBO Films'}],
                'get_series_categories': [{'category_id': '1', 'category_name': 'HBO Series'}],
                'get_vod_streams': self.movies, 'get_series': self.series,
                'get_vod_info': self.movie_info, 'get_series_info': self.series_info}[action]

    def catalog(self, kind='movie', **kwargs):
        return self.vod.catalog(kind, **kwargs)

    def test_artwork_warming_uses_cached_allowed_titles_and_prioritizes_both_carousels(self):
        self.movies.append(dict(self.movies[0], stream_id=8, category_id='hidden', name='Hidden'))
        self.catalog()
        self.catalog('series')
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2],
                               json.dumps({'movie': ['1'], 'series': ['1']}))
        self.calls.clear()
        with patch.object(self.vod, 'start_sync'):
            tasks = list(self.vod.artwork_candidates())
        self.assertFalse(self.calls)
        self.assertEqual({(task[1], task[2]) for task in tasks}, {('movie', '7'), ('series', '7')})
        self.assertEqual([task[4] for task in tasks[:4]], [0, 0, 0, 0])
        self.assertEqual({task[3] for task in tasks}, {'poster', 'backdrop'})

    def test_home_resume_validates_profile_visibility_and_uses_canonical_titles(self):
        self.catalog()
        signature = self.vod.configuration()[2][:16]
        data = {'signature':signature, 'items':[{'kind':'movie', 'id':'7', 'title':'Untrusted', 'position':120, 'duration':3600}]}
        self.calls.clear()
        result = self.vod.resume_items(data)
        self.assertEqual(result[0]['title'], 'Een film')
        self.assertEqual(result[0]['position'], 120)
        self.assertNotIn('private-cover.test', json.dumps(result))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.vod.resume_items(dict(data, signature='old-profile')), [])
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2], json.dumps({'movie':[], 'series':[]}))
        self.assertEqual(self.vod.resume_items(data), [])

    def test_home_resume_rejects_completed_movies_and_wrong_series_episode(self):
        self.catalog(); self.catalog('series'); self.vod.detail('series', '7')
        signature = self.vod.configuration()[2][:16]
        self.assertEqual(self.vod.resume_items({'signature':signature, 'items':[
            {'kind':'movie', 'id':'7', 'position':3599, 'duration':3600}]}), [])
        result = self.vod.resume_items({'signature':signature, 'items':[
            {'kind':'series', 'id':'7', 'position':120, 'episode':{'id':'100'}}]})
        self.assertEqual(result[0]['episode']['title'], 'Begin')
        with self.store.connect() as db:
            db.execute("UPDATE vod_items SET category='8' WHERE kind='episode' AND id='100'")
        self.assertEqual(self.vod.resume_items({'signature':signature, 'items':[
            {'kind':'series', 'id':'7', 'position':120, 'episode':{'id':'100'}}]}), [])

    def test_warming_is_limited_to_featured_and_first_page_posters(self):
        self.movies = [dict(self.movies[0], stream_id=i+1, name='Film '+str(i)) for i in range(200)]
        self.catalog()
        with patch.object(self.vod, 'start_sync'):
            tasks = list(self.vod.artwork_candidates())
        posters = {task[2] for task in tasks if task[1]=='movie' and task[3]=='poster'}
        backgrounds = {task[2] for task in tasks if task[1]=='movie' and task[3]=='backdrop'}
        self.assertLessEqual(len(posters), 68)
        self.assertLessEqual(len(backgrounds), 8)

    def test_shared_tmdb_identity_groups_country_suffix_and_quality_labels(self):
        self.series = [dict(self.series[0], series_id=10, name='EN - South Park (1997) (US)', year='1997', tmdb_id='2190'),
                       dict(self.series[0], series_id=11, name='NL - SOUTH PARK', year='1997', tmdb_id='2190'),
                       dict(self.series[0], series_id=12, name='EN - South Park 4K (1997)', year='1997', tmdb_id='2190')]
        result = self.catalog('series')
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['variants_count'], 3)
        self.assertEqual(len(result['featured']), 1)
        self.assertEqual(len(self.vod.variants('series', '10')), 3)

    def test_conflicting_known_title_ids_are_not_merged_by_name_and_year(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='Example (2001)', year='2001', tmdb_id='11'),
                       dict(self.movies[0], stream_id=2, name='Example (2001)', year='2001', tmdb_id='12')]
        self.assertEqual(self.catalog()['total'], 2)

    def test_series_union_preserves_episode_identity_and_alt_sources(self):
        self.series = [dict(self.series[0], series_id=10, name='NL - Example (2001)', year='2001', tmdb_id='11'),
                       dict(self.series[0], series_id=11, name='EN - Example 4K (2001)', year='2001', tmdb_id='11')]
        self.catalog('series')
        def info(configuration, action, **params):
            if action != 'get_series_info':
                return self.request(configuration, action, **params)
            if params['series_id'] == '10':
                episodes = {'1':[{'id':'100','season':1,'episode_num':1,'title':'Pilot'}]}
            else:
                episodes = {'1':[{'id':'200','season':1,'episode_num':1,'title':'Pilot'}],
                            '2':[{'id':'201','season':2,'episode_num':1,'title':'Return'}]}
            return {'info':{'tmdb_id':'11'}, 'episodes':episodes}
        self.provider.request.side_effect = info
        result = self.vod.detail('series', '10')
        self.assertEqual([(e['season'],e['number']) for e in result['episodes']], [(1,1),(2,1)])
        self.assertEqual(result['episodes'][0]['source_ids'], ['100','200'])
        self.assertEqual(result['episodes'][1]['source_ids'], ['201'])
        self.assertNotIn('secret', json.dumps(result))
        signature = self.vod.configuration()[2][:16]
        self.vod.source_result('episode', '100', False)
        alternative = self.vod.playback('episode', '100', signature)
        self.assertEqual(alternative['source_id'], '200')
        self.assertTrue(alternative['url'].endswith('/200.mp4'))
        self.assertNotIn('201', self.vod.source_ids('episode', '100'))

    def test_e00_goes_to_specials_and_does_not_invent_regular_season(self):
        self.catalog('series')
        self.series_info['episodes']['25'] = [{'id':'2500','season':25,'episode_num':0,'title':'S25E00'}]
        detail = self.vod.detail('series', '7')
        self.assertNotIn(25, {e['season'] for e in detail['episodes']})
        special = next(e for e in detail['episodes'] if e['id']=='2500')
        self.assertEqual(special['season'], 0)
        self.assertEqual(special['source_season'], 25)
        self.assertIn('Specials', detail['notice'])
        # Raw provider coordinates remain available for playback/backup matching.
        playback = self.vod.playback('episode', '2500', self.vod.configuration()[2][:16])
        self.assertTrue(playback['url'].endswith('/2500.mp4'))

    def test_playback_uses_working_source_and_never_escapes_admin_selection(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='NL - Example (2001)', year='2001'),
                       dict(self.movies[0], stream_id=2, name='EN - Example 4K (2001)', year='2001')]
        signature = self.catalog()['signature']
        self.vod.source_result('movie', '1', False)
        self.assertEqual(self.vod.playback('movie','1',signature)['source_id'], '2')
        self.vod.source_result('movie', '2', True)
        self.assertEqual(self.vod.playback('movie','1',signature)['source_id'], '2')
        with self.assertRaisesRegex(ValueError, 'Geen andere bron'):
            self.vod.playback('movie','1',signature,excluded=['1','2'])
        with self.store.connect() as db:
            db.execute("UPDATE vod_items SET category='2' WHERE id='2' AND kind='movie'")
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2],json.dumps({'movie':['1'],'series':[]}))
        self.assertEqual(self.vod.playback('movie','1',signature)['source_id'], '1')

    def test_smart_search_groups_quality_versions_but_keeps_remakes_separate(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='NL - Amélie 4K (2001)', year='2001'),
                       dict(self.movies[0], stream_id=2, name='EN | Amelie HD (2001)', year='2001'),
                       dict(self.movies[0], stream_id=3, name='Amelie (2020)', year='2020')]
        result = self.catalog(query='amelie')
        self.assertEqual(result['total'], 2)
        self.assertEqual(self.catalog(query='NL - AMELIE 4K')['total'], 2)
        self.assertEqual(self.catalog(query='amelie 2001')['total'], 1)
        self.assertEqual(self.catalog(query='2001 amelie')['total'], 1)
        versions = next(item for item in result['items'] if item['year']=='2001')
        self.assertEqual(versions['variants_count'], 2)
        self.assertEqual(versions['id'], '2')
        self.assertEqual(versions['display_title'], 'Amelie')
        variants = self.vod.variants('movie', versions['id'])
        self.assertEqual({item['id'] for item in variants}, {'1', '2'})
        self.assertNotIn('private-cover.test', json.dumps(variants))

    def test_unknown_dates_do_not_merge_unrelated_same_name_titles(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='A film HD'),
                       dict(self.movies[0], stream_id=2, name='A film 4K')]
        self.assertEqual(self.catalog()['total'], 2)

    def test_placeholder_identity_values_do_not_merge_unrelated_titles(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='First title', tmdb_id='0', imdb_id='0'),
                       dict(self.movies[0], stream_id=2, name='Second title', tmdb_id='0', imdb_id='0')]
        self.assertEqual(self.catalog()['total'], 2)

    def test_combined_filters_and_grouped_pagination_use_only_known_metadata(self):
        self.movies = [dict(self.movies[0], stream_id=i+1, name='Film '+str(i)+' (2001)', year='2001',
                            genre='Drama, Thriller', duration_secs=6000, rating='8,2') for i in range(65)]
        self.movies.append(dict(self.movies[0], stream_id=100, name='Other (2020)', year='2020', genre='Comedy', rating='5'))
        result = self.catalog(genre='drama', year='2001', min_rating='8', length='medium')
        self.assertEqual(result['total'], 65)
        self.assertEqual(len(result['items']), 60)
        page = self.catalog(genre='Drama', year='2001', min_rating='8', length='medium', offset=60)
        self.assertEqual(len(page['items']), 5)
        self.assertFalse({item['id'] for item in result['items']} & {item['id'] for item in page['items']})
        self.assertIn('Comedy', result['filter_options']['genres'])
        self.assertEqual(result['filter_options']['years'], ['2020', '2001'])
        self.assertEqual(result['featured'], [])
        self.assertEqual(self.catalog(length='short')['total'], 0)
        self.assertEqual(self.catalog(min_rating='9')['total'], 0)

    def test_filters_use_cached_details_without_new_provider_requests(self):
        self.catalog()
        self.movie_info['info'].update(genre='Drama', rating='8.8', releasedate='1990-01-01', duration_secs=7200)
        self.vod.detail('movie', '7')
        self.calls.clear()
        result = self.catalog(genre='Drama', year='1990', length='medium', min_rating='8')
        self.assertEqual(result['total'], 1)
        self.assertEqual(self.calls, [])

    def test_series_length_filter_uses_episode_length(self):
        self.catalog('series');self.vod.detail('series', '7')
        self.assertEqual(self.catalog('series', length='medium')['total'], 1)
        self.assertEqual(self.catalog('series', length='short')['total'], 0)
        self.assertEqual(self.catalog('series', length='long')['total'], 0)

    def test_variant_sources_obey_explicit_and_admin_category_filters(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='A film HD (2000)', year='2000', category_id='1'),
                       dict(self.movies[0], stream_id=2, name='A film 4K (2000)', year='2000', category_id='2')]
        self.catalog()
        self.assertEqual(len(self.vod.variants('movie', '1')), 2)
        self.assertEqual(len(self.vod.variants('movie', '1', category='1')), 1)
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2],json.dumps({'movie':['1'],'series':[]}))
        self.assertEqual(len(self.vod.variants('movie', '1')), 1)
        self.assertEqual(self.catalog()['total'], 1)

    def test_invalid_discovery_filters_are_rejected(self):
        for kwargs in ({'year':'not-a-year'}, {'min_rating':'11'}, {'length':'unknown'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.catalog(**kwargs)

    def test_same_category_and_title_ids_stay_separate_for_films_and_series(self):
        movies, series = self.catalog(), self.catalog('series')
        self.assertEqual(movies['categories'], [{'id': '1', 'name': 'HBO Films'}])
        self.assertEqual(series['categories'], [{'id': '1', 'name': 'HBO Series'}])
        self.assertEqual(movies['items'][0]['title'], 'Een film')
        self.assertEqual(series['items'][0]['title'], 'Een serie')
        self.assertEqual(self.catalog(category='not-present')['total'], 0)
        self.assertEqual(self.catalog(query='FILM')['total'], 1)
        self.assertEqual(len(self.calls), 4)

    def test_catalog_and_details_only_expose_local_cover_urls(self):
        result = self.catalog()
        self.assertTrue(result['items'][0]['cover'].startswith('/api/mobile/vod/cover?'))
        detail = self.vod.detail('movie', '7')
        self.assertEqual(detail['duration'], 6480)
        self.assertEqual(detail['description'], 'Een verhaal.')
        public = json.dumps([result, detail])
        for secret in ('private-cover.test', 'private-stream.test', 'secret', 'direct_source', 'viewer'):
            self.assertNotIn(secret, public)
        self.assertEqual(self.vod.cover_url('movie', '7'), self.movies[0]['stream_icon'])
        self.vod.detail('movie', '7')
        self.assertEqual(len(self.calls), 3)

    def test_series_seasons_are_sorted_and_episode_urls_are_assembled_on_server(self):
        result = self.catalog('series')
        detail = self.vod.detail('series', '7')
        self.assertEqual([(e['season'], e['number']) for e in detail['episodes']], [(1, 1), (1, 2), (2, 1)])
        public = json.dumps(detail)
        self.assertNotIn('direct_source', public)
        self.assertNotIn('private.test', public)
        playback = self.vod.playback('episode', '100', result['signature'])
        self.assertEqual(playback['url'], 'https://provider.test/panel/series/viewer%26name/secret%2Bpass/100.mp4')
        self.assertEqual(playback['duration'], 2520)
        self.assertEqual(playback['label'], 'Een serie')
        with self.assertRaises(ValueError):
            self.vod.playback('episode', '999', result['signature'])
        with self.assertRaises(ValueError):
            self.vod.playback('series', '7', result['signature'])

    def test_movie_playback_preserves_actual_container_and_ignores_direct_source(self):
        result = self.catalog()
        item = self.vod.playback('movie', '7', result['signature'])
        self.assertEqual(item['url'], 'https://provider.test/panel/movie/viewer%26name/secret%2Bpass/7.mkv')
        self.assertEqual(item['duration'], 6480)

    def test_source_change_never_reuses_old_ids_covers_or_details(self):
        result = self.catalog()
        self.vod.detail('movie', '7')
        self.store.set_setting('source', SOURCE.replace('secret%2Bpass', 'new-pass'))
        with self.assertRaisesRegex(ValueError, 'gewijzigd'):
            self.vod.playback('movie', '7', result['signature'])
        with self.assertRaises(ValueError):
            self.vod.cover_url('movie', '7')
        with self.assertRaises(ValueError):
            self.vod.detail('movie', '7')

    def test_changed_configuration_during_fetch_does_not_publish_old_metadata(self):
        def changed(configuration, action, **params):
            result = self.request(configuration, action, **params)
            self.store.set_setting('source', SOURCE.replace('secret%2Bpass', 'new-pass'))
            return result
        self.provider.request.side_effect = changed
        with self.assertRaisesRegex(ValueError, 'gewijzigd'):
            self.catalog()
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM vod_items').fetchone()[0], 0)

    def test_failed_refresh_retains_cached_catalog_and_backs_off(self):
        self.catalog()
        with self.store.connect() as db:
            db.execute('UPDATE vod_meta SET updated=0')
        self.provider.request.side_effect = ValueError('Provider niet bereikbaar.')
        result = self.catalog()
        self.assertEqual(result['items'][0]['title'], 'Een film')
        self.assertIn('eerder', result['notice'])
        before = len(self.provider.request.call_args_list)
        self.catalog()
        self.assertEqual(len(self.provider.request.call_args_list), before)

    def test_empty_catalog_is_valid_but_broken_catalog_does_not_erase_cache(self):
        self.movies = []
        self.assertEqual(self.catalog()['total'], 0)
        with self.store.connect() as db:
            db.execute('UPDATE vod_meta SET updated=0')
        self.movies = [{'invalid': True}]
        self.assertIn('eerder', self.catalog()['notice'])

    def test_pagination_search_and_category_filter_work_on_large_catalog(self):
        self.movies = [dict(self.movies[0], stream_id=i, name=f'Film {i:04}', category_id=str(i % 2)) for i in range(135)]
        first, second = self.catalog(), self.catalog(offset=60)
        self.assertEqual(first['total'], 135)
        self.assertEqual(len(first['items']), 60)
        self.assertFalse({i['id'] for i in first['items']} & {i['id'] for i in second['items']})
        self.assertEqual(self.catalog(category='1')['total'], 67)
        self.assertEqual(self.catalog(query='0134')['items'][0]['title'], 'Film 0134')

    def test_missing_xtream_and_invalid_ids_have_clear_errors(self):
        with self.assertRaises(ValueError):
            self.vod.catalog('live')
        self.catalog()
        for key in ('../x', True, '-1', 'https://example.test'):
            with self.assertRaises(ValueError):
                self.vod.detail('movie', key)
        self.store.set_setting('source', 'https://provider.test/playlist.m3u')
        with self.assertRaisesRegex(ValueError, 'Xtream'):
            self.catalog()

    def test_details_failure_retains_previous_details(self):
        self.catalog()
        self.vod.detail('movie', '7')
        with self.store.connect() as db:
            db.execute('UPDATE vod_details SET updated=0')
        self.provider.request.side_effect = ValueError('Provider niet bereikbaar.')
        detail = self.vod.detail('movie', '7')
        self.assertEqual(detail['description'], 'Een verhaal.')
        self.assertIn('eerder', detail['notice'])

    def test_bad_covers_and_extensions_are_not_used_as_urls_or_manifest_lines(self):
        self.movies[0].update(stream_icon='javascript:alert(1)', container_extension="mp4\nfile '/etc/passwd'")
        self.catalog()
        self.assertEqual(self.vod.cover_url('movie', '7'), '')
        self.movie_info['movie_data']['container_extension'] = '../bad'
        signature = self.catalog()['signature']
        self.assertTrue(self.vod.playback('movie', '7', signature)['url'].endswith('/7.mp4'))
        self.assertEqual(duration({'duration': 'broken'}), 0)
        self.assertEqual(duration({'duration_secs': 'nan'}), 0)
        self.assertEqual(duration({'duration': '42:00'}), 2520)

    def test_large_or_slow_full_catalog_falls_back_to_individual_categories(self):
        self.movies.append(dict(self.movies[0], stream_id=8, name='Andere film', category_id='2'))
        def response(configuration, action, **params):
            if action == 'get_vod_categories':
                return [{'category_id': '1', 'category_name': 'HBO'}, {'category_id': '2', 'category_name': 'Netflix'}]
            if action == 'get_vod_streams':
                if not params.get('category_id'):
                    raise ProviderRequestError('too_large', 'De providerlijst is te groot.')
                return [i for i in self.movies if i['category_id'] == params['category_id']]
            return self.request(configuration, action, **params)
        self.provider.request.side_effect = response
        initial = self.catalog()
        self.assertTrue(initial['requires_category'])
        self.assertEqual(len(initial['categories']), 2)
        self.assertEqual(initial['items'], [])
        calls = self.provider.request.call_count
        self.assertTrue(self.catalog()['requires_category'])
        self.assertEqual(self.provider.request.call_count, calls)
        first = self.catalog(category='1')
        self.assertFalse(first['requires_category'])
        self.assertEqual([i['title'] for i in first['items']], ['Een film'])
        self.provider.request.assert_called_with(self.vod.configuration(), 'get_vod_streams', category_id='1')
        second = self.catalog(category='2')
        self.assertEqual([i['title'] for i in second['items']], ['Andere film'])
        calls = self.provider.request.call_count
        self.assertEqual(self.catalog(category='1')['total'], 1)
        self.assertEqual(self.provider.request.call_count, calls)
        self.assertEqual(self.catalog('series')['items'][0]['title'], 'Een serie')

    def test_category_failure_is_reported_without_creating_a_successful_empty_cache(self):
        def response(configuration, action, **params):
            if action == 'get_vod_streams':
                raise ProviderRequestError('timeout', 'De provider reageerde niet binnen twintig seconden.')
            return self.request(configuration, action, **params)
        self.provider.request.side_effect = response
        self.assertTrue(self.catalog()['requires_category'])
        with self.assertRaisesRegex(ValueError, 'twintig seconden'):
            self.catalog(category='1')
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM vod_meta WHERE kind='movie:category:1'").fetchone())

    def test_category_fetch_does_not_accept_unrelated_provider_items(self):
        self.movies.append(dict(self.movies[0], stream_id=8, name='Andere film', category_id='2'))
        result = self.catalog(category='1')
        self.assertEqual([i['id'] for i in result['items']], ['7'])

    def test_provider_rating_order_and_actual_imdb_ranks_are_distinct(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='A film', rating='8,8', imdb_id='tt0000001'),
                       dict(self.movies[0], stream_id=2, name='Z film', rating='9.9', imdb_id='tt0000002'),
                       dict(self.movies[0], stream_id=3, name='Other film', rating='10')]
        self.catalog()
        self.assertEqual([i['id'] for i in self.vod.catalog('movie', sort='rating')['items']], ['3', '2', '1'])
        self.vod.chart.save([{'id': 'tt0000001', 'rank': 1}, {'id': 'tt0000002', 'rank': 2}])
        ranked = self.vod.catalog('movie', sort='imdb250')['items']
        self.assertEqual([i['id'] for i in ranked], ['1', '2'])
        self.assertEqual([i['imdb_rank'] for i in ranked], [1, 2])
        with self.assertRaises(ValueError):
            self.vod.catalog('series', sort='imdb250')

    def test_selected_categories_are_combined_and_hidden_categories_cannot_be_opened(self):
        self.movies.append(dict(self.movies[0], stream_id=8, name='Hidden', category_id='2'))
        self.catalog()
        self.catalog('series')
        with self.store.connect() as db:
            db.execute('INSERT INTO vod_categories VALUES (?,?,?,?)', (self.vod.configuration()[2], 'movie', '2', 'Other'))
        with patch.object(self.vod, 'start_sync'):
            self.vod.save_selection({'movie': ['1'], 'series': []})
            result = self.catalog()
        self.assertFalse(result['requires_category'])
        self.assertEqual([i['id'] for i in result['items']], ['7'])
        self.assertEqual([c['id'] for c in result['categories']], ['1'])
        with self.assertRaisesRegex(ValueError, 'vrijgegeven'):
            self.vod.detail('movie', '8')
        with self.assertRaises(ValueError):
            self.vod.cover_url('movie', '8')
        with patch.object(self.vod, 'start_sync'):
            self.assertEqual(self.catalog('series')['total'], 0)
        self.assertIn('get_vod_streams', [action for action, _ in self.calls])

    def test_selected_categories_load_in_background_without_full_catalog_request(self):
        self.vod._save_categories(self.vod.configuration(), 'movie', [{'category_id': '1', 'category_name': 'HBO'}])
        self.vod._save_categories(self.vod.configuration(), 'series', [])
        with patch.object(self.vod, 'start_sync'):
            self.vod.save_selection({'movie': ['1'], 'series': []})
        self.vod.start_sync('movie')
        with self.vod.jobs_lock:
            workers = list(self.vod.workers.values())
        for worker in workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
        self.assertEqual(self.catalog()['items'][0]['title'], 'Een film')
        item_calls = [(action, params) for action, params in self.calls if action == 'get_vod_streams']
        self.assertEqual(item_calls, [('get_vod_streams', {'category_id': '1'})])
        self.vod.close()

    def test_category_settings_do_not_fetch_titles_and_are_scoped_to_the_provider(self):
        settings = self.vod.settings()
        self.assertTrue(settings['kinds']['movie']['categories'][0]['enabled'])
        self.assertEqual({action for action, _ in self.calls}, {'get_vod_categories', 'get_series_categories'})
        with patch.object(self.vod, 'start_sync'):
            self.vod.save_selection({'movie': [], 'series': []})
        self.assertEqual(self.vod.selection('movie'), [])
        self.store.set_setting('source', SOURCE.replace('secret%2Bpass', 'other'))
        self.assertIsNone(self.vod.selection('movie'))

    def test_tmdb_enables_local_placeholder_cover_routes_without_exposing_image_sources(self):
        self.movies[0]['stream_icon'] = ''
        self.assertEqual(self.catalog()['items'][0]['cover'], '')
        self.store.set_setting('tmdb_key', 'a'*32)
        item = self.catalog()['items'][0]
        self.assertTrue(item['cover'].startswith('/api/mobile/vod/cover?'))
        self.assertIn('asset=backdrop', item['backdrop'])
        self.assertNotIn('a'*32, json.dumps(item))

    def test_provider_backdrop_and_tmdb_identity_remain_server_side(self):
        self.catalog()
        self.movie_info['info'].update(tmdb_id='42', backdrop_path=['https://private.test/background?password=secret'])
        result = self.vod.detail('movie', '7')
        self.assertIn('asset=backdrop', result['backdrop'])
        self.assertNotIn('private.test', json.dumps(result))
        self.assertNotIn('password', json.dumps(result))
        self.assertEqual(self.vod.backdrop_url('movie', '7'), 'https://private.test/background?password=secret')
        _, metadata = self.vod.artwork_metadata('movie', '7')
        self.assertEqual(metadata['tmdb_id'], '42')
        self.assertNotIn('background', json.dumps(metadata))

    def test_featured_selection_is_daily_diverse_and_independent_of_pagination(self):
        self.movies = [dict(self.movies[0], stream_id=i, name=f'Film {i:03}', rating=str(5+i%5)) for i in range(120)]
        result = self.catalog()
        self.assertEqual(len(result['featured']), 8)
        with self.store.connect() as db:
            signature = self.vod.configuration()[2]
            where, args = 'signature=? AND kind=?', (signature, 'movie')
            first = self.vod.featured_rows(db, where, args, '2026-11-11')
            again = self.vod.featured_rows(db, where, args, '2026-11-11')
            tomorrow = self.vod.featured_rows(db, where, args, '2026-11-12')
        self.assertEqual([r['id'] for r in first], [r['id'] for r in again])
        self.assertNotEqual([r['id'] for r in first], [r['id'] for r in tomorrow])
        self.assertEqual(result['featured'], self.catalog(offset=60)['featured'])
        self.assertTrue(any(int(r['id']) >= 60 for r in first))
        self.assertNotIn('private-cover.test', json.dumps(result['featured']))

    def test_featured_selection_deduplicates_quality_variants_and_respects_visibility(self):
        self.movies = [dict(self.movies[0], stream_id=1, name='NL - The Dark Knight 4K (2008)', category_id='1'),
                       dict(self.movies[0], stream_id=2, name='NL| The Dark Knight HD', category_id='1'),
                       dict(self.movies[0], stream_id=3, name='A hidden film', category_id='2')]
        self.catalog()
        with patch.object(self.vod, 'start_sync'):
            self.vod.save_selection({'movie': ['1'], 'series': []})
            featured = self.catalog()['featured']
            self.assertEqual(len(featured), 1)
            self.assertIn(featured[0]['id'], ('1', '2'))
            self.assertEqual(self.catalog(query='Dark')['featured'], [])
            self.assertEqual(self.catalog(category='1')['featured'], [])
            self.assertEqual(self.catalog('series')['featured'], [])

    def test_featured_picks_are_cached_until_the_catalog_changes(self):
        with patch.object(self.vod, 'featured_rows', wraps=self.vod.featured_rows) as pick:
            first = self.catalog()['featured']
            self.assertEqual(self.catalog()['featured'], first)
            self.assertEqual(pick.call_count, 1)
            with self.store.connect() as db:
                db.execute("UPDATE vod_meta SET updated=updated+1 WHERE kind='movie'")
            self.catalog()
            self.assertEqual(pick.call_count, 2)
