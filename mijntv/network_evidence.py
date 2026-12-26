"""Read bounded host diagnostics without doing DNS/network I/O in the TV thread."""
import json
from pathlib import Path
import time


def provider_dns_failed(database, now=None):
    """Keep a provider DNS failure for 90s, provided the monitor is still fresh.

    A successful subsequent DNS probe must not erase the incident before a
    buffered stream runs out. General DNS/internet failures are not evidence
    that switching accounts will help.
    """
    if not isinstance(database, (str, Path)):
        return False
    now = time.time() if now is None else now
    try:
        with (Path(database).parent/'network-diagnostics.log').open('rb') as source:
            source.seek(0, 2)
            source.seek(max(0, source.tell()-65536))
            lines = source.read(65536).decode('utf-8', errors='replace').splitlines()
    except OSError:
        return False
    latest = None
    failed = False
    for line in reversed(lines):
        if ' network_sample ' not in line:
            continue
        try:
            stamp = time.mktime(time.strptime(line[:19], '%Y-%m-%d %H:%M:%S'))
            age = now-stamp
            if not 0 <= age <= 90:
                continue
            sample = json.loads(line.split(' network_sample ', 1)[1])
            checks = sample['checks']
            if not isinstance(checks, dict) or not all(isinstance(v, dict) for v in checks.values()):
                continue
            internet_ok = (checks.get('internet_dns', {}).get('state') == 'ok' and
                           any(checks.get(k, {}).get('state') == 'ok' for k in ('internet_ip_1', 'internet_ip_2')))
            if latest is None:
                latest = age <= 30 and internet_ok
            if internet_ok and checks.get('source', {}).get('state') == 'dns_failed':
                failed = True
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    return bool(latest and failed)
