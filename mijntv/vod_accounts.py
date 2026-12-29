"""One permitted catalogue, with account-scoped provider IDs and opt-in backup groups."""
import json
import re

from .catchup import Catchup
from .vod import VOD, PAGE_SIZE, identifier
from .vod_backup import BackupStore


PREFIX = 'backup:'


def split_key(key):
    value = str(key)
    return ('backup', identifier(value[len(PREFIX):])) if value.startswith(PREFIX) else ('primary', identifier(value))


def split_category(key):
    value=str(key)
    return ('backup',value[len(PREFIX):]) if value.startswith(PREFIX) else ('primary',value)


class SelectedBackupVOD(VOD):
    def selection(self, kind):
        value = super().selection(kind)
        return [] if value is None else value


class VODAccounts:
    def __init__(self, primary, backup=None):
        self.primary = primary
        self.backup = backup or SelectedBackupVOD(primary.store, Catchup(BackupStore(primary.store)))
        self.store = primary.store

    def __getattr__(self, name):
        return getattr(self.primary, name)

    def for_key(self, key):
        return self.backup if split_key(key)[0] == 'backup' else self.primary

    def configuration_for(self, key):
        return self.for_key(key).configuration()

    @staticmethod
    def native_key(key):return split_key(key)[1]

    @staticmethod
    def public_key(reference, key):
        return PREFIX+str(key) if str(reference).startswith(PREFIX) and not str(key).startswith(PREFIX) else str(key)

    def configurations(self):
        result = [self.primary.configuration()]
        try:
            config = self.backup.configuration()
            if config[2] != result[0][2]:result.append(config)
        except ValueError:
            pass
        return result

    def check(self, configuration):
        if not any(c == configuration for c in self.configurations()):
            raise ValueError('De providerinstellingen zijn gewijzigd. Open het aanbod opnieuw.')

    def close(self):
        self.primary.close();self.backup.close()

    def _backup_enabled(self, kind):
        try:
            return self.backup.configuration()[2] != self.primary.configuration()[2] and bool(self.backup.selection(kind))
        except ValueError:
            return False

    def settings(self, refresh=False):
        result = self.primary.settings(refresh)
        try:
            if self.backup.configuration()[2]==self.primary.configuration()[2]:
                raise ValueError('Het backupaccount gebruikt dezelfde configuratie als het hoofdaccount; dit aanbod staat al onder Hoofdaccount.')
            result['backup'] = dict(self.backup.settings(refresh), available=True)
        except ValueError as error:
            result['backup'] = {'available':False, 'notice':str(error), 'kinds':{}}
        return result

    def save_selection(self, selections):
        if not isinstance(selections, dict) or set(selections)-{'movie','series','backup'}:
            raise ValueError('Ongeldige categorieënselectie.')
        main = {k:selections[k] for k in ('movie','series') if k in selections}
        if 'backup' in selections and self.backup.configuration()[2]==self.primary.configuration()[2]:
            raise ValueError('Kies voor Backup een afzonderlijk account; de hoofdselectie blijft behouden.')
        # Validate both accounts before changing either selection.
        for vod, selected in [(self.primary, main), *([(self.backup,selections['backup'])] if 'backup' in selections else [])]:
            if not isinstance(selected,dict) or set(selected)!={'movie','series'}:raise ValueError('Sla films en series afzonderlijk op.')
            config=vod.configuration()
            with self.store.connect() as db:
                for kind, keys in selected.items():
                    allowed={r[0] for r in db.execute('SELECT id FROM vod_categories WHERE signature=? AND kind=?',(config[2],kind))}
                    if not isinstance(keys,list) or any(not isinstance(k,str) or k not in allowed for k in keys):raise ValueError('Onbekende categorie; haal de beheerlijst opnieuw op.')
        self.primary.save_selection(main)
        if 'backup' in selections:self.backup.save_selection(selections['backup'])

    def selection(self, kind):
        main=self.primary.selection(kind)
        if main is None:return None
        return main + ([PREFIX+k for k in self.backup.selection(kind)] if self._backup_enabled(kind) else [])

    def _encode(self, value):
        if isinstance(value,list):return [self._encode(v) for v in value]
        if not isinstance(value,dict):return value
        result={k:self._encode(v) for k,v in value.items()}
        for key in ('id','category','source_id'):
            if key in result and (str(result[key]).isdigit() or key=='category' and result[key] and not str(result[key]).startswith(PREFIX)):
                result[key]=PREFIX+str(result[key])
        if 'source_ids' in result:result['source_ids']=[PREFIX+str(k) if str(k).isdigit() else k for k in result['source_ids']]
        for key in ('cover','backdrop'):
            if isinstance(result.get(key),str) and result[key].startswith('/api/mobile/vod/cover?'):
                result[key]=re.sub(r'([?&]id=)([0-9]+)(?=&|$)',r'\1backup:\2',result[key])
        if 'source_name' in result:result['source_name']='Backup · '+result['source_name']
        result['account_role']='backup'
        return result

    def public(self, row, artwork_enabled=False):
        result=self.primary.public(row,artwork_enabled)
        result['signature']=row['signature'][:16]
        try:is_backup=row['signature']==self.backup.configuration()[2] and row['signature']!=self.primary.configuration()[2]
        except ValueError:is_backup=False
        return self._encode(result) if is_backup else result

    def _item(self, configuration, kind, key):
        role,raw=split_key(key);vod=self.for_key(key)
        if configuration!=vod.configuration():raise ValueError('Het provideraccount is gewijzigd. Open de titel opnieuw.')
        row=vod._item(configuration,kind,raw)
        if role=='primary':return row
        row=dict(row);row['id']=PREFIX+row['id'];row['category']=PREFIX+row['category']
        row['data']=json.dumps(self._encode(json.loads(row['data'])))
        return row

    def _route(self, method, kind, key, *args, **kwargs):
        role,raw=split_key(key);result=getattr(self.for_key(key),method)(kind,raw,*args,**kwargs)
        return self._encode(result) if role=='backup' else result

    def detail(self, kind, key, **kwargs):return self._route('detail',kind,key,**kwargs)
    def _detail(self, kind, key):return self._route('_detail',kind,key)
    def variants(self, kind, key, category=''):
        if category and split_category(category)[0]!=split_key(key)[0]:category=''
        return self._route('variants',kind,key,split_category(category)[1] if category else '')
    def playback(self, kind, key, signature, excluded=()):
        role,raw=split_key(key)
        excluded=[split_key(k)[1] for k in excluded if split_key(k)[0]==role]
        result=self._route('playback',kind,key,signature,excluded=excluded)
        result['account_role']=role
        return result
    def _playback(self, kind, key, signature):return self._route('_playback',kind,key,signature)
    def cover_url(self, kind, key):return self.for_key(key).cover_url(kind,split_key(key)[1])
    def backdrop_url(self, kind, key):return self.for_key(key).backdrop_url(kind,split_key(key)[1])
    def artwork_metadata(self, kind, key):return self.for_key(key).artwork_metadata(kind,split_key(key)[1])
    def source_result(self, kind, key, success):return self.for_key(key).source_result(kind,split_key(key)[1],success)
    def source_blocked(self, kind, key):return self.for_key(key).source_blocked(kind,split_key(key)[1])
    def block_source(self, kind, key, blocked):return self.for_key(key).block_source(kind,split_key(key)[1],blocked)

    def catalog(self, kind, category='', query='', offset=0, sort='title', **options):
        if not self._backup_enabled(kind):
            if str(category).startswith(PREFIX):raise ValueError('Deze backupcategorie is niet vrijgegeven.')
            return self.primary.catalog(kind,category,query,offset,sort,**options)
        role,raw=split_category(category) if category else ('primary','')
        main=self.primary.catalog(kind,raw if role=='primary' else '',query,0,sort,**options)
        backup=self.backup.catalog(kind,raw if role=='backup' else '',query,0,sort,**options)
        scopes=[];args=[];categories=[]
        for account,vod,page in [('primary',self.primary,main),('backup',self.backup,backup)]:
            categories.extend([dict(c,id=PREFIX+c['id'],name='Backup · '+c['name']) if account=='backup' else c for c in page['categories']])
            if category and account!=role:continue
            if page['requires_category']:continue
            where='signature=? AND kind=?';values=[vod.configuration()[2],kind]
            selected=vod.selection(kind)
            if selected is not None:
                where+=' AND category IN ('+','.join('?' for _ in selected)+')' if selected else ' AND 0';values+=selected
            if category:where+=' AND category=?';values.append(raw)
            scopes.append('('+where+')');args+=values
        where=' OR '.join(scopes) or '0'
        with self.store.connect() as db:
            db.create_function('imdb_rank',1,self.chart.ranker())
            rows,total,filters=self.discovery.query(db,where,args,query,sort,max(0,int(offset)),PAGE_SIZE,
                **options,kind=kind,preferred_signature=self.primary.configuration()[2])
            featured=self.primary.featured_rows(db,where,args,main['featured_day']) if not category and not query.strip() and not any(options.values()) else []
        items=[dict(self.public(r,bool(self.store.setting('tmdb_key'))),display_title=r['display_title'],variants_count=r['variant_count'],
                    year=r['discovery_year'],rating=str(r['group_rating'] or ''),duration=r['discovery_seconds']) for r in rows]
        if sort=='imdb250':
            for item,row in zip(items,rows):item['imdb_rank']=self.chart.ranker()(row['data'])
        return dict(main,items=items,total=total,offset=max(0,int(offset)),categories=categories,
                    featured=[self.public(r,bool(self.store.setting('tmdb_key'))) for r in featured],filter_options=filters,
                    requires_category=False,allowed_categories=self.selection(kind),loading=main['loading'] or backup['loading'],
                    notice=' '.join(dict.fromkeys(filter(None,[main['notice'] if self.primary.selection(kind)!=[] else '',backup['notice']]))))

    def artwork_candidates(self):
        yield from self.primary.artwork_candidates()
        if any(self._backup_enabled(k) for k in ('movie','series')):
            for signature,kind,key,asset,priority in self.backup.artwork_candidates():yield signature,kind,PREFIX+key,asset,priority

    def search_rows(self, db, kind, query):
        scopes=[];args=[]
        for vod in [self.primary,*([self.backup] if self._backup_enabled(kind) else [])]:
            config=vod.configuration();selected=vod.selection(kind)
            where,values='signature=? AND kind=?',[config[2],kind]
            if selected is not None:
                where+=' AND category IN ('+','.join('?' for _ in selected)+')' if selected else ' AND 0';values+=selected
            vod.discovery.ensure(db,config[2],kind,where,values)
            scopes.append('('+where+')');args+=values
        return self.discovery.query(db,' OR '.join(scopes),args,query,'title',0,12,kind=kind,
                                    preferred_signature=self.primary.configuration()[2])[0]
