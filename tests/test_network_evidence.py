import json
from pathlib import Path
import tempfile
import time
import unittest
from mijntv.network_evidence import provider_dns_failed


class NetworkEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name)/'mijntv.db'
        self.log = self.database.parent/'network-diagnostics.log'
        self.now = time.time()

    def sample(self, ago=0, provider='ok', dns='ok', internet='ok'):
        stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.now-ago))
        data = {'checks': {'source': {'state': provider}, 'internet_dns': {'state': dns},
                           'internet_ip_1': {'state': internet}, 'internet_ip_2': {'state': internet}}}
        with self.log.open('a') as out:
            out.write(stamp+',000 network_sample '+json.dumps(data)+'\n')

    def test_failure_survives_recovered_dns_until_buffer_runs_out(self):
        self.sample(40, provider='dns_failed')
        self.sample(5)
        self.assertTrue(provider_dns_failed(self.database, self.now))

    def test_old_failure_and_stopped_monitor_do_not_force_backup(self):
        self.sample(100, provider='dns_failed')
        self.sample(5)
        self.assertFalse(provider_dns_failed(self.database, self.now))
        self.log.unlink()
        self.sample(40, provider='dns_failed')
        self.assertFalse(provider_dns_failed(self.database, self.now))

    def test_general_dns_or_internet_outage_is_not_provider_evidence(self):
        for dns, internet in [('dns_failed', 'ok'), ('ok', 'tcp_failed')]:
            self.log.unlink(missing_ok=True)
            self.sample(5, provider='dns_failed', dns=dns, internet=internet)
            self.assertFalse(provider_dns_failed(self.database, self.now))
        self.log.unlink()
        self.sample(20, provider='dns_failed')
        self.sample(5, dns='dns_failed')
        self.assertFalse(provider_dns_failed(self.database, self.now))

    def test_missing_corrupt_future_and_wrong_shapes_are_ignored(self):
        self.assertFalse(provider_dns_failed(self.database, self.now))
        self.log.write_text('broken network_sample {}\n')
        self.sample(-60, provider='dns_failed')
        self.assertFalse(provider_dns_failed(self.database, self.now))
        stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.now-5))
        with self.log.open('a') as out:
            out.write(stamp+',000 network_sample {"checks": null}\n')
        self.assertFalse(provider_dns_failed(self.database, self.now))
