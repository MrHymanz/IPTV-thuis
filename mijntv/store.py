"""Playlist and favorite storage; only Python's standard library is required."""
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import uuid
import threading
import tempfile
import time
from .epg import PROGRAMME_VISIBLE
from .channel_match import compatible, favorite_number, ziggo_number, ZIGGO_EPGS
from contextlib import contextmanager
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

MAX_PLAYLIST = 512 * 1024 * 1024
MAX_LINE = 1024 * 1024
ATTR = re.compile(r'([\w-]+)\s*=\s*"([^"]*)"')


def logo_url(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ('http', 'https') and parsed.hostname and len(value) <= 4096:
            return value
    except ValueError:
        pass
    return ''


def xtream_playlist_url(server, username, password):
    """Build the standard Xtream M3U endpoint from separate login fields."""
    if any(not isinstance(value, str) or not value.strip() for value in (server, username, password)):
        raise ValueError('Vul het serveradres, de gebruikersnaam en het wachtwoord in.')
    if any(len(value) > 4096 or '\r' in value or '\n' in value for value in (server, username, password)):
        raise ValueError('Ongeldige IPTV-inloggegevens.')
    try:
        parsed = urlsplit(server.strip())
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or
                parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError()
        parsed.port  # Reject malformed port numbers without exposing input.
    except ValueError:
        raise ValueError('Geef alleen het http- of https-serveradres op, zonder inloggegevens of queryparameters.') from None
    path = parsed.path.rstrip('/')
    if path.endswith(('/get.php', '/player_api.php')):
        path = path.rsplit('/', 1)[0]
    query = urlencode({'username': username, 'password': password, 'type': 'm3u_plus', 'output': 'ts'})
    return urlunsplit((parsed.scheme, parsed.netloc, path + '/get.php', query, ''))


def stream_url(value):
    value = str(value).strip()
    # Kodi supports request headers after |, which must survive import.
    parsed = urlsplit(value.split('|', 1)[0])
    if parsed.scheme not in ('http', 'https', 'rtsp', 'rtmp', 'udp') or not parsed.netloc:
        raise ValueError('Geef een geldig streamadres op (http, https, rtsp, rtmp of udp).')
    if '\n' in value or '\r' in value:
        raise ValueError('Ongeldig streamadres.')
    return value


def iter_m3u(text):
    """Stable IDs exclude stream tokens. Exact identity duplicates are retained by occurrence."""
    pending, occurrences, count = None, {}, 0
    source = io.StringIO(text) if isinstance(text, str) else text
    lines = iter(lambda: source.readline(MAX_LINE + 1), '') if hasattr(source, 'readline') else iter(source)
    for line in lines:
        if len(line) > MAX_LINE:
            raise ValueError('Een regel in de M3U is groter dan 1 MB. Controleer het playlistformaat.')
        line = line.strip().lstrip('\ufeff')
        if line.startswith('#EXTINF:'):
            # A comma inside a quoted attribute is not the name delimiter.
            quoted = False
            delimiter = None
            for i, char in enumerate(line):
                if char == '"':
                    quoted = not quoted
                elif char == ',' and not quoted:
                    delimiter = i
                    break
            if delimiter is None:
                pending = None
                continue
            attributes = dict(ATTR.findall(line[:delimiter]))
            pending = (line[delimiter + 1:].strip()[:300], attributes)
        elif line and not line.startswith('#') and pending:
            name, attributes = pending
            pending = None
            try:
                url = stream_url(line)
            except ValueError:
                continue
            if not name:
                continue
            group = attributes.get('group-title', '')[:300]
            identity = json.dumps([attributes.get('tvg-id', ''), group, name], ensure_ascii=False)
            occurrence = occurrences.get(identity, 0)
            occurrences[identity] = occurrence + 1
            channel_id = hashlib.sha256((identity + ':' + str(occurrence)).encode()).hexdigest()[:32]
            count += 1
            yield (channel_id, name, group, url, attributes.get('tvg-id', ''), logo_url(attributes.get('tvg-logo', '')))
    if not count:
        raise ValueError('Geen geldige zenders gevonden. Upload een uitgebreide M3U-lijst met EXTINF-regels.')


def parse_m3u(text):
    """Convenience helper; database imports use the streaming iterator directly."""
    return list(iter_m3u(text))


class PlaylistTooLarge(ValueError):
    def __init__(self):
        super().__init__('De M3U is groter dan 512 MB.')


def copy_playlist(source, destination, length=None):
    """Copy bounded chunks to disk. Reject truncated uploads and over-limit downloads."""
    if length is not None and not 0 <= length <= MAX_PLAYLIST:
        raise PlaylistTooLarge()
    total = 0
    while length is None or total < length:
        chunk = source.read(min(1024 * 1024, length - total) if length is not None else 1024 * 1024)
        if not chunk:
            if length is not None and total != length:
                raise ValueError('Het uploaden is onderbroken. Probeer opnieuw.')
            break
        total += len(chunk)
        if total > MAX_PLAYLIST:
            raise PlaylistTooLarge()
        destination.write(chunk)
    destination.seek(0)
    return total


def fetch_playlist(url, directory=None, opener=None):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('Het M3U-adres moet een http- of https-adres zijn.')
    temporary = tempfile.TemporaryFile(mode='w+b', dir=directory)
    try:
        with (opener or urlopen)(Request(url, headers={'User-Agent': 'IPTV-thuis/0.1', 'Accept-Encoding': 'identity'}), timeout=90) as response:
            if urlsplit(response.geturl()).scheme not in ('http', 'https'):
                raise ValueError('Ongeldige omleiding.')
            size = response.headers.get('Content-Length')
            if size and int(size) > MAX_PLAYLIST:
                raise PlaylistTooLarge()
            copy_playlist(response, temporary, int(size) if size else None)
    except PlaylistTooLarge:
        temporary.close()
        raise
    except Exception:
        temporary.close()
        raise ValueError('De M3U kon niet worden opgehaald. Controleer adres, inloggegevens en netwerk.') from None
    return io.TextIOWrapper(temporary, encoding='utf-8-sig', errors='replace')


class Store:
    def __init__(self, directory):
        self.import_lock = threading.RLock()
        os.makedirs(directory, mode=0o700, exist_ok=True)
        self.path = os.path.join(directory, 'mijntv.db')
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS channels (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, group_name TEXT NOT NULL,
                    url TEXT NOT NULL, tvg_id TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS favorites (
                    id TEXT PRIMARY KEY, label TEXT NOT NULL, position INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS remembered_channels (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, group_name TEXT NOT NULL, epg_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS remembered_streams (id TEXT PRIMARY KEY, signature TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS favorite_epg (id TEXT PRIMARY KEY, epg_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS favorite_source (id TEXT PRIMARY KEY, source_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS blocked_sources (source_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS favorite_backups (
                    favorite_id TEXT NOT NULL, channel_id TEXT NOT NULL,
                    PRIMARY KEY(favorite_id,channel_id)
                );
                CREATE TABLE IF NOT EXISTS epg_programmes (
                    epg_id TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL, title TEXT NOT NULL,
                    PRIMARY KEY(epg_id,start)
                );
            ''')
            if 'logo' not in {row[1] for row in db.execute('PRAGMA table_info(channels)')}:
                db.execute("ALTER TABLE channels ADD COLUMN logo TEXT NOT NULL DEFAULT ''")
            indexed = db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND tbl_name='channels' AND sql LIKE '%trim(tvg_id)%'").fetchone()
            if not indexed:
                db.execute('CREATE INDEX IF NOT EXISTS channels_epg_lookup ON channels(trim(tvg_id))')
            from .backup import BackupAccount
            BackupAccount.create_tables(db)
            self._merge_favorites(db)
            self._remember_channels(db)
        os.chmod(self.path, 0o600)

    @staticmethod
    def _merge_favorites(db):
        # Keep favorites as the outer loop: scanning a cold, large catalog can exceed the boot timeout.
        db.execute("""INSERT OR IGNORE INTO favorite_epg SELECT f.id,trim(c.tvg_id)
                      FROM favorites f CROSS JOIN channels c ON c.id=f.id
                      WHERE trim(c.tvg_id)<>'' AND c.manual=0""")
        seen = {}
        rows = db.execute('''SELECT f.id,f.label,c.name,e.epg_id FROM favorites f LEFT JOIN favorite_epg e ON e.id=f.id
                             LEFT JOIN channels c ON c.id=f.id ORDER BY f.position,f.rowid''').fetchall()
        for row in rows:
            identity = (row['epg_id'], favorite_number(dict(row))) if row['epg_id'] else None
            if identity and identity in seen:
                canonical = seen[identity]
                db.execute('INSERT OR IGNORE INTO favorite_backups VALUES (?,?)', (canonical,row['id']))
                db.execute('INSERT OR IGNORE INTO favorite_backups SELECT ?,channel_id FROM favorite_backups WHERE favorite_id=?',
                           (canonical,row['id']))
                db.execute('DELETE FROM favorites WHERE id=?', (row['id'],))
                db.execute('DELETE FROM favorite_epg WHERE id=?', (row['id'],))
                db.execute('DELETE FROM favorite_backups WHERE favorite_id=?', (row['id'],))
            elif identity:
                seen[identity] = row['id']

    @staticmethod
    def _remember_channels(db):
        ids = {r[0] for r in db.execute('SELECT id FROM favorites')}
        ids.update(r[0] for r in db.execute('SELECT channel_id FROM favorite_backups'))
        epg = [r[0] for r in db.execute("SELECT DISTINCT epg_id FROM favorite_epg WHERE epg_id<>''")]
        rows = []
        if epg:
            rows.extend(db.execute('SELECT id,name,group_name,trim(tvg_id) FROM channels WHERE trim(tvg_id) IN ('+
                                   ','.join('?' for _ in epg)+')', epg).fetchall())
        for identifier in ids:
            row = db.execute('SELECT id,name,group_name,trim(tvg_id) FROM channels WHERE id=?', (identifier,)).fetchone()
            if row:
                if not row[3]:
                    saved=db.execute('SELECT epg_id FROM remembered_channels WHERE id=?',(identifier,)).fetchone()
                    if saved: row=tuple(row[:3])+(saved[0],)
                rows.append(row)
        db.executemany('INSERT OR REPLACE INTO remembered_channels VALUES (?,?,?,?)', rows)
        signatures=[]
        for row in rows:
            url=db.execute('SELECT url FROM channels WHERE id=?',(row[0],)).fetchone()
            if url:
                signatures.append((row[0],hashlib.sha256(url[0].encode()).hexdigest()))
        db.executemany('INSERT OR REPLACE INTO remembered_streams VALUES (?,?)',signatures)

    @staticmethod
    def _channel_name(name):
        # Only remove provider country prefixes and explicit quality suffixes.
        name = re.sub(r'^[A-Z]{2,3}\|\s*', '', name.upper())
        name = re.sub(r'\s*(?:FHD|UHD|HD|SD|4K|8K)(?:\s*[⁰¹²³⁴⁵⁶⁷⁸⁹ᶠᵖˢ]*)$', '', name)
        return re.sub(r'\s+', '', name)

    @classmethod
    def _restore_channel_identities(cls, db, table='channels'):
        if not re.fullmatch(r'channels(?:_import_[0-9a-f]{32})?', table):
            raise ValueError('Ongeldige catalogus.')
        remembered = db.execute('SELECT r.* FROM remembered_channels r LEFT JOIN favorites f ON f.id=r.id '
                                'ORDER BY f.position IS NULL,f.position,r.id').fetchall()
        groups = {}
        for old in remembered:
            if old['group_name'] not in groups:
                groups[old['group_name']] = db.execute(f'SELECT id,name,tvg_id,url FROM {table} WHERE group_name=?',
                                                       (old['group_name'],)).fetchall()
        existing={old['id'] for old in remembered if db.execute(f'SELECT 1 FROM {table} WHERE id=?',(old['id'],)).fetchone()}
        claimed, restored = set(existing), 0
        for old in remembered:
            if old['id'] in existing: continue
            candidates = [r for r in groups[old['group_name']] if r['id'] not in claimed
                          and (not old['epg_id'] or not r['tvg_id'].strip() or r['tvg_id'].strip() == old['epg_id'])]
            exact = [r for r in candidates if r['name'] == old['name']]
            if len(exact)>1:
                signature=db.execute('SELECT signature FROM remembered_streams WHERE id=?',(old['id'],)).fetchone()
                if signature:
                    same_stream=[r for r in exact if hashlib.sha256(r['url'].encode()).hexdigest()==signature[0]]
                    if len(same_stream)==1: exact=same_stream
            matches = exact or [r for r in candidates if cls._channel_name(r['name']) == cls._channel_name(old['name'])]
            if len(matches) != 1: continue
            row = matches[0]
            claimed.add(row['id'])
            db.execute(f'UPDATE {table} SET id=?,tvg_id=? WHERE id=?',
                       (old['id'],row['tvg_id'].strip() or old['epg_id'],row['id']))
            restored += 1
        return restored

    def repair_channel_identities(self):
        with self.import_lock, self.connect() as db:
            count = self._restore_channel_identities(db)
            self._merge_favorites(db)
            self._remember_channels(db)
            return count

    @contextmanager
    def connect(self, timeout=30):
        db = sqlite3.connect(self.path, timeout=timeout)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def setting(self, key, default=''):
        with self.connect() as db:
            row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            return row[0] if row else default

    def set_setting(self, key, value, timeout=30):
        with self.connect(timeout=timeout) as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (key, value))

    def cleanup_imports(self):
        """Recover staging tables after a killed process, before importing starts."""
        with self.import_lock, self.connect() as db:
            names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                     if re.fullmatch(r'(?:channels_(?:import|previous)|backup_import)_[0-9a-f]{32}', row[0])]
            db.execute('PRAGMA synchronous=NORMAL')
            db.execute('PRAGMA secure_delete=OFF')
            db.execute('PRAGMA cache_size=-32768')
            for name in names:
                db.execute(f'DROP TABLE "{name}"')
                db.commit()
            return len(names)

    @staticmethod
    def _validate_refresh(db, table):
        # A provider can return a valid, enormous VOD-only playlist during an
        # outage. Its size says nothing about the availability of live TV.
        expected, available = 0, 0
        rows=db.execute('SELECT f.id,c.id AS current_id,c.manual,e.epg_id,r.id AS remembered_id '
                        'FROM favorites f LEFT JOIN channels c ON c.id=f.id '
                        'LEFT JOIN favorite_epg e ON e.id=f.id '
                        'LEFT JOIN remembered_channels r ON r.id=f.id').fetchall()
        for row in rows:
            if row['manual'] or not (row['current_id'] or row['remembered_id'] or row['epg_id']): continue
            expected += 1
            found=db.execute(f'SELECT 1 FROM {table} WHERE id=?',(row['id'],)).fetchone()
            if not found and row['epg_id']:
                found=db.execute(f'SELECT 1 FROM {table} WHERE trim(tvg_id)=? LIMIT 1',(row['epg_id'],)).fetchone()
            available += bool(found)
        if expected and available * 2 < expected:
            logging.getLogger('mijntv.stream').warning('playlist_refresh_rejected favorites_expected=%s favorites_available=%s',expected,available)
            raise ValueError('De providerlijst mist te veel favoriete zenders. De vorige zenderlijst blijft behouden; verversen wordt later opnieuw geprobeerd.')

    def import_playlist(self, text, source='', *, protect_favorites=False):
        # Build in short transactions: favorites must remain writable while a
        # provider list with millions of entries is parsed. Swap table names
        # only after validation succeeds, preserving the original on failure.
        suffix = uuid.uuid4().hex
        staging, previous = 'channels_import_' + suffix, 'channels_previous_' + suffix
        count = 0
        with self.import_lock:
            try:
                with self.connect() as db:
                    db.execute(f'''CREATE TABLE {staging} (
                        id TEXT NOT NULL, name TEXT NOT NULL, group_name TEXT NOT NULL,
                        url TEXT NOT NULL, tvg_id TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0,
                        logo TEXT NOT NULL DEFAULT '')''')
                # Keep one writer open so closing each batch does not checkpoint
                # the WAL repeatedly. NORMAL applies only to this rebuildable import.
                with self.connect() as db:
                    db.execute('PRAGMA synchronous=NORMAL')
                    db.execute('PRAGMA cache_size=-32768')
                    db.execute('PRAGMA wal_autocheckpoint=4096')
                    batch = []
                    for row in iter_m3u(text):
                        batch.append(row)
                        count += 1
                        if len(batch) == 1000:
                            db.executemany(f'INSERT INTO {staging}(id,name,group_name,url,tvg_id,logo) VALUES (?,?,?,?,?,?)', batch)
                            db.commit()
                            batch.clear()
                    db.executemany(f'INSERT INTO {staging}(id,name,group_name,url,tvg_id,logo) VALUES (?,?,?,?,?,?)', batch)
                    # Build the ID index once after loading instead of updating
                    # random index pages for every row on a mechanical disk.
                    db.execute(f'CREATE UNIQUE INDEX {staging}_id ON {staging}(id)')
                    db.execute(f'CREATE INDEX {staging}_epg ON {staging}(trim(tvg_id))')
                    db.execute(f'CREATE INDEX {staging}_groups ON {staging}(group_name)')
                    self._remember_channels(db)
                    self._restore_channel_identities(db, staging)
                    if protect_favorites:
                        self._validate_refresh(db,staging)
                    db.execute(f'INSERT INTO {staging} SELECT * FROM channels WHERE manual=1')
                    db.execute(f'ALTER TABLE channels RENAME TO {previous}')
                    db.execute(f'ALTER TABLE {staging} RENAME TO channels')
                    db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('source', source))
                    db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('refreshed_at', str(time.time())))
                    self._merge_favorites(db)
                    self._remember_channels(db)
                return count
            finally:
                with self.connect() as db:
                    db.execute('PRAGMA synchronous=NORMAL')
                    db.execute('PRAGMA secure_delete=OFF')
                    db.execute('PRAGMA cache_size=-32768')
                    db.execute(f'DROP TABLE IF EXISTS {staging}')
                    db.execute(f'DROP TABLE IF EXISTS {previous}')

    def provider_playlist(self, source):
        from .xtream import is_xtream_source, live_playlist
        from .provider_endpoints import endpoints, ROLES
        role=next((role for role,key in ROLES.items() if self.setting(key)==source),None)
        opener=(lambda request,**kwargs:endpoints(self).open(request,role,opener=urlopen,**kwargs)) if role and endpoints(self).config(role)[1] else None
        try:
            return fetch_playlist(source, directory=os.path.dirname(self.path), **({'opener':opener} if opener else {}))
        except ValueError:
            if not is_xtream_source(source):
                raise
            # Also handles oversized or disabled M3U downloads for the main account.
            return live_playlist(source, **({'opener':opener} if opener else {}))

    def import_url(self, source):
        with self.provider_playlist(source) as text:
            return self.import_playlist(text, source)

    def import_file(self, stream, length):
        with tempfile.TemporaryFile(mode='w+b', dir=os.path.dirname(self.path)) as temporary:
            copy_playlist(stream, temporary, length)
            with io.TextIOWrapper(temporary, encoding='utf-8-sig', errors='replace') as text:
                return self.import_playlist(text)

    def refresh_source(self):
        source = self.setting('source')
        if not source:
            raise ValueError('Upload opnieuw een bestand of stel een M3U-adres in.')
        with self.provider_playlist(source) as text:
            with self.import_lock:
                if self.setting('source') != source:
                    raise ValueError('Het M3U-adres is ondertussen gewijzigd. De nieuwe instelling blijft behouden.')
                return self.import_playlist(text, source, protect_favorites=True)

    def catalog(self, search='', group='', offset=0, limit=100):
        where, args = ['1=1'], []
        if search:
            # Literal substring, including % and _, rather than wildcard input.
            where.append("(name LIKE ? ESCAPE '\\' OR group_name LIKE ? ESCAPE '\\')")
            term = '%' + search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
            args.extend([term, term])
        if group:
            where.append('group_name=?')
            args.append(group)
        clause = ' AND '.join(where)
        with self.connect() as db:
            count = db.execute('SELECT COUNT(*) FROM channels WHERE ' + clause, args).fetchone()[0]
            rows = db.execute('SELECT id,name,group_name,manual FROM channels WHERE ' + clause +
                              ' ORDER BY name COLLATE NOCASE,id LIMIT ? OFFSET ?', args + [limit, offset])
            return {'total': count, 'items': [dict(row) for row in rows]}

    def optimize_catalog(self):
        # One-time index construction runs after the startup grace period, never in Store.__init__.
        with self.import_lock, self.connect() as db:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND tbl_name='channels' AND sql LIKE '%(group_name)%'").fetchone()
            if not exists:
                db.execute('CREATE INDEX IF NOT EXISTS channels_group_lookup ON channels(group_name)')

    def groups(self):
        with self.connect() as db:
            return [row[0] for row in db.execute('SELECT DISTINCT group_name FROM channels ORDER BY group_name')]

    def channel_logo(self, channel_id):
        with self.connect() as db:
            row = db.execute('SELECT logo FROM channels WHERE id=?', (channel_id,)).fetchone()
            return row[0] if row else ''

    def backfill_favorite_logos(self):
        """Enrich existing favorites without rebuilding the large channel catalog."""
        source = self.setting('source')
        if not source:
            return 0
        remaining = {item['id'] for item in self.favorites()}
        found = []
        with fetch_playlist(source, directory=os.path.dirname(self.path)) as text:
            for channel_id, name, group, url, tvg_id, logo in iter_m3u(text):
                if channel_id in remaining:
                    if logo:
                        found.append((logo, channel_id))
                    remaining.remove(channel_id)
                    if not remaining:
                        break
        with self.import_lock, self.connect() as db:
            if self.setting('source') != source:
                raise ValueError('Het playlistadres is ondertussen gewijzigd.')
            db.executemany('UPDATE channels SET logo=? WHERE id=?', found)
        return len(found)

    def forget_source(self, favorite_id, source_id):
        with self.connect(timeout=0) as db:
            db.execute('DELETE FROM favorite_source WHERE id=? AND source_id=?', (favorite_id, source_id))

    def block_source(self, source_id):
        """Persist exclusions across playlist refreshes and source recovery."""
        with self.connect(timeout=0) as db:
            db.execute("INSERT OR IGNORE INTO blocked_sources VALUES (?)", (source_id,))
            db.execute("DELETE FROM favorite_source WHERE source_id=?", (source_id,))

    def remember_source(self, favorite_id, source_id):
        favorite = next((f for f in self.favorites(playback=True) if f['id'] == favorite_id), None)
        source = next((s for s in (favorite or {}).get('sources', []) if s['id'] == source_id), None)
        from .live_accounts import preferred
        if not source or source.get('account', 'primary') != preferred(self):
            return
        with self.connect(timeout=0) as db:
            db.execute('INSERT OR REPLACE INTO favorite_source VALUES (?,?)', (favorite_id, source_id))

    def favorites(self, playback=False):
        with self.connect() as db:
            rows = db.execute('''SELECT f.id,f.label,f.position,c.name,c.group_name,c.url,c.logo,
                                 COALESCE(e.epg_id,'') AS epg_id
                                 FROM favorites f LEFT JOIN channels c ON f.id=c.id
                                 LEFT JOIN favorite_epg e ON e.id=f.id ORDER BY f.position''').fetchall()
            keys = {row['epg_id'] for row in rows if row['epg_id']}
            if any(favorite_number(dict(row)) is not None for row in rows): keys.update(ZIGGO_EPGS)
            keys = sorted(keys)
            candidates = {}
            if keys:
                for row in db.execute('SELECT id,name,group_name,url,trim(tvg_id) AS epg_id FROM channels WHERE trim(tvg_id) IN ('+
                                      ','.join('?' for _ in keys)+') ORDER BY group_name,id', keys):
                    candidates.setdefault(row['epg_id'], []).append(dict(row))
            # Provider EPG IDs sometimes point at a different numbered channel.
            # Reuse the indexed candidate pool; never scan the full playlist here.
            ziggo_sources = {}
            for group in candidates.values():
                for candidate in group:
                    number = ziggo_number(candidate['name'])
                    if number is not None: ziggo_sources.setdefault(number, {})[candidate['id']] = candidate
            pins = {}
            for row in db.execute('SELECT favorite_id,channel_id FROM favorite_backups ORDER BY rowid'):
                pins.setdefault(row['favorite_id'], []).append(row['channel_id'])
            pinned_channels = {row['id']: dict(row) for row in db.execute('''
                SELECT c.id,c.name,c.group_name,c.url,trim(c.tvg_id) AS epg_id
                FROM favorite_backups p JOIN channels c ON c.id=p.channel_id''')}
            remembered = dict(db.execute('SELECT id,source_id FROM favorite_source').fetchall())
            blocked = {row[0] for row in db.execute('SELECT source_id FROM blocked_sources')}
            from .backup import BackupAccount
            backup = BackupAccount(self)
            from .account_health import usable
            usable_accounts={role:usable(self,role) for role in ('primary','backup')}
            from .live_accounts import preferred
            preferred_account = preferred(self)
            result = []
            for row in rows:
                item = dict(row)
                preferred = pins.get(item['id'], [])
                pool = {c['id']:c for c in candidates.get(item['epg_id'], [])}
                pool.update(ziggo_sources.get(favorite_number(item), {}))
                # Explicitly selected alternatives need not share an EPG ID.
                # Some providers leave it empty or use another identifier.
                pool.update({identifier: pinned_channels[identifier] for identifier in preferred
                             if identifier in pinned_channels})
                alternatives = [c for c in pool.values()
                                if c['id'] != item['id'] and (c['group_name'] != item['group_name']
                                                             or c['id'] in preferred)]
                alternatives.sort(key=lambda c: (preferred.index(c['id']) if c['id'] in preferred else len(preferred),
                                                  c['group_name'],c['id']))
                sources, used = [], set()
                primary = {'id':item['id'], 'name':item['name'], 'group_name':item['group_name'], 'url':item['url']}
                for source in [primary]+alternatives:
                    if source['url'] and source['url'] not in used:
                        used.add(source['url'])
                        sources.append(source)
                for source in sources:
                    source['account'] = 'primary'
                backup_sources, _ = backup.matches(db, item)
                for source in backup_sources:
                    if source['url'] not in used:
                        used.add(source['url'])
                        sources.append(source)
                sources=[source for source in sources if compatible(item,source) and source['id'] not in blocked
                         and usable_accounts.get(source['account'],True)]
                saved = remembered.get(item['id'])
                sources.sort(key=lambda source: (source['account'] != preferred_account, source['id'] != saved))
                item['available'] = bool(sources)
                item['source_count'] = len(sources)
                item['source_groups'] = list(dict.fromkeys(source['group_name'] for source in sources))
                if playback:
                    item['sources'] = sources
                    item['url'] = sources[0]['url'] if sources else ''
                else:
                    del item['url']
                    if item['logo']:
                        version = hashlib.sha256(item['logo'].encode()).hexdigest()[:12]
                        item['logo'] = '/api/logos/' + item['id'] + '?v=' + version
                result.append(item)
        guide = self.programmes()
        for item in result:
            item['epg'] = guide.get(item['id'], {'now': None, 'next': None})
        return result

    def programmes(self, now=None):
        now = time.time() if now is None else now
        result = {}
        with self.connect() as db:
            for kind, condition, direction in [('now', 'start<=? AND end>?', 'DESC'),
                                                ('next', 'start>?', 'ASC')]:
                arguments = (now, now) if kind == 'now' else (now,)
                rows = db.execute(f'''SELECT f.id,p.start,p.end,p.title FROM favorites f
                    LEFT JOIN channels c ON c.id=f.id
                    LEFT JOIN epg_programmes p ON p.rowid=(SELECT p.rowid FROM epg_programmes p
                       WHERE epg_id=COALESCE((SELECT epg_id FROM favorite_epg WHERE id=f.id),trim(c.tvg_id)) AND {condition} AND {PROGRAMME_VISIBLE} ORDER BY start {direction} LIMIT 1)''', arguments)
                for row in rows:
                    item = result.setdefault(row['id'], {'now': None, 'next': None})
                    if row['title'] is not None:
                        item[kind] = {'start': row['start'], 'end': row['end'], 'title': row['title']}
            # The provider's per-stream guide can be complete where XMLTV is not.
            # Read its cache only: rendering favourites must never do network I/O.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catchup_programmes'").fetchone():
                source = db.execute("SELECT value FROM settings WHERE key='source'").fetchone()
                signature = hashlib.sha256((source[0] if source else '').encode()).hexdigest()
                for channel_id, item in result.items():
                    if item['now'] is not None:
                        continue
                    rows = db.execute('''SELECT start,end,title FROM catchup_programmes
                        WHERE signature=? AND channel_id=? AND end>? ORDER BY start''',
                        (signature, channel_id, now)).fetchall()
                    current = next((row for row in reversed(rows) if row['start'] <= now), None)
                    upcoming = next((row for row in rows if row['start'] > now), None)
                    if current is not None:
                        item['now'] = dict(current)
                        item['next'] = dict(upcoming) if upcoming else None
        return result

    def add_favorite(self, channel_id, label=''):
        with self.connect() as db:
            channel = db.execute('SELECT name,trim(tvg_id) AS epg_id,manual FROM channels WHERE id=?', (channel_id,)).fetchone()
            if not channel:
                raise ValueError('Deze zender bestaat niet meer in de lijst.')
            self.label(label or channel['name'])
            if channel['epg_id'] and not channel['manual']:
                matches = db.execute('''SELECT f.id,f.label,c.name FROM favorites f
                    JOIN favorite_epg e ON e.id=f.id LEFT JOIN channels c ON c.id=f.id
                    WHERE e.epg_id=? ORDER BY f.position''', (channel['epg_id'],)).fetchall()
                number = favorite_number({'label':label,'name':channel['name']})
                existing = next((row for row in matches if favorite_number(dict(row)) == number), None)
                if existing:
                    if existing['id'] != channel_id:
                        db.execute('INSERT OR IGNORE INTO favorite_backups VALUES (?,?)', (existing['id'],channel_id))
                    return
            position = db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM favorites').fetchone()[0]
            db.execute('INSERT OR IGNORE INTO favorites VALUES (?,?,?)',
                       (channel_id, self.label(label or channel[0]), position))
            self._merge_favorites(db)

    @staticmethod
    def label(value):
        if not isinstance(value, str) or not value.strip() or len(value) > 100:
            raise ValueError('Gebruik een zendernaam van 1 tot 100 tekens.')
        return value.strip()

    def rename(self, channel_id, label):
        with self.connect() as db:
            result = db.execute('UPDATE favorites SET label=? WHERE id=?', (self.label(label), channel_id))
            if not result.rowcount:
                raise ValueError('Favoriet niet gevonden.')

    def remove(self, channel_id):
        with self.connect() as db:
            db.execute('DELETE FROM favorites WHERE id=?', (channel_id,))
            db.execute('DELETE FROM favorite_epg WHERE id=?', (channel_id,))
            db.execute('DELETE FROM favorite_backups WHERE favorite_id=?', (channel_id,))
            db.execute('DELETE FROM favorite_source WHERE id=?', (channel_id,))
            db.execute('DELETE FROM channels WHERE id=? AND manual=1', (channel_id,))

    def reorder(self, ids):
        if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
            raise ValueError('Ongeldige volgorde.')
        with self.connect() as db:
            current = {row[0] for row in db.execute('SELECT id FROM favorites')}
            if len(ids) != len(set(ids)) or set(ids) != current:
                raise ValueError('De favorieten zijn gewijzigd. Ververs de pagina.')
            db.executemany('UPDATE favorites SET position=? WHERE id=?', enumerate(ids))

    def manual(self, label, url):
        label, url = self.label(label), stream_url(url)
        channel_id = 'manual-' + uuid.uuid4().hex
        with self.connect() as db:
            db.execute('INSERT INTO channels(id,name,group_name,url,tvg_id,manual) VALUES (?,?,?,?,?,1)', (channel_id, label, 'Handmatig', url, ''))
            position = db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM favorites').fetchone()[0]
            db.execute('INSERT INTO favorites VALUES (?,?,?)', (channel_id, label, position))
        return channel_id
