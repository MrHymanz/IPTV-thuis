import threading
import unittest
from concurrent.futures import Future
from unittest.mock import Mock, patch
from mijntv.failback import PrimaryReturn, PrimaryProbe


class PrimaryReturnTests(unittest.TestCase):
    def setUp(self):
        self.hub=Mock();self.hub.mobile=None;self.hub.account_key.return_value='login';self.hub.occupied_accounts.return_value=set()
        self.manager=PrimaryReturn(self.hub);self.addCleanup(self.manager.close)
        self.manager.executor.shutdown(wait=False)
        self.manager.executor=Mock()
        self.future=Future();self.manager.executor.submit.return_value=self.future
        self.channel={'id':'one'}
        self.primary={'id':'p','account':'primary'};self.backup={'id':'b','account':'backup'}
        self.sources=[self.primary,self.backup]
        self.manager.started(self.channel,self.backup,100)

    def poll(self,now=3700):
        with patch('mijntv.failback.PrimaryProbe'):
            return self.manager.poll(self.channel,self.sources,'b',now)

    def test_waits_an_hour_and_switches_only_after_successful_validation(self):
        self.assertIsNone(self.poll(3699));self.manager.executor.submit.assert_not_called()
        self.assertIsNone(self.poll());self.assertIsNone(self.poll(3710))
        self.future.set_result(True)
        self.assertEqual(self.poll(3765),self.primary)

    def test_failure_leaves_backup_and_defers_next_probe_an_hour(self):
        self.poll();self.future.set_result(False)
        self.assertIsNone(self.poll(3765));self.assertEqual(self.manager.due,7365)
        self.poll(7364);self.assertEqual(self.manager.executor.submit.call_count,1)

    def test_busy_primary_is_never_preempted(self):
        self.hub.occupied_accounts.return_value={'login'}
        self.poll();self.manager.executor.submit.assert_not_called()
        self.assertEqual(self.manager.due,3760)

    def test_phone_starting_after_validation_still_prevents_switch(self):
        self.poll();self.future.set_result(True)
        self.hub.mobile={'key':'login','stop':Mock()}
        self.assertIsNone(self.poll(3765))
        self.assertEqual(self.manager.due,3825)
        self.hub.mobile['stop'].assert_not_called()

    def test_mobile_primary_usage_defers_check_without_preemption(self):
        self.hub.mobile={'key':'login','stop':Mock()}
        self.poll();self.manager.executor.submit.assert_not_called()
        self.hub.mobile['stop'].assert_not_called()
        self.hub.lock=threading.RLock()
        probe=PrimaryProbe(self.hub,self.channel,self.primary)
        self.assertFalse(probe.run());self.hub.acquire.assert_not_called()

    def test_zap_or_blocked_candidate_cannot_apply_old_probe_result(self):
        self.poll();self.future.set_result(True)
        self.sources=[self.backup]
        self.assertIsNone(self.poll(3765))
        self.manager.started({'id':'two'},self.backup,3800)
        self.assertIsNone(self.manager.poll(self.channel,[self.primary],'b',8000))

    def test_reopening_same_backup_does_not_reset_hour_but_primary_does(self):
        self.manager.started(self.channel,self.backup,200)
        self.assertEqual(self.manager.due,3700)
        self.manager.started(self.channel,self.primary,300)
        self.assertIsNone(self.manager.due)

    def test_changing_backup_variant_does_not_restart_the_hourly_primary_timer(self):
        self.manager.started(self.channel,{'id':'other-backup','account':'backup'},1200)
        self.assertEqual(self.manager.due,3700)
        self.assertEqual(self.manager.key,('one','other-backup'))

    def test_probe_does_not_open_busy_account(self):
        self.hub.lock=threading.RLock();self.hub.occupied_accounts.return_value={'login'}
        probe=PrimaryProbe(self.hub,self.channel,self.primary)
        self.assertFalse(probe.run());self.hub.acquire.assert_not_called()
