#!/usr/bin/env python3
"""Private host socket; passwords go only to ConnMan, never app files/argv/logs."""
import json
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import socket
import socketserver
import subprocess
import struct
import sys
import termios
import threading
import time

BASE = Path('/storage/iptv-thuis')
SERVICE = re.compile(r'^wifi_[a-zA-Z0-9_]{1,220}$')


def command(*args, timeout=8):
    try:
        return subprocess.run(['connmanctl', *args], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError('LibreELEC kon de netwerkopdracht niet uitvoeren.') from None


def parse_services(text):
    result = []
    for line in text.splitlines():
        match = re.match(r'^(.{3})\s*(.*?)\s+((?:wifi|ethernet)_[a-zA-Z0-9_]+)\s*$', line)
        if match:
            flags, name, key = match.groups()
            result.append(dict(id=key, name=name or 'Verborgen netwerk', type=key.split('_')[0],
                               connected=any(x in flags for x in 'OR'), saved='*' in flags,
                               secure=key.endswith(('_psk', '_ieee8021x', '_wep'))))
    return result


def status():
    tech = command('technologies')
    networks = parse_services(command('services'))[:40]
    for item in networks:
        if item['connected'] or item['type'] == 'wifi':
            info = command('services', item['id'])
            strength = re.search(r'Strength\s*=\s*(\d+)', info)
            address = re.search(r'Address\s*=\s*([0-9]+(?:\.[0-9]+){3})', info)
            item['strength'] = int(strength[1]) if strength else None
            item['address'] = address[1] if address else ''
    return dict(available=True, wifi_available='Type = wifi' in tech, networks=networks)


def connect(service, password):
    if not SERVICE.fullmatch(service):
        raise ValueError('Kies een wifi-netwerk uit de lijst.')
    if not isinstance(password, str) or len(password.encode()) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in password):
        raise ValueError('Ongeldig wifi-wachtwoord.')
    master, slave = pty.openpty()
    attrs = termios.tcgetattr(slave)
    attrs[3] &= ~termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH',24,120,0,0))
    # ConnMan's readline agent needs a real controlling terminal, including
    # when launched from the threaded systemd service. Avoid preexec_fn in
    # that threaded parent; the fresh interpreter attaches its tty then execs.
    # LibreELEC's interactive connmanctl can segfault in systemd's C.UTF-8
    # locale. Use C for this process only, preserving UTF-8 bytes through
    # readline instead of converting high-bit password characters to Meta keys.
    config = os.memfd_create('iptv-readline', os.MFD_CLOEXEC)
    os.write(config,b'set input-meta on\nset convert-meta off\nset output-meta on\n')
    os.lseek(config,0,os.SEEK_SET)
    try:
        process = subprocess.Popen([sys.executable, __file__, '--connman-agent'],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True, start_new_session=True,
            pass_fds=(config,), env=dict(os.environ, TERM='dumb', LANG='C', LC_ALL='C',
                                         INPUTRC='/proc/self/fd/'+str(config)))
    finally:
        os.close(config)
        os.close(slave)
    stage='agent-start'
    try:
        os.write(master, b'agent on\n')
        buffer, started, answered = '', False, False
        deadline = time.monotonic()+35
        while time.monotonic() < deadline:
            if not select.select([master], [], [], .25)[0]:
                continue
            data=os.read(master,4096)
            if not data:raise OSError(5,'agent closed')
            buffer += data.decode('utf-8', 'replace')
            buffer = buffer[-12000:]
            if 'Agent registered' in buffer and not started:
                os.write(master, ('connect '+service+'\n').encode());started=True;stage='verbinden';buffer=''
            clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', buffer)
            if re.search(r'(?:WISPr password|EAP username|Hidden SSID name|WPS PIN).*\?[^\n]*$', clean, re.I):
                raise ValueError('Dit netwerk vraagt aanvullende aanmelding. Stel dit netwerk via Kodi in.')
            if re.search(r'(?:Passphrase|Password)\?\s*$', clean, re.I) and not answered:
                os.write(master, (password+'\n').encode());answered=True;stage='wachtwoord-verstuurd';buffer=''
            if 'Connected '+service in buffer or 'Already connected' in buffer:
                return
            if 'Error ' in buffer or 'Failed ' in buffer or 'Retry (yes/no)' in buffer:
                raise ValueError('Verbinden mislukt. Controleer het wachtwoord en het wifi-bereik.')
        raise ValueError('Verbinden duurde te lang. Controleer het netwerk op de pc.')
    except OSError as error:
        # Never include terminal output: it may contain a typed passphrase.
        print('wifi_agent_closed stage='+stage+' errno='+str(error.errno)+' exit_code='+str(process.poll()),file=sys.stderr,flush=True)
        raise ValueError('De wifi-agent werd onverwacht gesloten ('+stage+'). Probeer opnieuw.') from None
    finally:
        process.terminate()
        try:process.wait(timeout=2)
        except subprocess.TimeoutExpired:process.kill();process.wait()
        os.close(master)


class Control:
    def __init__(self):
        self.lock = threading.Lock()
        self.job = {'state':'idle', 'message':''}

    def run(self, action, data):
        try:
            if action == 'scan':
                command('enable', 'wifi');command('scan', 'wifi', timeout=20)
                message = 'Wifi-netwerken bijgewerkt.'
            elif action == 'connect':
                connect(data['service'], data.get('password', ''))
                try:
                    command('config', data['service'], 'autoconnect', 'on')
                    message = 'Wifi verbonden en opgeslagen. Het beheeradres kan veranderd zijn; het actuele adres staat in het tv-zijmenu.'
                except ValueError:
                    message = 'Wifi verbonden; automatisch opnieuw verbinden kon niet worden ingesteld. Controleer dit via Kodi.'
            else:
                checks = {}
                for name, check in [('internet', lambda: socket.create_connection(('1.1.1.1',443),timeout=4).close()),
                                    ('dns', lambda: socket.getaddrinfo('example.com',443))]:
                    try:check();checks[name]=True
                    except OSError:checks[name]=False
                message = 'Internet: '+('bereikbaar' if checks['internet'] else 'niet bereikbaar')+' · DNS: '+('werkt' if checks['dns'] else 'mislukt')+'. Dit is een algemene test, geen garantie voor de IPTV-provider.'
            self.job = {'state':'done','message':message}
        except Exception as error:
            self.job = {'state':'error','message':str(error) if isinstance(error,ValueError) else 'De netwerkopdracht is mislukt.'}
        finally:self.lock.release()

    def request(self, data):
        action = data.get('action')
        if action == 'status':return dict(status(), job=self.job)
        if action not in ('scan','connect','test'):raise ValueError('Onbekende netwerkopdracht.')
        if action == 'connect':
            service = data.get('service','')
            if not isinstance(service,str) or not SERVICE.fullmatch(service):raise ValueError('Kies een wifi-netwerk uit de lijst.')
            if not any(n['id']==service for n in status()['networks']):raise ValueError('Dit wifi-netwerk is niet meer beschikbaar.')
            if service.endswith('_ieee8021x'):raise ValueError('Zakelijke wifi met gebruikersnaam of certificaat moet via Kodi worden ingesteld.')
            password = data.get('password','')
            if not isinstance(password,str) or len(password.encode()) > 128 or any(ord(c)<32 or ord(c)==127 for c in password):raise ValueError('Ongeldig wifi-wachtwoord.')
        if not self.lock.acquire(blocking=False):raise ValueError('Er loopt al een netwerkopdracht.')
        self.job = {'state':'working','message':'Netwerkopdracht wordt uitgevoerd…'}
        threading.Thread(target=self.run,args=(action,data),daemon=True).start()
        return {'accepted':True,'job':self.job}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(10)
        try:
            raw=self.rfile.readline(8193)
            if len(raw)>8192:raise ValueError('Aanvraag te groot.')
            data=json.loads(raw)
            if not isinstance(data,dict):raise ValueError('Ongeldige aanvraag.')
            result=self.server.control.request(data)
        except Exception as error:
            result={'error':str(error) if isinstance(error,ValueError) else 'Netwerkbeheer is tijdelijk niet beschikbaar.'}
        self.wfile.write(json.dumps(result).encode()+b'\n')


if __name__ == '__main__' and sys.argv[1:] == ['--connman-agent']:
    fcntl.ioctl(0,termios.TIOCSCTTY,0)
    os.execvp('connmanctl',['connmanctl'])


if __name__ == '__main__':
    os.umask(0o077)
    path=BASE/'host-network.sock'
    path.unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(str(path),Handler) as server:
        server.daemon_threads=True;server.control=Control();path.chmod(0o600)
        server.serve_forever()
