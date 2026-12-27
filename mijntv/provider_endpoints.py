"""Account-bound alternate origins. DNS failover never changes account identity."""
import concurrent.futures
import hashlib
import json
import logging
import socket
import sqlite3
import ssl
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROLES = {'primary': 'source', 'backup': 'backup_source'}
MAX_ALTERNATES = 3
_manager_lock = threading.Lock()


def origin(value):
    p = urlsplit(value)
    if p.scheme not in ('http', 'https') or not p.hostname:
        raise ValueError('Gebruik een geldig HTTP- of HTTPS-serveradres.')
    port = p.port
    host = '['+p.hostname.lower()+']' if ':' in p.hostname else p.hostname.lower()
    if port and port != (443 if p.scheme == 'https' else 80):
        host += ':'+str(port)
    return p.scheme+'://'+host


def endpoint_config(source, raw):
    """Also usable by the independent host monitor (no account secrets returned)."""
    try:
        data = json.loads(raw or '{}')
        if data.get('signature') != hashlib.sha256(source.encode()).hexdigest():
            return []
        urls = data.get('urls')
        if not isinstance(urls, list) or len(urls)>MAX_ALTERNATES:
            return []
        base = origin(source)
        result = []
        for value in urls:
            p=urlsplit(value)
            if p.username is not None or p.password is not None or p.query or p.fragment or p.path not in ('','/'):
                return []
            clean=origin(value)
            if base.startswith('https:') and not clean.startswith('https:'):
                return []
            if clean!=base and clean not in result: result.append(clean)
        return result
    except (ValueError,TypeError,AttributeError):
        return []


def endpoints(store):
    role = getattr(store, 'role', None)
    base = store.store if isinstance(role,str) and role in (*ROLES,'recording') else store
    with _manager_lock:
        manager = getattr(base, '_provider_endpoints', None)
        if not isinstance(manager, ProviderEndpoints):
            manager = ProviderEndpoints(base)
            base._provider_endpoints = manager
        return manager


def role_for(store):
    role=getattr(store,'role',None)
    return role if isinstance(role,str) and role in (*ROLES,'recording') else 'primary'


def dns_error(error):
    while isinstance(error, URLError): error=error.reason
    return isinstance(error, socket.gaierror)


class ProviderEndpoints:
    def __init__(self, store):
        self.store=store
        self.lock=threading.RLock()
        self.routes={}
        self.retries={}
        self.configs={}

    def config(self, role):
        if not isinstance(role,str) or role not in ROLES: return '',[],''
        setting=ROLES[role];alternate='provider_endpoints:'+role
        if isinstance(getattr(self.store,'path',None),(str,Path)) and callable(getattr(self.store,'connect',None)):
            try:
                with self.store.connect(timeout=.1) as db:
                    values=dict(db.execute('SELECT key,value FROM settings WHERE key IN (?,?)',(setting,alternate)))
                source=values.get(setting,'');raw=values.get(alternate,'')
            except sqlite3.Error:
                # A playlist transaction must not block Tk's recovery handler.
                with self.lock:return self.configs.get(role,('',[],''))
        else:
            source=self.store.setting(setting);raw=self.store.setting(alternate)
        if not isinstance(source,str) or not source: result=('',[],'')
        else:
            try:result=(origin(source),endpoint_config(source,raw),hashlib.sha256(source.encode()).hexdigest())
            except ValueError:result=('',[],'')
        with self.lock:self.configs[role]=result
        return result

    def status(self):
        result={}
        for role in ROLES:
            base,urls,signature=self.config(role)
            with self.lock:route=self.routes.get(role,{})
            active=route.get('index',0) if route.get('signature')==signature and route.get('until',0)>time.monotonic() else 0
            result[role]={'configured':bool(base),'server':base,'urls':urls,'active_index':active}
        return result

    def save(self, role, urls):
        if not isinstance(role,str) or role not in ROLES: raise ValueError('Kies het hoofd- of backupaccount.')
        source=self.store.setting(ROLES[role])
        if not isinstance(source,str) or not source: raise ValueError('Stel eerst dit account in.')
        if isinstance(urls,str): urls=[line.strip() for line in urls.splitlines() if line.strip()]
        if not isinstance(urls,list) or len(urls)>MAX_ALTERNATES or any(not isinstance(u,str) or len(u)>1000 for u in urls):
            raise ValueError('Gebruik maximaal drie alternatieve serveradressen.')
        base=origin(source);normalized=[]
        for value in urls:
            if any(c.isspace() or ord(c)<32 or ord(c)==127 for c in value) or '\\' in value:
                raise ValueError('Gebruik een serveradres zonder spaties.')
            p=urlsplit(value)
            if p.username is not None or p.password is not None or p.query or p.fragment or p.path not in ('','/'):
                raise ValueError('Gebruik alleen het serveradres, zonder pad of inloggegevens.')
            clean=origin(value)
            if base.startswith('https:') and not clean.startswith('https:'):
                raise ValueError('Gebruik HTTPS-alternatieven voor dit HTTPS-account.')
            if clean!=base and clean not in normalized: normalized.append(clean)
        self.store.set_setting('provider_endpoints:'+role,json.dumps({'signature':hashlib.sha256(source.encode()).hexdigest(),'urls':normalized}))
        with self.lock:
            self.routes.pop(role,None)
            self.retries={key:value for key,value in self.retries.items() if key[0]!=role}
        return self.status()

    def candidates(self, address, role):
        base,urls,signature=self.config(role)
        try: requested=origin(address)
        except ValueError: requested=''
        if requested not in [base]+urls or not urls:return [(0,address)],signature
        p=urlsplit(address)
        return [(i,address if server==requested else urlunsplit((urlsplit(server).scheme,urlsplit(server).netloc,p.path,p.query,p.fragment)))
                for i,server in enumerate([base]+urls)],signature

    def route(self, address, role):
        """No DNS/network I/O: safe to use when handing an address to mpv."""
        candidates,signature=self.candidates(address,role)
        with self.lock:cached=self.routes.get(role,{})
        current=next((i for i,url in candidates if url==address),0)
        valid=cached.get('signature')==signature and cached.get('until',0)>time.monotonic() and not cached.get('exhausted')
        index=cached.get('index',current) if valid else current
        if not valid and len(candidates)>1:
            from .network_evidence import provider_dns_route
            state,alternate=provider_dns_route(self.store.path,role)
            if state=='alternate':index=alternate
        return next((url for i,url in candidates if i==index),address)

    def _remember(self, role, signature, index, exhausted=False):
        with self.lock:
            now=time.monotonic();previous=self.routes.get(role,{})
            until=previous.get('until',0) if (not exhausted and previous.get('signature')==signature
                  and previous.get('index')==index and not previous.get('exhausted')) else 0
            self.routes[role]={'signature':signature,'index':index,'until':until if until>now else now+90,'exhausted':exhausted}

    def exhausted(self, role):
        _,_,signature=self.config(role)
        with self.lock:cached=self.routes.get(role,{})
        return bool(cached.get('signature')==signature and cached.get('until',0)>time.monotonic() and cached.get('exhausted'))

    def retry_source(self, role, channel, source):
        """One same-source retry via another origin; never scan provider variants."""
        _,urls,signature=self.config(role)
        if not urls or self.exhausted(role): return False
        from .network_evidence import provider_dns_route
        with self.lock:cached=self.routes.get(role,{})
        cached_alternate=(cached.get('signature')==signature and cached.get('until',0)>time.monotonic() and cached.get('index',0)>0)
        if provider_dns_route(self.store.path,role)[0]!='alternate' and not cached_alternate:return False
        key=(role,channel);now=time.monotonic()
        with self.lock:
            self.retries={k:v for k,v in self.retries.items() if v>now}
            if key in self.retries:
                self._remember(role,signature,0,exhausted=True)
                return False
            self.retries[key]=now+90
        return True

    def open(self, request, role='primary', opener=None, **kwargs):
        opener=opener or urlopen
        address=request.full_url if isinstance(request,Request) else request
        base,aliases,_=self.config(role)
        try: matched=origin(address) in [base]+aliases
        except ValueError: matched=False
        if not matched:return opener(request,**kwargs)
        candidates,signature=self.candidates(address,role)
        preferred=self.route(address,role)
        candidates.sort(key=lambda item:item[1]!=preferred)
        incident=preferred!=address
        last=None
        deadline=time.monotonic()+8 if incident else None
        for position,(index,url) in enumerate(candidates):
            if deadline is not None and time.monotonic()>=deadline:break
            target=request
            if url!=address:
                target=Request(url,data=request.data,headers={k:v for k,v in request.header_items() if k.lower()!='host'},
                               method=request.get_method()) if isinstance(request,Request) else url
            try:
                options=dict(kwargs)
                if deadline is not None:
                    options['timeout']=min(kwargs.get('timeout',20),max(.5,(deadline-time.monotonic())/max(1,len(candidates)-position)))
                response=opener(target,**options)
            except HTTPError:
                raise  # A refused/expired login is not a DNS incident.
            except (URLError,OSError) as error:
                if not incident and not dns_error(error): raise
                if not incident:deadline=time.monotonic()+8
                incident=True;last=error
                logging.getLogger('mijntv.stream').info('provider_endpoint_retry account=%s endpoint_index=%s',role,index)
                continue
            if incident:
                # Short alternate-connect deadlines must not shorten the normal
                # read timeout of an established live stream.
                connection=getattr(getattr(getattr(response,'fp',None),'raw',None),'_sock',None)
                if isinstance(connection,socket.socket):connection.settimeout(kwargs.get('timeout',20))
                self._remember(role,signature,index)
                logging.getLogger('mijntv.stream').info('provider_endpoint_selected account=%s endpoint_index=%s',role,index)
            else:
                with self.lock:self.routes.pop(role,None)
            return response
        if incident:
            self._remember(role,signature,0,exhausted=True)
            logging.getLogger('mijntv.stream').info('provider_endpoint_exhausted account=%s',role)
        raise last or URLError('Provider niet bereikbaar.')

    def resolve(self, address, role):
        """For direct FFmpeg/mpv inputs, called only in playback worker threads."""
        candidates,signature=self.candidates(address,role)
        if len(candidates)<2:return address
        preferred=self.route(address,role)
        candidates.sort(key=lambda item:item[1]!=preferred)
        incident=preferred!=address
        last=None
        for index,url in candidates:
            p=urlsplit(url)
            try:socket.getaddrinfo(p.hostname,p.port or (443 if p.scheme=='https' else 80),type=socket.SOCK_STREAM)
            except socket.gaierror as error:incident=True;last=error;continue
            if incident:self._remember(role,signature,index)
            return url
        self._remember(role,signature,0,exhausted=True)
        raise URLError(last or 'Provider-DNS niet bereikbaar.')


    def test(self, role):
        if not isinstance(role,str) or role not in ROLES:raise ValueError('Kies een account.')
        base,urls,_=self.config(role)
        if not base:raise ValueError('Stel eerst dit account in.')
        def probe(url):
            p=urlsplit(url)
            try:
                connection=socket.create_connection((p.hostname,p.port or (443 if p.scheme=='https' else 80)),timeout=3)
                with connection:
                    if p.scheme=='https':
                        with ssl.create_default_context().wrap_socket(connection,server_hostname=p.hostname):pass
                return 'ok'
            except socket.gaierror:return 'dns_failed'
            except ssl.SSLError:return 'tls_failed'
            except OSError:return 'connection_failed'
        pool=concurrent.futures.ThreadPoolExecutor(max_workers=4)
        jobs=[pool.submit(probe,url) for url in [base]+urls]
        done,_=concurrent.futures.wait(jobs,timeout=8)
        result=[{'index':index,'state':job.result() if job in done else 'timeout'} for index,job in enumerate(jobs)]
        pool.shutdown(wait=False,cancel_futures=True)
        return {'role':role,'results':result}
