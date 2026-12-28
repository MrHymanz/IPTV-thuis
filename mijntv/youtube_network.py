"""An optional, device-local WAN proxy for YouTube extraction and video only."""
from urllib.parse import urlsplit, urlunsplit


def proxy_url(value):
    if value == '':
        return ''
    try:
        if not isinstance(value,str) or len(value)>1000 or any(c.isspace() or ord(c)<32 for c in value):
            raise ValueError()
        p=urlsplit(value)
        if (p.scheme!='http' or not p.hostname or p.username is not None or p.password is not None
                or p.path not in ('','/') or p.query or p.fragment or (p.port is not None and not 1<=p.port<=65535)):
            raise ValueError()
        return urlunsplit((p.scheme,p.netloc,'','',''))
    except (ValueError,TypeError):
        raise ValueError('Ongeldig YouTube-proxyadres. Gebruik alleen http://server:poort.') from None
