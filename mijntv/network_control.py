"""Use LibreELEC's private local network socket, never a container's own network manager."""
import json
import socket
from pathlib import Path


class NetworkControl:
    def __init__(self, path='/storage/iptv-thuis/host-network.sock'):
        self.path = Path(path)

    def request(self, action='status', **data):
        if not self.path.exists():
            if action=='status':return {'available':False,'networks':[], 'message':'Netwerkbeheer wordt beschikbaar na installatie van de LibreELEC-hostservice.'}
            raise ValueError('Netwerkbeheer is op deze installatie nog niet beschikbaar.')
        try:
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(25);client.connect(str(self.path))
                client.sendall(json.dumps(dict(data,action=action)).encode()+b'\n')
                with client.makefile('rb') as stream:result=json.loads(stream.readline(65537))
            if 'error' in result:raise ValueError(result['error'])
            return result
        except (OSError, json.JSONDecodeError):
            raise ValueError('De LibreELEC-netwerkservice reageert niet. Probeer opnieuw.') from None
