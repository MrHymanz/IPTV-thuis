"""Remote-first native discovery screen; no browser, credentials or separate catalogue."""
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
import io
import queue
import time
import tkinter as tk

from .maintenance import BACKGROUND_STARTUP_DELAY
from .tv_catalog import TVCatalogCache
from .search import UnifiedSearch
from .tv_vod import NativeVOD, resume_position, episode_after, track_options

BG, PANEL, TILE, TEXT, MUTED, GOLD = '#0c1722', '#0e1e32', '#1c2c3a', '#f5f7fa', '#b6c7d4', '#ffce66'
BACK = ('Escape', 'BackSpace', 'XF86Back', 'XF86Stop')
OK = ('Return', 'KP_Enter', 'space')
MENU = ('Menu', 'XF86MenuKB', 'F2', 'o', 'O')


class DiscoverTV:
    def __init__(self, tv, services):
        self.tv, self.services = tv, services
        self.canvas = tk.Canvas(tv.content, bg=BG, highlightthickness=0, takefocus=False)
        self.canvas.bind('<Configure>', lambda e: self.draw())
        self.canvas.bind('<Button-1>', self.click)
        self.canvas.bind('<Destroy>', lambda event: self.close())
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='tv-catalog')
        self.image_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='tv-artwork')
        self.play_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tv-vod')
        self.results = queue.Queue()
        self.native = NativeVOD(services) if services else None
        self.catalog_cache = TVCatalogCache(services) if services else None
        self.prefetching = set()
        self.redraw_pending = False
        self.visible = False
        self.closed = False
        self.generation = 0
        self.kind = 'movie'
        self.category = self.query = ''
        self.sort = 'title'
        self.options = dict(genre='', year='', min_rating='', length='')
        self.offset = 0
        self.grid_mode = False
        self.saved_offset = 0
        self.scope = 'catalog'
        self.page = {'items': [], 'categories': [], 'featured': []}
        self.library = {'saved': [], 'history': [], 'positions': {}}
        self.detail = None
        self.season = None
        self.episode_offset = 0
        self.focus = 'tab-movie'
        self.buttons = []
        self.images, self.pending_images, self.failed_images = OrderedDict(), set(), {}
        self.modal = None
        self.notice = ''
        self.busy = False
        self.playing = None
        self.loading = False
        self.last_progress = 0
        self.autoplay_at = None
        self.autoplay_item = None
        self.tv.root.after(80, self.poll)
        self.tv.root.after(BACKGROUND_STARTUP_DELAY*1000, self.warm_catalog)

    def warm_catalog(self):
        if self.closed:
            return
        self.tv.root.after(120000, self.warm_catalog)
        if not self.services or self.playing or (self.tv.recordings and self.tv.recordings.active):
            return
        def load():
            for kind in ('movie', 'series'):
                if self.services.vod.selection(kind):
                    page = self.catalog_cache.catalog(kind)
                    if hasattr(self.services, 'artwork_warmer'):
                        self.services.artwork_warmer.request_page(page, kind)
        self.submit(load, lambda value,error: None, generation=None)

    def submit(self, work, done, generation='current', playback=False, artwork=False):
        generation = self.generation if generation == 'current' else generation
        def run():
            try:
                value, error = work(), None
            except Exception as exc:
                value, error = None, str(exc) if isinstance(exc, ValueError) else 'Dit onderdeel kon niet worden geladen. Probeer het opnieuw.'
            self.results.put((generation, done, value, error))
        (self.play_pool if playback else self.image_pool if artwork else self.pool).submit(run)

    def poll(self):
        if self.closed:
            return
        for _ in range(20):
            try:
                generation, done, value, error = self.results.get_nowait()
            except queue.Empty:
                break
            if generation is None or generation == self.generation:
                done(value, error)
        if self.redraw_pending:
            self.redraw_pending = False
            self.draw()
        if self.autoplay_at and time.monotonic() >= self.autoplay_at:
            item = self.autoplay_item
            self.autoplay_at = self.autoplay_item = None
            self.modal = None
            if item:
                self.start(item, position=0)
        elif self.autoplay_at:
            self.draw()
        if self.playing:
            self.poll_playback()
        self.tv.root.after(80, self.poll)

    def show(self):
        self.tv.go_home()
        self.visible = True
        self.tv.remember_view('discover', self.kind)
        self.canvas.place(relx=0, rely=0, relwidth=1, relheight=1)
        tk.Misc.lift(self.canvas)
        self.tv.root.focus_force()
        if not self.services:
            self.notice = 'Films en series zijn beschikbaar wanneer de backend is gestart.'
            self.draw()
            return
        if self.kind == 'youtube':
            self.draw()
        else:
            self.refresh()

    def hide(self):
        self.visible = False
        self.canvas.place_forget()
        self.modal = None
        self.autoplay_at = self.autoplay_item = None
        self.generation += 1

    def refresh(self):
        self.generation += 1
        self.busy = True
        self.notice = 'Aanbod ophalen…'
        self.detail = None
        generation = self.generation
        kind, category, query, offset, sort = self.kind, self.category, self.query, self.offset, self.sort
        options = dict(self.options)
        limit = 21 if self.grid_mode else 7
        def load():
            selected = self.services.vod.selection(kind)
            reset_category = bool(category and selected is not None and category not in selected)
            page = self.catalog_cache.catalog(kind, '' if reset_category else category, query, offset, sort, limit=limit, **options)
            if reset_category:
                page['_category_reset'] = True
            library = self.catalog_cache.snapshot()
            if hasattr(self.services, 'artwork_warmer'):
                self.services.artwork_warmer.request_page(page, kind)
            return page, library
        def loaded(value, error):
            self.busy = False
            if error:
                self.notice = error
                self.page = dict(self.page, items=[], featured=[])
            else:
                self.page, self.library = value
                if self.page.pop('_category_reset', False):
                    self.category = ''
                    self.notice = 'De vorige categorie is niet meer vrijgegeven. Je ziet nu alle toegestane categorieën.'
                else:
                    self.notice = self.page.get('notice', '')
            self.draw()
            if not error:
                self.prefetch(kind, self.category, query, offset+limit, sort, options, limit=limit)
                other = 'series' if kind == 'movie' else 'movie'
                self.prefetch(other, '', '', 0, 'title', {}, other_tab=True)
            if not error and self.page.get('loading'):
                self.tv.root.after(5000, lambda: self.refresh() if self.visible and self.generation == generation and not self.detail and not self.modal else None)
        self.submit(load, loaded)
        self.draw()

    def prefetch(self, kind, category, query, offset, sort, options, other_tab=False, limit=7):
        if self.closed or not self.services or self.page.get('loading'):
            return
        if not other_tab and offset >= self.page.get('total', 0):
            return
        token = kind, category, query, offset, sort, limit, tuple(sorted(options.items()))
        if token in self.prefetching:
            return
        self.prefetching.add(token)
        def load():
            if other_tab and not self.services.vod.selection(kind):
                return None
            return self.catalog_cache.catalog(kind, category, query, offset, sort, limit=limit, **options)
        def loaded(page, error):
            self.prefetching.discard(token)
            if error or not page or not self.visible or self.playing:
                return
            if hasattr(self, 'sx'):
                for item in page['items'][:7]:
                    self.image(item, 'poster', (333, 748, 201, 184), paint=False)
                for item in page.get('featured', [])[:1]:
                    self.image(item, 'backdrop', (1115, 240, 750, 280), paint=False)
        self.submit(load, loaded, generation=None)

    def switch(self, kind):
        self.kind = kind
        self.tv.remember_view('discover', kind)
        self.category = self.query = ''
        self.sort, self.offset, self.scope = 'title', 0, 'catalog'
        self.grid_mode = False
        self.options = dict(genre='', year='', min_rating='', length='')
        self.focus = 'tab-'+kind
        self.detail = None
        self.modal = None
        self.page = {'items': [], 'categories': [], 'featured': []}
        if kind == 'youtube':
            self.generation += 1
            self.busy = False
            self.notice = ''
            self.draw()
        else:
            self.refresh()

    def open_detail(self, item):
        if self.busy:
            return
        self.generation += 1
        self.busy = True
        self.notice = 'Details ophalen…'
        self.return_focus = self.focus
        def load():
            result = self.services.vod.detail(item['kind'], item['id'])
            result['kind'] = item['kind']
            result['variants'] = self.services.vod.variants(item['kind'], item['id'])
            return result, self.services.library.snapshot()
        def loaded(value, error):
            self.busy = False
            if error:
                self.notice = error
            else:
                self.detail, self.library = value
                self.season = min((e['season'] for e in self.detail.get('episodes', [])), default=1)
                self.episode_offset = 0
                self.notice = self.detail.get('notice', '')
                self.focus = 'play' if self.detail['kind'] == 'movie' else ('episode-0' if self.detail.get('episodes') else 'save')
                # Prefer the last watched episode's season.
                history = next((h for h in self.library.get('history', []) if h['kind'] == 'series' and str(h['id']) == str(self.detail['id'])), None)
                if history and history.get('episode'):
                    previous = next((e for e in self.detail.get('episodes', []) if history['episode']['id'] in e.get('source_ids', [e['id']])), None)
                    if previous:
                        self.season = previous['season']
                    episodes = self.episodes()
                    index = next((i for i, e in enumerate(episodes) if history['episode']['id'] in e.get('source_ids', [e['id']])), 0)
                    self.episode_offset = index//5*5
                    self.focus = 'episode-'+str(index-self.episode_offset)
            self.draw()
        self.submit(load, loaded)
        self.draw()

    def episodes(self):
        return [e for e in (self.detail or {}).get('episodes', []) if e['season'] == self.season]

    def save(self):
        item = self.detail
        saved = self.is_saved(item)
        def done(value, error):
            if error:
                self.notice = error
            else:
                self.library = value
                self.catalog_cache.invalidate_library()
            self.draw()
        self.submit(lambda: self.services.library.save(dict(kind=item['kind'], id=item['id'], signature=item['signature'], saved=not saved)), done)

    def is_saved(self, item):
        return any(s['kind'] == item['kind'] and str(s['id']) == str(item['id']) for s in self.library.get('saved', []))

    def start(self, item, position=None, attempted=(), deadline=None):
        if self.busy or not self.native:
            return
        item = dict(item)
        self.source_attempted = tuple(attempted)
        self.source_deadline = deadline or (time.monotonic()+45)
        item['signature'] = item.get('signature') or (self.detail or self.page).get('signature')
        if position is None:
            position = resume_position(self.library, item['signature'], item['kind'], item['id'])
        self.busy, self.loading = True, True
        self.notice = 'Je programma wordt klaargezet…'
        generation = self.generation
        def prepare():
            value = self.native.prepare(item, lambda: self.tv.player.stop_and_wait() if self.tv.player and self.playing else None, position, excluded=attempted)
            if generation != self.generation or self.closed:
                self.native.close()
                return None
            return value
        def ready(value, error):
            self.busy = False
            if value is not None and time.monotonic() >= self.source_deadline:
                self.stop(error='De bronnen reageren te langzaam. Probeer het later opnieuw.')
                return
            if error or value is None:
                self.loading = False
                self.notice = error or 'Afspelen geannuleerd.'
                self.draw()
                return
            self.playing = dict(item, position=position)
            self.last_progress = time.monotonic()
            self.last_snapshot = {}
            self.defaults_applied = False
            self.loading_at = time.monotonic()
            self.visible = False
            self.canvas.place_forget()
            self.tv.home.place_forget()
            self.tv.panel.place_forget()
            self.tv.panel_mode = None
            self.tv.watching = True
            self.tv.playing_recording = 'vod'
            self.tv.banner_label.configure(text=value['title'])
            self.tv.banner_programme.configure(text='OK: pauze · ← →: spoelen · ↓: taal / volgende aflevering · Terug: Ontdekken')
            self.tv.start_stream({'url': value['url']})
            self.tv.show_banner(8)
        self.submit(prepare, ready, playback=True)
        self.draw()

    def retry_source(self):
        session = self.native.session or {}
        if not self.playing or session.get('role') != 'primary':
            return False
        item = dict(self.playing)
        key = session.get('source_id', str(item['id']))
        self.submit(lambda: self.services.vod.source_result(item['kind'], key, False), lambda v, e: None, generation=None, playback=True)
        attempted = (*getattr(self, 'source_attempted', ()), key)
        deadline = getattr(self, 'source_deadline', 0)
        if len(attempted) >= 3 or time.monotonic() >= deadline:
            return False
        if session.get('source_count', 1) <= 1:
            return False
        position = (self.tv.player.snapshot().get('time-pos') or item.get('position', 0))
        self.tv.player.stop_and_wait()
        self.playing = None
        self.loading = False
        self.busy = True
        def mark():
            self.native.close()
        def marked(value, error):
            self.busy = False
            if error:
                self.stop(error=error)
            else:
                self.start(item, position, attempted, deadline)
        self.submit(mark, marked, playback=True)
        return True

    def save_progress(self, ended=False):
        if not self.playing or not self.tv.player:
            return
        snap = self.tv.player.snapshot()
        position = snap.get('time-pos')
        if position is None:
            snap = getattr(self, 'last_snapshot', {})
            position = snap.get('time-pos')
        if not isinstance(position, (int, float)):
            return
        duration = snap.get('duration') or (self.native.session or {}).get('duration') or 0
        if ended and duration:
            position = duration
        self.submit(lambda: self.native.progress(position, duration, ended), lambda v, e: None, generation=None, playback=True)

    def stop(self, ended=False, error=''):
        item = self.playing
        self.save_progress(ended)
        self.playing = None
        self.loading = False
        self.busy = False
        if self.tv.player:
            self.tv.player.stop_and_wait()
        self.submit(self.native.close, lambda v, e: None, generation=None, playback=True)
        self.tv.go_home()
        self.visible = True
        self.tv.remember_view('discover', self.kind)
        self.canvas.place(relx=0, rely=0, relwidth=1, relheight=1)
        tk.Misc.lift(self.canvas)
        self.notice = error
        self.submit(self.services.library.snapshot, self.library_loaded)
        if ended and item and item['kind'] == 'episode' and self.detail:
            following = episode_after(self.detail.get('episodes', []), item['id'])
            if following and self.library.get('profile', {}).get('preferences', {}).get('autoplay_next', True):
                self.autoplay_at = time.monotonic()+10
                self.autoplay_item = dict(following, signature=item['signature'])
                self.open_modal('Volgende aflevering', [('Nu afspelen', lambda: self.start_next()), ('Annuleren', self.cancel_next)])
        self.draw()

    def library_loaded(self, value, error):
        if not error:
            self.library = value
            self.catalog_cache.invalidate_library()
        self.draw()

    def start_next(self):
        item = self.autoplay_item
        self.cancel_next()
        if item:
            self.start(item, 0)

    def cancel_next(self):
        self.focus = getattr(self, 'modal_return_focus', 'episode-0')
        self.autoplay_at = self.autoplay_item = None
        self.modal = None
        self.draw()

    def poll_playback(self):
        if self.tv.player:
            snap = self.tv.player.snapshot()
            if isinstance(snap.get('time-pos'), (int, float)):
                self.last_snapshot = snap
            if not self.loading:
                self.configure_tracks(snap.get('track-list', []))
        if self.native.preempted.is_set():
            self.stop(error='Afspelen gestopt: een opname heeft dit account nodig.')
            return
        if self.loading and (time.monotonic()-self.loading_at > 15 or time.monotonic() >= getattr(self, 'source_deadline', float('inf'))):
            if self.retry_source():
                return
            self.stop(error='Verbinden duurt te lang. Probeer opnieuw of kies een andere versie.')
            return
        if time.monotonic()-self.last_progress >= 10:
            self.last_progress = time.monotonic()
            self.save_progress()

    def configure_tracks(self, tracks):
        if getattr(self, 'defaults_applied', False) or not tracks:
            return
        self.defaults_applied = True
        audio = track_options(tracks, 'audio')
        original = next((t for t in audio if t.get('original') or any(
            word in str(t.get('title', '')).casefold() for word in ('original', 'origineel'))), None)
        if original:
            self.tv.player.command('set_property', 'aid', original['id'])
        prefs = self.library.get('profile', {}).get('preferences', {})
        dutch = next((t for t in track_options(tracks, 'sub') if str(t.get('lang', '')).casefold() in ('nl', 'nld', 'dut')), None)
        self.tv.player.command('set_property', 'sid', dutch['id'] if dutch and prefs.get('subtitle_language') != 'off' else 'no')

    def player_event(self, event):
        if not self.playing:
            return False
        if 'generation' in event and event['generation'] != self.tv.player.generation:
            return True
        name = event['event']
        if name == 'file-loaded':
            session = self.native.session or {}
            if session.get('role') == 'primary':
                self.submit(lambda kind=self.playing['kind'], key=session['source_id']: self.services.vod.source_result(kind, key, True), lambda v, e: None, generation=None)
            self.loading = self.tv.loading = False
            self.tv.error.place_forget()
            if self.playing['position']:
                self.tv.player.command('seek', self.playing['position'], 'absolute')
            self.tv.player.command('set_property', 'slang', ['nl', 'nld', 'dut'])
            self.tv.player.command('set_property', 'sid', 'no')
            self.configure_tracks(self.tv.player.snapshot().get('track-list', []))
            self.tv.banner_label.configure(text=(self.native.session or {}).get('title', 'Film / serie'))
            self.tv.show_banner(6)
        elif name == 'spoken-subtitles':
            if event.get('generation', self.tv.player.generation) == self.tv.player.generation:
                self.stop(error='Deze versie bevat alleen gesproken ondertiteling. Kies een andere versie.')
        elif name == 'disconnected' or (name == 'end-file' and event.get('reason') in ('eof', 'error')):
            if event.get('reason') != 'eof' and self.retry_source():
                return True
            self.stop(ended=event.get('reason') == 'eof', error='' if event.get('reason') == 'eof' else 'Deze versie kon niet worden afgespeeld. Probeer een andere versie.')
        return True

    def open_modal(self, title, options):
        if not self.modal:
            self.modal_return_focus = self.focus
        self.modal = {'title': title, 'options': options, 'index': 0, 'offset': 0}
        self.draw()

    def filters(self, kind):
        if kind == 'category':
            self.open_modal('Bron / categorie', [('Alle vrijgegeven categorieën', lambda: self.set_filter('category', ''))]+[(c['name'], lambda key=c['id']: self.set_filter('category', key)) for c in self.page.get('categories', [])])
        elif kind == 'sort':
            options = [('Alfabetisch', 'title'), ('Beste beoordeling', 'rating')]
            if self.kind == 'movie':
                options.append(('IMDb Top 250', 'imdb250'))
            self.open_modal('Sorteren', [(title, lambda value=value: self.set_filter('sort', value)) for title, value in options])
        elif kind == 'filters':
            self.open_modal('Filters', [(title, lambda name=name: self.filters(name)) for title, name in
                (('Genre', 'genre'), ('Jaar', 'year'), ('Minimale beoordeling', 'min_rating'), ('Speelduur', 'length'))]+
                [('Filters wissen', self.clear_filters), ('Aanbod vernieuwen', self.reload)])
        elif kind in self.options:
            available = self.page.get('filter_options', {})
            choices = [('Alles', '')]
            if kind == 'genre':
                choices += [(g, g) for g in available.get('genres', [])]
            elif kind == 'year':
                choices += [(str(y), str(y)) for y in available.get('years', [])]
            elif kind == 'min_rating':
                choices += [(str(n)+' of hoger', str(n)) for n in (6, 7, 8, 9)]
            else:
                choices += [('Korter dan 90 minuten', 'short'), ('90 tot 150 minuten', 'medium'), ('Langer dan 150 minuten', 'long')]
            self.open_modal({'genre':'Genre', 'year':'Jaar', 'min_rating':'Beoordeling', 'length':'Speelduur'}[kind],
                            [(title, lambda v=v: self.set_option(kind, v)) for title, v in choices])
        elif kind == 'season':
            self.open_modal('Seizoen kiezen', [(('Specials' if s == 0 else 'Seizoen '+str(s)), lambda s=s: self.set_season(s)) for s in sorted({e['season'] for e in self.detail.get('episodes', [])})])
        elif kind == 'versions':
            self.open_modal('Versie kiezen', [(v.get('title', 'Versie'), lambda v=v: self.open_version(v)) for v in self.detail.get('variants', [])])

    def set_option(self, name, value):
        self.options[name] = value
        self.offset = 0
        self.modal = None
        self.focus = 'filters'
        self.refresh()

    def clear_filters(self):
        self.options = dict(genre='', year='', min_rating='', length='')
        self.set_filter('query', '')

    def reload(self):
        self.catalog_cache.clear()
        self.modal = None
        self.focus = 'filters'
        self.refresh()

    def open_version(self, item):
        self.modal = None
        self.busy = False
        self.open_detail(dict(item, kind=self.detail['kind']))

    def set_filter(self, name, value):
        setattr(self, name, value)
        self.offset = 0
        self.modal = None
        self.scope = 'catalog'
        self.focus = {'category':'category', 'sort':'sort', 'query':'search'}.get(name, 'tab-'+self.kind)
        self.refresh()

    def set_season(self, season):
        self.season, self.episode_offset = season, 0
        self.modal = None
        self.focus = 'episode-0'
        self.draw()

    def search(self, everywhere=False):
        self.modal_return_focus = self.focus
        self.modal = {'title': 'Alles zoeken' if everywhere else 'Zoeken op titel', 'search': '' if everywhere else self.query, 'index': 0, 'physical': False, 'everywhere':everywhere}
        self.draw()

    def search_everywhere(self, query):
        self.modal=None;self.busy=True;self.notice='Zoeken in alle onderdelen…'
        def work():return UnifiedSearch(self.services.vod.store,self.services.vod,self.services.recordings).search(query)
        def ready(result,error):
            self.busy=False
            if error:self.notice=error
            else:
                labels={'live':'Live tv','guide':'Gids','archive':'Terugkijken','movie':'Film','series':'Serie','recording':'Opname'}
                choices=[]
                for kind,items in result['groups'].items():
                    for item in items:
                        text=labels[kind]+' · '+(item.get('display_title') or item['title'])
                        if item.get('start'):text+=' · '+time.strftime('%d-%m %H:%M',time.localtime(item['start']))
                        choices.append((text,lambda item=item: self.open_search_result(item)))
                self.notice=result['notice']
                self.open_modal('Zoekresultaten: '+query,choices or [('Geen resultaten',lambda: self.search(True))])
            self.draw()
        self.submit(work,ready);self.draw()

    def open_search_result(self, item):
        kind=item['kind'];self.modal=None
        if kind in ('movie','series'):
            self.kind=kind;self.category=self.query='';self.offset=0;self.scope='catalog'
            self.page=dict(self.page,items=[],featured=[],total=0)
            self.unified_return=True;self.open_detail(item)
            return
        index=next((i for i,c in enumerate(self.tv.channels) if c['id']==item.get('channel_id',item.get('id'))),None)
        if kind=='recording':self.hide();self.tv.play_recorded_item(item)
        elif index is not None:
            self.hide();self.tv.close_menu();self.tv.selected=index
            if kind=='archive':self.tv.panel_channel=item['channel_id'];self.tv.play_catchup(item)
            elif kind=='guide':self.tv.open_panel('guide')
            else:self.tv.choose(index)
        else:self.notice='Deze zender is niet meer beschikbaar.';self.draw()

    def series_availability(self, refresh=False, compare=False):
        if not self.detail or self.detail['kind']!='series':return
        manager=getattr(self.services,'catalog_management',None)
        if not manager:self.notice='Seriebeheer is hier niet beschikbaar.';self.draw();return
        key=self.detail['id'];self.busy=True;self.notice='Serieaanbod controleren…'
        def work():
            status=manager.series_status(key,refresh=refresh,compare=compare)
            detail=self.services.vod.detail('series',key) if refresh else None
            return status,detail
        def ready(value,error):
            self.busy=False
            if error:self.notice=error
            else:
                status,detail=value
                if detail:
                    self.detail.update(detail)
                    seasons={e['season'] for e in detail.get('episodes',[])}
                    if self.season not in seasons:self.season=min(seasons,default=1);self.episode_offset=0
                stamp=time.strftime('%d-%m %H:%M',time.localtime(status['updated'])) if status['updated'] else 'onbekend'
                options=[('Bijgewerkt: '+stamp,lambda:self.series_availability()),
                    ('Alleen deze serie vernieuwen',lambda:self.series_availability(True)),
                    ('Vergelijken met TMDB',lambda:self.series_availability(False,True))]
                if status.get('specials'):options.append(('Specials / afwijkende items: '+str(status['specials']),lambda:self.set_season(0)))
                for season in status['seasons']:
                    label='Seizoen '+str(season['season'])+': '+str(season['available'])+' beschikbaar'
                    if season['missing'] is not None:label+=' · '+str(season['missing'])+' ontbreken volgens TMDB'
                    options.append((label,lambda n=season['season']:self.set_season(n)))
                self.notice=status['comparison'];self.open_modal('Afleveringen en aanbod',options)
            self.draw()
        self.submit(work,ready);self.draw()

    def search_action(self, char):
        if char == 'Zoeken':
            if self.modal.get('everywhere'):
                self.search_everywhere(self.modal['search'].strip())
            else:
                self.set_filter('query', self.modal['search'].strip())
        elif char == 'Wissen':
            self.modal['search'] = self.modal['search'][:-1]
        else:
            self.modal['search'] += ' ' if char == 'Spatie' else char
        self.draw()

    def tracks_menu(self, kind):
        if not self.tv.player:
            return
        tracks = self.tv.player.snapshot().get('track-list', [])
        options = [('Uit', lambda: self.choose_track('sub', 'no'))] if kind == 'sub' else []
        for track in track_options(tracks, kind):
            name = track.get('lang') or track.get('title') or 'Spoor '+str(track['id'])
            if track.get('title') and track.get('title') != name:
                name += ' · '+track['title']
            options.append((name+(' ✓' if track.get('selected') else ''), lambda key=track['id']: self.choose_track(kind, key)))
        self.open_modal('Ondertiteling' if kind == 'sub' else 'Audiotaal', options or [('Geen extra audiotalen beschikbaar', lambda: self.close_overlay())])
        self.show_playback_overlay()

    def show_playback_overlay(self):
        self.tv.banner.place_forget()
        self.canvas.place(relx=.20, rely=.16, relwidth=.60, relheight=.68)
        tk.Misc.lift(self.canvas)
        self.draw()

    def choose_track(self, kind, key):
        self.tv.player.command('set_property', 'sid' if kind == 'sub' else 'aid', key)
        # The player keeps spoken-subtitle tracks excluded even after a manual choice.
        self.close_overlay()

    def close_overlay(self):
        self.modal = None
        self.focus = getattr(self, 'modal_return_focus', 'tab-'+self.kind)
        if self.playing:
            self.canvas.place_forget()
        self.draw()

    def playback_menu(self):
        options = [('Ondertiteling', lambda: self.tracks_menu('sub')), ('Audiotaal', lambda: self.tracks_menu('audio'))]
        if self.playing['kind'] == 'episode' and self.detail:
            following = episode_after(self.detail.get('episodes', []), self.playing['id'])
            if following:
                def next_now():
                    signature = self.playing['signature']
                    self.stop()
                    self.modal = None
                    # Wait for the ordered close job before preparing the next episode.
                    self.start(dict(following, signature=signature), 0)
                options.append(('Volgende aflevering', next_now))
        options.append(('Terug naar Ontdekken', self.stop))
        self.open_modal('Tijdens het kijken', options)
        self.show_playback_overlay()

    def key(self, event):
        key = event.keysym
        if self.modal:
            if 'search' in self.modal:
                chars = list('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')+['Spatie', 'Wissen', 'Zoeken']
                index = self.modal['index']
                if key == 'Escape' or key in ('XF86Back', 'XF86Stop'):
                    self.close_overlay()
                elif key == 'BackSpace':
                    self.search_action('Wissen')
                elif key in ('Left', 'Right', 'Up', 'Down'):
                    self.modal['physical'] = False
                    self.modal['index'] = max(0, min(len(chars)-1, index+{'Left':-1, 'Right':1, 'Up':-10, 'Down':10}[key]))
                elif key in ('Return', 'KP_Enter'):
                    # Physical keyboard submits directly; remotes activate the selected key.
                    self.search_action('Zoeken' if self.modal.get('physical') else chars[index])
                elif key == 'space':
                    self.search_action('Spatie' if self.modal.get('physical') else chars[index])
                elif getattr(event, 'char', '') and event.char.isprintable() and len(self.modal['search']) < (120 if self.modal.get('everywhere') else 160):
                    self.modal['physical'] = True
                    self.modal['search'] += event.char
                self.draw()
                return 'break'
            if key in BACK:
                if self.autoplay_at:
                    self.cancel_next()
                else:
                    self.close_overlay()
            elif key in ('Up', 'Down', 'Prior', 'Next'):
                options = self.modal['options']
                self.modal['index'] = max(0, min(len(options)-1, self.modal['index']+{'Up':-1, 'Down':1, 'Prior':-7, 'Next':7}[key]))
                self.draw()
            elif key in OK and self.modal['options']:
                action = self.modal['options'][self.modal['index']][1]
                self.modal = None
                self.focus = getattr(self, 'modal_return_focus', 'tab-'+self.kind)
                action()
            return 'break'
        if self.playing:
            if key in BACK:
                self.stop()
            elif key in ('Left', 'Right') and self.tv.player:
                self.tv.seek_recording(key)
            elif key in OK and self.tv.player:
                self.tv.player.command('cycle', 'pause')
                self.tv.show_banner(4)
                self.tv.show_watch_clock()
            elif key in ('Down', 'Up')+MENU:
                self.playback_menu()
            elif key == 's':
                self.tracks_menu('sub')
            elif key == 'a':
                self.tracks_menu('audio')
            else:
                return None
            return 'break'
        if not self.visible:
            return None
        if key in MENU:
            self.tv.toggle_menu()
        elif key in BACK:
            if self.busy:
                self.generation += 1
                self.busy = self.loading = False
                self.notice = 'Geannuleerd.'
            elif self.detail:
                self.detail = None
                if getattr(self,'unified_return',False):
                    self.unified_return=False;self.refresh()
                self.focus = getattr(self, 'return_focus', 'tab-'+self.kind)
                self.submit(self.services.library.snapshot, self.library_loaded)
            elif self.grid_mode and self.scope == 'catalog':
                self.grid_mode = False
                self.offset = 0
                self.focus = 'item-0'
                self.refresh()
            elif self.scope == 'saved':
                self.scope = 'catalog'
                self.focus = 'saved'
            else:
                self.hide()
                self.tv.go_home()
                return 'break'
        elif key in ('Left', 'Right', 'Up', 'Down'):
            self.move(key)
        elif key in OK:
            button = next((b for b in self.buttons if b['key'] == self.focus), None)
            if button:
                button['action']()
        elif key in ('Next', 'Prior'):
            self.paginate(1 if key == 'Next' else -1)
        elif key in ('f', 'F', 'slash') and self.kind != 'youtube':
            self.search()
        else:
            return None
        self.draw()
        return 'break'

    def move(self, key):
        if self.focus.startswith('item-') and not self.detail and self.scope == 'catalog':
            self.move_catalog(key)
            return
        current = next((b for b in self.buttons if b['key'] == self.focus), None)
        if not current:
            self.focus = self.buttons[0]['key'] if self.buttons else ''
            return
        x, y, w, h = current['box']
        x, y = x+w/2, y+h/2
        dx, dy = {'Left':(-1, 0), 'Right':(1, 0), 'Up':(0, -1), 'Down':(0, 1)}[key]
        choices = []
        for b in self.buttons:
            bx, by, bw, bh = b['box']
            vx, vy = bx+bw/2-x, by+bh/2-y
            along, across = vx*dx+vy*dy, abs(vx*dy-vy*dx)
            if along <= 5:
                continue
            if dx and abs(vy) > max(h, bh)/2:
                continue
            choices.append((along+across*3, b['key']))
        if choices:
            self.focus = min(choices)[1]
        elif key == 'Left':
            self.tv.toggle_menu()
        elif key in ('Right', 'Down') and self.focus.startswith('item-'):
            self.paginate(1)

    def move_catalog(self, key):
        if self.busy:
            return
        index = int(self.focus.removeprefix('item-'))
        row, column = divmod(index, 7)
        total = self.page.get('total', 0)
        if key == 'Left':
            if column == 0:
                self.tv.toggle_menu()
            else:
                self.focus = 'item-'+str(index-1)
            return
        if key == 'Up':
            if self.grid_mode and row > 0:
                self.focus = 'item-'+str(index-7)
                return
            if self.offset > 0:
                self.grid_mode = True
                self.offset -= 7
                self.focus = 'item-'+str(column)
            else:
                history = self.library.get('history', [])[:4]
                self.focus = 'continue-'+str(min(len(history)-1, column*4//7)) if history else 'hero'
                if not self.grid_mode:
                    return
                self.grid_mode = False
            self.refresh()
            return
        target = index+1 if key == 'Right' else index+7
        if key == 'Down':
            if self.offset+(row+1)*7 >= total:
                return
            target = min(target, total-self.offset-1)
        elif self.offset+target >= total:
            return
        if not self.grid_mode:
            if target < 7:
                self.focus = 'item-'+str(target)
                return
            self.grid_mode = True
        elif target < 21:
            self.focus = 'item-'+str(target)
            return
        else:
            self.offset += 7
            target -= 7
        self.focus = 'item-'+str(target)
        self.refresh()

    def paginate(self, delta):
        if self.detail and self.detail['kind'] == 'series':
            self.episode_offset = max(0, min(max(0, (len(self.episodes())-1)//5*5), self.episode_offset+delta*5))
            self.focus = 'episode-0'
            self.draw()
        elif self.scope == 'saved':
            self.saved_offset = max(0, min(max(0, (len(self.library.get('saved', []))-1)//14*14), self.saved_offset+delta*14))
            self.focus = 'item-0'
            self.draw()
        elif not self.detail and self.scope == 'catalog' and not self.busy and self.kind != 'youtube':
            # Native pages show seven cards; use the backend's offset rather than
            # downloading the whole catalogue to the TV.
            self.offset = max(0, min(max(0, (self.page.get('total', 0)-1)//7*7), self.offset+delta*(21 if self.grid_mode else 7)))
            self.focus = 'item-0'
            self.refresh()

    def click(self, event):
        if not hasattr(self, 'sx'):
            return
        x, y = event.x/self.sx+286, event.y/self.sy
        for b in reversed(self.buttons):
            bx, by, w, h = b['box']
            if bx <= x <= bx+w and by <= y <= by+h:
                self.focus = b['key']
                if self.modal and 'search' not in self.modal:
                    self.modal = None
                    self.focus = getattr(self, 'modal_return_focus', 'tab-'+self.kind)
                b['action']()
                self.draw()
                return

    def text(self, x, y, value, size=22, color=TEXT, width=None, bold=False, height=None):
        item = self.canvas.create_text((x-286)*self.sx, y*self.sy, text=str(value), anchor='nw', fill=color,
                                      font=('DejaVu Sans', -max(9, int(size*self.sy)), 'bold' if bold else 'normal'),
                                      width=width*self.sx if width else 0)
        if height and self.canvas.bbox(item)[3] > (y+height)*self.sy:
            value = str(value)
            low, high = 0, len(value)
            while low < high:
                middle = (low+high+1)//2
                self.canvas.itemconfigure(item, text=value[:middle].rstrip()+'…')
                if self.canvas.bbox(item)[3] <= (y+height)*self.sy:
                    low = middle
                else:
                    high = middle-1
            self.canvas.itemconfigure(item, text=value[:low].rstrip()+'…')
        return item

    def rect(self, x, y, w, h, color=TILE, outline='', thickness=2):
        self.canvas.create_rectangle((x-286)*self.sx, y*self.sy, (x+w-286)*self.sx, (y+h)*self.sy,
                                     fill=color, outline=outline, width=thickness*self.sy)

    def button(self, key, box, title, action, selected=False, small=False):
        x, y, w, h = box
        focused = self.focus == key
        self.rect(x, y, w, h, '#443725' if focused else ('#263d50' if selected else TILE), GOLD if focused else '', 3)
        self.text(x+18, y+max(8, (h-(20 if small else 24)*1.5)/2), title, 20 if small else 24, GOLD if focused else TEXT, w-32, True, height=h-16)
        self.buttons.append({'key': key, 'box': box, 'action': action})

    def image(self, item, asset, box, paint=True):
        if not self.services or not item.get('id') or not item.get('kind'):
            return
        x, y, w, h = box
        signature = item.get('signature') or self.page.get('signature', '')
        version = item.get('cover' if asset == 'poster' else 'backdrop', '')
        key = (signature, item['kind'], str(item['id']), asset, version, int(w*self.sx), int(h*self.sy))
        if key in self.images:
            self.images.move_to_end(key)
            if paint:
                self.canvas.create_image((x-286)*self.sx, y*self.sy, image=self.images[key], anchor='nw')
            return
        if key in self.pending_images or self.failed_images.get(key, 0) > time.monotonic() or len(self.pending_images) >= 18:
            return
        self.pending_images.add(key)
        def load():
            from PIL import Image, ImageOps
            data, mime = self.services.artwork.get(item['kind'], str(item['id']), asset)
            with Image.open(io.BytesIO(data)) as im:
                return (ImageOps.pad(im.convert('RGB'), key[-2:], color=TILE) if asset == 'poster'
                        else ImageOps.fit(im.convert('RGB'), key[-2:]))
        def ready(value, error):
            self.pending_images.discard(key)
            if not error:
                from PIL import ImageTk
                self.images[key] = ImageTk.PhotoImage(value, master=self.canvas)
                while len(self.images) > 65:
                    self.images.popitem(last=False)
            else:
                self.failed_images[key] = time.monotonic()+300
            self.redraw_pending = True
        self.submit(load, ready, generation=None, artwork=True)

    def draw(self):
        if self.closed or not (self.visible or self.modal):
            return
        overlay = bool(self.playing and self.modal)
        self.canvas.configure(bg=PANEL if overlay else BG)
        self.sx = max(1, self.canvas.winfo_width())/(1120 if overlay else 1634)
        self.sy = max(1, self.canvas.winfo_height())/(740 if overlay else 1080)
        if self.canvas.winfo_width() < 100:
            return
        self.canvas.delete('all')
        self.buttons = []
        if self.playing and self.modal:
            self.draw_modal()
            return
        self.text(330, 28, 'Ontdekken' if not self.detail else 'Ontdekken  /  '+('Series' if self.detail['kind'] == 'series' else 'Films'), 32, TEXT, bold=True)
        self.text(1580, 28, 'Thuis  ·  '+time.strftime('%H:%M'), 19, MUTED)
        if self.detail:
            self.draw_detail()
        else:
            for i, (kind, title) in enumerate((('movie', 'Films'), ('series', 'Series'), ('youtube', 'YouTube'))):
                self.button('tab-'+kind, (330+i*205, 82, 185, 60), title, lambda kind=kind: self.switch(kind), self.kind == kind)
            if self.kind != 'youtube':
                self.button('all-search', (965, 82, 255, 60), 'Alles zoeken', lambda: self.search(True))
                self.button('search', (1240, 82, 255, 60), 'Zoeken', self.search)
                self.button('saved', (1515, 82, 350, 60), 'Mijn kijklijst', self.show_saved, self.scope == 'saved')
            if self.kind == 'youtube':
                self.text(365, 285, 'YouTube op je tv', 54, bold=True)
                self.text(365, 385, 'Koppel je telefoon en kies daarop een video.\nBedien pauze en spoelen met de afstandsbediening.', 26, MUTED, 1000)
                self.button('youtube-pair', (365, 530, 580, 80), 'Telefoon koppelen', self.tv.show_cast_pairing)
                if not getattr(self.tv.casting, 'process', None):
                    self.text(365, 650, 'De YouTube-ontvanger is hier niet beschikbaar.', 22, GOLD)
            else:
                self.draw_catalog()
        self.rect(286, 1024, 1634, 56, PANEL)
        self.text(330, 1040, '↑ ↓ ← →  Kiezen     OK  Openen     Terug  Terug     F2 / O  Menu', 18, MUTED)
        if self.notice:
            self.text(330, 995, self.notice.replace('\n', ' ')[:155], 15, GOLD, 1510)
        if self.modal:
            self.draw_modal()

    def show_saved(self):
        self.scope = 'catalog' if self.scope == 'saved' else 'saved'
        self.detail = None
        self.draw()

    def draw_catalog(self):
        category = next((c['name'] for c in self.page.get('categories', []) if c['id'] == self.category), 'Alle bronnen / categorieën')
        self.button('category', (330, 163, 650, 54), category[:47], lambda: self.filters('category'), small=True)
        self.button('sort', (1000, 163, 400, 54), {'title':'Alfabetisch', 'rating':'Beste beoordeling', 'imdb250':'IMDb Top 250'}[self.sort], lambda: self.filters('sort'), small=True)
        self.button('filters', (1420, 163, 445, 54), 'Filters'+(' · actief' if any(self.options.values()) else ''), lambda: self.filters('filters'), small=True)
        if self.scope == 'saved':
            items = self.library.get('saved', [])
            self.text(330, 255, 'Mijn kijklijst', 40, bold=True)
            self.text(330, 320, 'Dezelfde lijst op je tv en telefoon.', 23, MUTED)
            if not items:
                self.text(330, 455, 'Bewaar een film of serie via ‘Kijklijst’ op de detailpagina.', 26, MUTED, 1300)
            self.button('saved-prev', (1515, 325, 160, 45), '← Vorige', lambda: self.paginate(-1), small=True)
            self.button('saved-next', (1690, 325, 175, 45), 'Volgende →', lambda: self.paginate(1), small=True)
            for index, item in enumerate(items[self.saved_offset:self.saved_offset+14]):
                self.poster(item, index%7, 400 if index < 7 else 700, index, height=235)
            return
        if self.grid_mode:
            total = self.page.get('total', 0)
            items = self.page.get('items', [])
            self.text(330, 235, ('Films' if self.kind == 'movie' else 'Series')+
                      f'  ·  {total} titels  ·  {self.offset+1 if items else 0}–{self.offset+len(items)}', 23, bold=True)
            for index, item in enumerate(items[:21]):
                self.poster(item, index%7, 275+index//7*241, index, height=225)
            if not items and not self.busy:
                self.text(330, 330, 'Geen titels gevonden. Kies een andere categorie of zoekopdracht.', 25, MUTED, 1400)
            return
        featured = self.page.get('featured', [])
        hero = featured[0] if featured else next(iter(self.page.get('items', [])), None)
        self.rect(330, 240, 1535, 280, '#182d40')
        if hero:
            self.image(hero, 'backdrop', (1115, 240, 750, 280))
            self.text(365, 265, 'UITGELICHT  ·  '+('FILM' if self.kind == 'movie' else 'SERIE'), 17, GOLD, bold=True)
            self.text(365, 305, hero.get('display_title') or hero['title'], 38, width=720, bold=True, height=95)
            self.text(365, 410, '★ '+str(hero.get('rating') or '—')+'    '+str(hero.get('year') or ''), 23, MUTED)
            self.button('hero', (365, 452, 365, 54), 'Bekijk '+('film' if self.kind == 'movie' else 'serie'), lambda: self.open_detail(hero), small=True)
            if len(featured) > 1:
                self.button('hero-next', (755, 452, 125, 54), 'Meer →', self.next_feature, small=True)
        else:
            self.text(365, 290, 'Ontdek iets moois', 42, bold=True)
            self.text(365, 375, 'Kies een bron of categorie om het aanbod te bekijken.' if self.page.get('requires_category') else 'Het vrijgegeven aanbod verschijnt hier.', 24, MUTED, 1300)
        history = self.library.get('history', [])
        self.text(330, 540, 'Verder kijken', 26, bold=True)
        for i, item in enumerate(history[:4]):
            title = item.get('display_title') or item['title']
            if item.get('episode'):
                ep = item['episode']
                title += '\nS'+str(ep['season'])+' · A'+str(ep['number'])
            self.button('continue-'+str(i), (330+i*387, 583, 370, 89), title[:72], lambda item=item: self.open_detail(item), small=True)
        if not history:
            self.text(330, 590, 'Je kijkvoortgang verschijnt hier, ook vanaf je telefoon.', 21, MUTED)
        heading = ('Films' if self.kind == 'movie' else 'Series')+'  ·  '+str(self.page.get('total', 0))+' titels'
        if self.query:
            heading += '  ·  '+self.query[:35]
        self.text(330, 697, heading, 26, width=1150, bold=True)
        self.button('previous', (1515, 688, 160, 45), '← Vorige', lambda: self.paginate(-1), small=True)
        self.button('next', (1690, 688, 175, 45), 'Volgende →', lambda: self.paginate(1), small=True)
        items = self.page.get('items', [])
        for index, item in enumerate(items[:7]):
            self.poster(item, index, 745, index)
        if not items and not self.busy:
            self.text(330, 800, 'Geen titels gevonden. Kies een andere categorie of zoekopdracht.', 25, MUTED, 1400)

    def next_feature(self):
        features = self.page.get('featured', [])
        if features:
            self.page['featured'] = features[1:]+features[:1]
            self.draw()

    def poster(self, item, col, y, index, height=237):
        x, width = 330+col*221, 207
        key = 'item-'+str(index)
        self.rect(x, y, width, height, TILE)
        self.image(item, 'poster', (x+3, y+3, width-6, height-53))
        if self.focus == key:
            self.rect(x, y, width, height, '', GOLD, 4)
        self.text(x+8, y+height-46, (item.get('display_title') or item['title'])[:55], 15, width=width-16, bold=True)
        self.buttons.append({'key': key, 'box': (x, y, width, height), 'action': lambda item=item: self.open_detail(item)})

    def draw_detail(self):
        item = self.detail
        series = item['kind'] == 'series'
        self.rect(330, 82, 1535, 360, '#182d40')
        self.image(item, 'backdrop', (1135, 82, 730, 360))
        self.text(365, 112, 'SERIE' if series else 'FILM', 17, GOLD, bold=True)
        self.text(365, 152, item.get('display_title') or item['title'], 39, width=750, bold=True, height=95)
        self.text(365, 263, '★ '+str(item.get('rating') or '—')+'    '+str(item.get('year') or '')+'    '+str(item.get('genre') or '')[:50], 21, MUTED, 750)
        description = item.get('description') or 'Kies een aflevering of start de film.'
        self.text(365, 315, description[:270], 20, MUTED, 730)
        self.button('save', (330, 463, 340, 58), '✓ In kijklijst' if self.is_saved(item) else '+ Kijklijst', self.save, small=True)
        if series:
            self.button('season', (690, 463, 260, 58), ('Specials' if self.season == 0 else 'Seizoen '+str(self.season))+' ▾', lambda: self.filters('season'), small=True)
            autoplay = self.library.get('profile', {}).get('preferences', {}).get('autoplay_next', True)
            self.button('autoplay', (970, 463, 510, 58), 'Volgende na 10 sec: '+('aan' if autoplay else 'uit'), self.toggle_autoplay, small=True)
        else:
            position = resume_position(self.library, item['signature'], 'movie', item['id'])
            self.button('play', (690, 463, 440, 58), 'Hervatten' if position else 'Afspelen', lambda: self.start(item), small=True)
            self.button('restart', (1150, 463, 330, 58), 'Vanaf het begin', lambda: self.start(item, 0), small=True)
        self.button('versions', (1500, 463, 365, 58), 'Andere versies', lambda: self.filters('versions'), small=True)
        prefs = self.library.get('profile', {}).get('preferences', {})
        self.button('subtitles', (330, 540, 550, 54), 'Ondertitels: '+('uit' if prefs.get('subtitle_language') == 'off' else 'Nederlands'), self.toggle_subtitles, small=True)
        self.text(915, 553, 'Originele audio · Taal wisselen met ↓', 18, MUTED, 540)
        if series:self.button('availability', (1500,540,365,54), 'Afleveringen en aanbod', self.series_availability, small=True)
        if series:
            episodes = self.episodes()
            for i, episode in enumerate(episodes[self.episode_offset:self.episode_offset+5]):
                pos = resume_position(self.library, item['signature'], 'episode', episode['id'])
                title = str(episode['number']).zfill(2)+'   '+episode['title'][:83]
                if pos:
                    title += '   ·   Hervatten '+self.tv.recording_time(pos)
                self.button('episode-'+str(i), (330, 618+i*62, 1535, 53), title, lambda episode=episode: self.start(dict(episode, signature=item['signature'])), small=True)
            if not episodes:
                self.text(330, 660, 'Geen afleveringen beschikbaar voor dit seizoen.', 24, MUTED)
            self.button('episode-prev', (1280, 944, 270, 42), '← Vorige', lambda: self.paginate(-1), small=True)
            self.button('episode-next', (1570, 944, 295, 42), 'Volgende →', lambda: self.paginate(1), small=True)
        else:
            self.text(330, 650, 'Kijken op jouw moment', 32, bold=True)
            self.text(330, 715, 'OK: pauze / verder     ← →: spoelen     ↓: ondertitels en audiotaal\nJe voortgang wordt gedeeld met de mobiele site. Opnames houden voorrang.', 24, MUTED, 1450)

    def preference(self, name, value):
        self.submit(lambda: self.services.library.preferences('home', {name: value}), lambda v, e: self.preference_done(v, e))

    def preference_done(self, value, error):
        if error:
            self.notice = error
        else:
            self.library['profile'] = value
            self.catalog_cache.invalidate_library()
        self.draw()

    def toggle_subtitles(self):
        prefs = self.library.get('profile', {}).get('preferences', {})
        self.preference('subtitle_language', 'nl' if prefs.get('subtitle_language') == 'off' else 'off')

    def toggle_autoplay(self):
        prefs = self.library.get('profile', {}).get('preferences', {})
        self.preference('autoplay_next', not prefs.get('autoplay_next', True))

    def draw_modal(self):
        existing = set(self.canvas.find_all())
        modal = self.modal
        self.buttons = []
        self.rect(430, 180, 1120, 740, PANEL, GOLD, 2)
        self.text(470, 211, modal['title'], 32, bold=True)
        if 'search' in modal:
            self.rect(470, 280, 1040, 66, TILE)
            self.text(490, 295, modal['search'][-65:] or 'Typ een titel…', 27)
            chars = list('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')+['Spatie', 'Wissen', 'Zoeken']
            self.focus = 'keyboard-'+str(modal['index'])
            for i, char in enumerate(chars):
                key = 'keyboard-'+str(i)
                self.button(key, (470+(i%10)*103, 375+(i//10)*95, 94, 75), char, lambda char=char: self.search_action(char), selected=i == modal['index'], small=True)
            self.text(470, 820, 'Toetsenbord: typ en druk Enter  ·  Afstandsbediening: pijltjes + OK', 20, MUTED, 1000)
        else:
            options = modal['options']
            index = modal['index']
            modal['offset'] = index//7*7
            if self.autoplay_at:
                self.text(470, 267, 'Volgende aflevering over '+str(max(1, int(self.autoplay_at-time.monotonic())+1))+' seconden…', 24, GOLD)
            self.focus = 'modal-'+str(index-modal['offset'])
            for i, (title, action) in enumerate(options[modal['offset']:modal['offset']+7]):
                selected = i+modal['offset'] == index
                self.button('modal-'+str(i), (470, 325+i*72, 1040, 60), title[:94], action, selected=selected, small=True)
            if not options:
                self.text(470, 350, 'Geen opties beschikbaar.', 24, MUTED)
        self.text(470, 866, '↑ ↓ Kiezen    OK Bevestigen    Terug Sluiten', 20, MUTED)
        # A playback canvas contains exactly the dialog, without an outer mat.
        dx,dy = (-144,-180) if self.playing else (113,0)
        for item in set(self.canvas.find_all())-existing:
            self.canvas.move(item, dx*self.sx, dy*self.sy)
        for button in self.buttons:
            x,y,w,h = button['box']
            button['box'] = (x+dx,y+dy,w,h)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.generation += 1
        if self.playing:
            # Preserve the final valid snapshot before the player is destroyed.
            self.save_progress()
        if self.native:
            self.play_pool.submit(self.native.close)
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.image_pool.shutdown(wait=True, cancel_futures=True)
        self.play_pool.shutdown(wait=True)
        # Tk images and callbacks must be released on Tk's thread, including
        # when display settings recreate the root window.
        self.images.clear()
        while not self.results.empty():
            self.results.get_nowait()
