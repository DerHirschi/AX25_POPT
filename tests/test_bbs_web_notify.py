"""System PN to the owner of a BBS-Web account (DEV-Web B-0230): texts, IP shortened, queue from the
web thread written by main_cron. Invented calls and RFC 5737/3849 addresses only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_web_notify as wn
from bbs.bbs_main import BBS


class TestTexts(unittest.TestCase):
    def test_activated_de(self):
        subject, body = wn.build_pn('web_activated', 'md3usr', dict(time='2026-12-20 23:10', ip='198.51.100.23',
                                                                     via='port 1'), 'de')
        self.assertEqual(subject, 'BBS-Web: Web-Zugang für MD3USR aktiviert')
        self.assertIn('198.51.100.x', body)
        self.assertNotIn('198.51.100.23', body)
        self.assertIn('port 1', body)
        self.assertIn('Sysop', body)

    def test_all_events_and_languages(self):
        for event in wn.EVENTS:
            for lang in ('de', 'en', 'nl', 'xx', None):
                subject, body = wn.build_pn(event, 'MD3USR', {}, lang)
                self.assertIn('MD3USR', subject)
                self.assertLessEqual(len(subject), 79)
        self.assertIsNone(wn.build_pn('web_hack', 'MD3USR', {}))

    def test_mask_ip(self):
        self.assertEqual(wn.mask_ip('203.0.113.200'), '203.0.113.x')
        self.assertEqual(wn.mask_ip('2001:db8:1:2::5'), '2001:0db8:0001:x')
        self.assertEqual(wn.mask_ip('not an ip'), '')
        self.assertEqual(wn.mask_ip(None), '')

    def test_no_line_injection(self):
        _s, body = wn.build_pn('web_pw_changed', 'MD3USR', dict(via='telnet\r\rNNNN\r/EX', time='x\ny'), 'en')
        self.assertNotIn('\r/EX', body)
        self.assertNotIn('\n', body)


class TestQueue(unittest.TestCase):
    def bbs(self):
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'BBS-Test: '
        bbs._web_pn_q = []
        bbs._web_pn_lock = threading.Lock()
        bbs._pms_cfg = {'user': 'MD1BBS'}
        bbs._own_bbs_address = 'MD1BBS.TEST'
        bbs._port_handler = mock.MagicMock()
        bbs._port_handler.get_userDB.return_value.get_entry.return_value = SimpleNamespace(Language=0)
        bbs.new_msg = mock.MagicMock(return_value=7)
        bbs.add_local_msg_to_fwd_by_id = mock.MagicMock()
        return bbs

    def test_queued_then_sent_by_cron(self):
        bbs = self.bbs()
        bbs.web_notify('MD3USR-2', 'web_activated', dict(ip='198.51.100.23'))
        bbs.new_msg.assert_not_called()                         # not in the web thread
        bbs._web_pn_task()
        msg = bbs.new_msg.call_args[0][0]
        self.assertEqual((msg['message_type'], msg['receiver'], msg['sender']), ('P', 'MD3USR', 'MD1BBS'))
        self.assertIn('Web-Zugang', msg['subject'])              # language of the user (DE)
        self.assertIn(b'198.51.100.x', msg['msg'])
        bbs.add_local_msg_to_fwd_by_id.assert_called_once_with(mid=7)
        self.assertEqual(bbs._web_pn_q, [])

    def test_queue_is_bounded_and_unknown_events_dropped(self):
        bbs = self.bbs()
        for _ in range(BBS.WEB_PN_Q_MAX + 5):
            bbs.web_notify('MD3USR', 'web_hack', {})
        self.assertEqual(len(bbs._web_pn_q), BBS.WEB_PN_Q_MAX)
        bbs._web_pn_task()
        bbs.new_msg.assert_not_called()

    def test_cron_without_queue_attribute(self):
        bbs = BBS.__new__(BBS)
        bbs._web_pn_task()                                      # old test objects: nothing happens


if __name__ == '__main__':
    unittest.main()
