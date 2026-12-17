"""Select the HDMI PCM actually associated with a connected monitor."""
import os
import re
import subprocess


def audio_device(preferred=None):
    configured = preferred if preferred and preferred != 'auto' else os.environ.get('IPTV_AUDIO_DEVICE', '')
    if configured != 'auto':
        return configured
    try:
        output = subprocess.run(['aplay', '-l'], capture_output=True, text=True,
                                timeout=5, check=True, env={**os.environ, 'LC_ALL':'C'}).stdout
        for line in output.splitlines():
            match = re.match(r'card \d+: ([\w-]+) \[.*?\], device \d+: HDMI (\d+) \[([^]]+)\]', line)
            if match and not re.fullmatch(r'HDMI\s*\d*', match[3]):
                # ALSA maps codec pins dynamically; ELD file suffixes are not PCM indices.
                return f'alsa/hdmi:CARD={match[1]},DEV={match[2]}'
    except (OSError, subprocess.SubprocessError):
        pass
    return ''


def audio_outputs():
    """Use stable ALSA card names; hardware device numbers differ from HDMI pins."""
    try:
        output = subprocess.run(['aplay', '-l'], capture_output=True, text=True,
                                timeout=5, check=True, env={**os.environ, 'LC_ALL':'C'}).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    devices = []
    for line in output.splitlines():
        match = re.match(r'card \d+: ([\w-]+) \[(.*?)\], device (\d+): (.*?) \[(.*?)\]', line)
        if not match:
            continue
        card, description, number, kind, name = match.groups()
        hdmi = re.fullmatch(r'HDMI (\d+)', kind)
        if hdmi:
            connected = not bool(re.fullmatch(r'HDMI\s*\d*', name))
            identifier = f'alsa/hdmi:CARD={card},DEV={hdmi[1]}'
            label = f'HDMI / DisplayPort {int(hdmi[1])+1} — {name} ({description})'
        else:
            connected = True
            identifier = f'alsa/plughw:CARD={card},DEV={number}'
            category = 'Analoog / AUX' if 'analog' in kind.lower() else 'USB-audio' if 'usb' in description.lower() or 'usb' in kind.lower() else 'Digitale audio' if 'digital' in kind.lower() or 'iec958' in kind.lower() else 'Audio'
            label = f'{category} — {name} ({description})'
        devices.append({'id':identifier, 'label':label, 'available':True, 'connected':connected})
    return devices


class Audio:
    def __init__(self, store):
        self.store = store

    def status(self):
        selected = self.store.setting('audio_device', 'auto')
        devices = [{'id':'auto', 'label':'Automatisch (standaarduitgang)', 'available':True, 'connected':True}]+audio_outputs()
        if selected not in {d['id'] for d in devices}:
            devices.append({'id':selected, 'label':'Eerder gekozen uitgang (nu niet beschikbaar)', 'available':False, 'connected':False})
        return {'selected':selected, 'devices':devices}

    def save(self, selected):
        if not isinstance(selected, str):
            raise ValueError('Kies een geldige geluidsuitgang.')
        devices = audio_outputs()
        if selected != 'auto' and selected not in {d['id'] for d in devices}:
            raise ValueError('Deze geluidsuitgang is nu niet beschikbaar. Vernieuw de lijst en kies opnieuw.')
        resolved = selected if selected != 'auto' else audio_device() or 'auto'
        with self.store.connect() as db:
            db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)',
                           [('audio_device',selected), ('audio_device_resolved',resolved)])
