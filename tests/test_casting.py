import math
import queue
import time
import unittest
from unittest.mock import Mock, patch
from mijntv.casting import YouTubeReceiver, number, validate


class CastValidationTests(unittest.TestCase):
    def test_only_video_ids_and_supported_commands_are_accepted(self):
        self.assertEqual(validate({'command':'play','video':'BaW_jenozKc','position':12}), 'play')
        for value in ('https://example.test/video', '../secret', 'x', 'BaW_jenozKc;ls'):
            with self.assertRaises(ValueError):
                validate({'command':'play','video':value})
        with self.assertRaises(ValueError):validate({'command':'loadfile','url':'file:///etc/passwd'})

    def test_positions_and_volumes_are_finite_and_bounded(self):
        for value in (math.nan, math.inf, '12', None, True):
            with self.assertRaises(ValueError):number(value)
        self.assertEqual(number(-10),0)
        self.assertEqual(number(150,100),100)
        with self.assertRaises(ValueError):validate({'command':'volume','volume':{'level':50,'muted':'false'}})

    def test_invalid_and_expired_commands_cannot_reach_tv(self):
        receiver=YouTubeReceiver.__new__(YouTubeReceiver)
        receiver.root=Mock();receiver.handler=Mock(return_value=True);receiver.notify=Mock()
        receiver.commands=queue.Queue();receiver.closed=False;receiver.process=Mock()
        receiver.process.poll.return_value=None;receiver.send=Mock()
        receiver.commands.put((time.monotonic(),{'id':1,'command':'play','video':'file:///secret'}))
        receiver.commands.put((time.monotonic()-20,{'id':2,'command':'stop'}))
        receiver.poll()
        receiver.handler.assert_not_called()
        self.assertEqual(receiver.send.call_count,2)
        receiver.send.assert_any_call({'id':1,'result':False})
        receiver.send.assert_any_call({'id':2,'result':False})

    def test_pairing_codes_are_not_interpreted_as_text_commands(self):
        receiver=YouTubeReceiver.__new__(YouTubeReceiver)
        receiver.root=Mock();receiver.handler=Mock();receiver.notify=Mock()
        receiver.commands=queue.Queue();receiver.closed=False;receiver.process=Mock()
        receiver.process.poll.return_value=None;receiver.code=None
        for code in ('https://evil.test','123 456 789'):
            receiver.commands.put((time.monotonic(),{'event':'pairing','code':code}))
        receiver.poll()
        self.assertEqual(receiver.code,'123 456 789')
        receiver.notify.assert_called_once_with('pairing','123 456 789')


class CastRecoveryTests(unittest.TestCase):
    def receiver(self):
        receiver=YouTubeReceiver.__new__(YouTubeReceiver)
        receiver.root=Mock();receiver.notify=Mock();receiver.handler=Mock()
        receiver.commands=queue.Queue();receiver.closed=False;receiver.enabled=True
        receiver.ready=False;receiver.code=None;receiver.retry_delay=1;receiver.pair_requested=False
        receiver.process=Mock();receiver.process.poll.return_value=1
        return receiver

    def test_dead_process_retries_with_bounded_backoff(self):
        receiver=self.receiver()
        for attempt in range(10):
            receiver.poll()
            self.assertEqual(receiver.root.after.call_args.args[0], min(60,2**attempt)*1000)
        receiver.closed=True;receiver.root.reset_mock();receiver.poll()
        receiver.root.after.assert_not_called()

    def test_pairing_requested_during_reconnect_is_sent_after_ready(self):
        receiver=self.receiver();receiver.send=Mock()
        self.assertTrue(receiver.pair())
        receiver.send.assert_not_called()
        receiver.process.poll.return_value=None
        receiver.commands.put((time.monotonic(),{'event':'ready'}))
        receiver.poll()
        receiver.send.assert_called_once_with({'command':'pair'})
        self.assertTrue(receiver.ready)
        receiver.enabled=False
        self.assertFalse(receiver.pair())

    def test_restart_closes_old_pipes_and_drops_old_commands(self):
        receiver=self.receiver();receiver.start=Mock()
        old=receiver.process
        receiver.commands.put((time.monotonic(),{'command':'stop','id':1}))
        receiver.restart()
        old.stdin.close.assert_called_once();old.stdout.close.assert_called_once()
        self.assertTrue(receiver.commands.empty())
        receiver.start.assert_called_once()

    def test_closed_pipe_does_not_prevent_restart(self):
        receiver=self.receiver();receiver.start=Mock()
        receiver.process.stdin.close.side_effect=BrokenPipeError
        receiver.restart()
        receiver.start.assert_called_once()
        receiver.root.after.assert_called_once_with(100,receiver.poll)

    def test_failed_spawn_keeps_retrying_without_tv_restart(self):
        receiver=self.receiver();receiver.script='/receiver.mjs';receiver.work='/tmp'
        with patch('mijntv.casting.subprocess.Popen',side_effect=OSError):receiver.start()
        self.assertIsNone(receiver.process)
        receiver.poll()
        receiver.root.after.assert_called_once_with(1000,receiver.restart)
