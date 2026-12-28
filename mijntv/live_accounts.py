"""Explicit live-TV preference; catalogue/VOD account identities stay unchanged."""


def preferred(store):
    value=store.setting('live_preferred_account','primary')
    return 'backup' if value=='backup' and store.setting('backup_source') else 'primary'


def other(role):
    return 'primary' if role=='backup' else 'backup'


def save(store, role):
    if role not in ('primary','backup'):
        raise ValueError('Kies een geldig live-tv-account.')
    if role=='backup':
        from .account_health import usable
        if not store.setting('backup_source') or not usable(store,'backup'):
            raise ValueError('Stel eerst een bruikbaar backupaccount in.')
    store.set_setting('live_preferred_account',role)
