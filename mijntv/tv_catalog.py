"""Bounded TV catalogue cache; permissions and provider identity precede cache hits."""
from collections import OrderedDict
from concurrent.futures import Future
from copy import deepcopy
import threading
import time

from .vod import PAGE_SIZE


class TVCatalogCache:
    def __init__(self, services):
        self.services = services
        self.lock = threading.Lock()
        self.pages = OrderedDict()
        self.loading = {}
        self.library = None

    def scope(self):
        vod = self.services.vod
        configurations = vod.configurations()
        signature = tuple(c[2] for c in configurations)
        with vod.store.connect() as db:
            selections=[];stamps=[];details=[]
            for scope in signature:
                selection = db.execute('SELECT value FROM settings WHERE key=?', ('mobile_vod_selection:'+scope,)).fetchone()
                selections.append(selection[0] if selection else '')
                stamps.append(tuple((r['kind'], r['updated']) for r in db.execute(
                    'SELECT kind,updated FROM vod_meta WHERE signature=? ORDER BY kind', (scope,))))
                details.append(db.execute('SELECT max(updated) FROM vod_details WHERE signature=?', (scope,)).fetchone()[0])
            artwork = db.execute("SELECT value FROM settings WHERE key='tmdb_key'").fetchone()
        return signature, tuple(selections), bool(artwork and artwork[0]), tuple(stamps), tuple(details)

    def chunk(self, scope, kind, category, query, offset, sort, options):
        key = scope, kind, category, query, offset, sort, tuple(sorted(options.items()))
        with self.lock:
            cached = self.pages.get(key)
            if cached and time.monotonic() < cached[0]:
                self.pages.move_to_end(key)
                return deepcopy(cached[1])
            future = self.loading.get(key)
            owner = future is None
            if owner:
                future = self.loading[key] = Future()
        if not owner:
            return deepcopy(future.result())
        try:
            result = self.services.vod.catalog(kind, category, query, offset, sort, **options)
            ttl = 2 if result.get('loading') else 300
            with self.lock:
                self.pages[key] = time.monotonic()+ttl, deepcopy(result)
                while len(self.pages) > 16:
                    self.pages.popitem(last=False)
            future.set_result(result)
            return deepcopy(result)
        except Exception as error:
            future.set_exception(error)
            raise
        finally:
            with self.lock:
                self.loading.pop(key, None)

    def catalog(self, kind, category='', query='', offset=0, sort='title', limit=7, **options):
        if limit not in (7, 21):
            raise ValueError('Ongeldige grootte van het tv-overzicht.')
        names = ('genre', 'year', 'min_rating', 'length')
        if set(options)-set(names):
            raise ValueError('Onbekend overzichtsfilter.')
        options = {name: options.get(name, '') for name in names}
        scope = self.scope()
        offset = max(0, int(offset))
        base = offset//PAGE_SIZE*PAGE_SIZE
        page = self.chunk(scope, kind, category, query, base, sort, options)
        start = offset-base
        items = page['items'][start:start+limit]
        while len(items) < limit and base+PAGE_SIZE < page['total']:
            base += PAGE_SIZE
            following = self.chunk(scope, kind, category, query, base, sort, options)
            items += following['items'][:limit-len(items)]
        page.update(items=items, offset=offset, limit=limit)
        return page

    def snapshot(self):
        scope = self.scope()
        with self.lock:
            if self.library and self.library[0] == scope and time.monotonic() < self.library[1]:
                return deepcopy(self.library[2])
        result = self.services.library.snapshot()
        with self.lock:
            self.library = scope, time.monotonic()+10, deepcopy(result)
        return result

    def invalidate_library(self):
        with self.lock:
            self.library = None

    def clear(self):
        with self.lock:
            self.pages.clear()
            self.library = None
