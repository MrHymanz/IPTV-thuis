"""Read bounded host diagnostics without doing DNS/network I/O in the TV thread."""
import json
from pathlib import Path
import time


def provider_dns_route(database, role='primary', now=None):
    """Return (unknown/exhausted/alternate, index) for a recent DNS incident.

    Keep the incident for 90s so buffered playback can consume its remaining
    data. Fresh general internet/DNS evidence is required before switching.
    """
    if not isinstance(database, (str, Path)) or role not in ('primary','backup'):
        return 'unknown',0
    now = time.time() if now is None else now
    try:
        with (Path(database).parent/'network-diagnostics.log').open('rb') as source:
            source.seek(0, 2)
            source.seek(max(0, source.tell()-65536))
            lines = source.read(65536).decode('utf-8', errors='replace').splitlines()
    except OSError:
        return 'unknown',0
    latest = None
    failed = False
    last_checks = {}
    key='source' if role=='primary' else 'backup_source'
    for line in reversed(lines):
        if ' network_sample ' not in line:
            continue
        try:
            sample = json.loads(line.split(' network_sample ', 1)[1])
            stamp=sample.get('sampled_at')
            if not isinstance(stamp,(int,float)) or isinstance(stamp,bool):
                stamp=time.mktime(time.strptime(line[:19], '%Y-%m-%d %H:%M:%S'))
            age=now-stamp
            if not 0 <= age <= 90:continue
            checks = sample['checks']
            if not isinstance(checks, dict) or not all(isinstance(v, dict) for v in checks.values()):
                continue
            internet_ok = (checks.get('internet_dns', {}).get('state') == 'ok' and
                           any(checks.get(k, {}).get('state') == 'ok' for k in ('internet_ip_1', 'internet_ip_2')))
            if latest is None:
                latest = age <= 30 and internet_ok
                last_checks=checks
            if internet_ok and checks.get(key, {}).get('state') == 'dns_failed':
                failed = True
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    if not latest or not failed:return 'unknown',0
    for index in range(1,4):
        if last_checks.get(key+'_alt_'+str(index),{}).get('state')=='ok':
            return 'alternate',index
    return 'exhausted',0


def provider_dns_failed(database, now=None):
    return provider_dns_route(database,now=now)[0]=='exhausted'
