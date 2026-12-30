"""
KOORDINATION>GUI-308 (1): the dialog 'NETX exchange' shows the send state of bbs.netx_state (last whole run per kind,
a change update waiting) and offers 'Send now' (bbs.netx_send_now). Send now takes the core's saved config: shut
while no answer is there, while the dialog's NETX switches differ from the core's, while the settings window holds
unsaved input and for a partner that is not sendable. The answer stands in a line and the state is asked again.
BBS.netx_send_now writes one audit line (by, way, partner, runs). Calls MD<n>xxx only. Needs xvfb.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from gui.bbs_gui.bbs_settings import netx_model as nm
from gui.bbs_gui.bbs_settings.bbs_link import Request
from tests.test_gui_bbs_netx_t1_r79 import _Tab

ON = {'netx': True, 'netx_routes': True, 'netx_links': False, 'netx_udb': False, 'netx_interval': 'weekly'}
TS = 1_766_900_000.0


def tr(key):
    return {'bbs_netx_kind_routes': 'R', 'bbs_netx_kind_links': 'L', 'bbs_netx_not_yet': 'never',
            'bbs_netx_last_sent': 'last: {}', 'bbs_netx_change_waits': 'waits {}', 'bbs_netx_sent_n': '{} sent',
            'bbs_netx_sent_none': 'none', 'bbs_netx_send_failed': 'failed {}'}.get(key, key)


def partner(**kw):
    out = {'call': 'MD2BBS', 'capable': True, 'sid_known': True, 'sendable': True, 'keys': dict(ON),
           'kinds': {'routes': {'seq': 7, 'ts': TS}}, 'throttle': {}}
    out.update(kw)
    return out


def answer_of(entry):
    req = Request()
    req.finish(True, '', {'partners': [entry]})
    return req


class Model(unittest.TestCase):
    def test_lines(self):
        lines = nm.send_lines(partner(), tr, lambda ts: 'T')
        self.assertEqual(lines, ['last: R T, L never'])
        lines = nm.send_lines(partner(throttle={'last_change': TS}), tr, lambda ts: 'T')
        self.assertEqual(lines[1], 'waits T')
        self.assertEqual(nm.send_lines(None, tr, str), [])
        broken = partner(kinds={'routes': {'seq': True, 'ts': 'x'}, 'links': 'x'}, throttle={'last_change': True})
        self.assertEqual(nm.send_lines(broken, tr, lambda ts: 'T'), ['last: R never, L never'])
        udb = partner(keys=dict(ON, netx_udb=True))             # R83 A6: the user data only when on or once sent
        self.assertEqual(nm.send_lines(udb, lambda k: {'bbs_netx_kind_udb': 'U'}.get(k, tr(k)), lambda ts: 'T'),
                         ['last: R T, L never, U never'])

    def test_blocked(self):
        self.assertEqual(nm.send_blocked(None, True, True), 'bbs_netx_send_wait')
        self.assertEqual(nm.send_blocked(partner(), False, True), 'bbs_netx_send_save_first')
        self.assertEqual(nm.send_blocked(partner(), True, False), 'bbs_netx_send_save_first')
        self.assertEqual(nm.send_blocked(partner(sendable=False), True, True), 'bbs_netx_send_not_sendable')
        self.assertIsNone(nm.send_blocked(partner(), True, True))
        self.assertTrue(nm.same_netx(ON, dict(ON, wp_out='on')))
        self.assertFalse(nm.same_netx(ON, dict(ON, netx_links=True)))

    def test_answer_text(self):
        self.assertEqual(nm.sent_text(('ok', 2), tr), ('up', '2 sent'))
        self.assertEqual(nm.sent_text(('ok', 0), tr), ('down', 'none'))
        self.assertEqual(nm.sent_text(('ok', True), tr), ('down', 'none'))
        self.assertEqual(nm.sent_text(('err', 'no core'), tr), ('down', 'failed no core'))

    def test_texts_in_all_languages(self):
        from cfg.string_tab_gui_r82 import _FULL_GUI308
        for key, rows in _FULL_GUI308.items():
            self.assertEqual(len(rows), 11, key)
            self.assertTrue(all(isinstance(r, str) and r for r in rows), key)
            self.assertEqual({r.count('{}') for r in rows}, {rows[1].count('{}')}, key)


class Dialog(_Tab):
    def open_with(self, entry, sent=None, saved=True):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(ON)
        link = mock.Mock(query_then=mock.Mock(return_value=answer_of(entry)))
        if sent is not None:
            link.request = mock.Mock(return_value=sent)
        self.tab._link = link
        self.tab.reach_may_apply = lambda: saved
        return self.open()

    def test_state_line_and_button_open(self):
        dlg = self.open_with(partner())
        self.assertIn(dlg._tr('bbs_netx_kind_routes'), dlg._send_text.get())
        self.assertIn(dlg._tr('bbs_netx_not_yet'), dlg._send_text.get())
        self.assertFalse(dlg._btn_send.instate(['disabled']))
        self.assertEqual(dlg._send_hint.get(), '')

    def test_shut_without_answer(self):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(ON)
        self.tab._link = None
        dlg = self.open()
        self.assertTrue(dlg._btn_send.instate(['disabled']))
        self.assertFalse(dlg.send_now())

    def test_shut_while_the_switches_differ(self):
        dlg = self.open_with(partner())
        dlg._links.set(True)                        # not taken over yet
        self.assertTrue(dlg._btn_send.instate(['disabled']))
        self.assertEqual(dlg._send_hint.get(), dlg._tr('bbs_netx_send_save_first'))
        dlg._links.set(False)
        self.assertFalse(dlg._btn_send.instate(['disabled']))

    def test_shut_while_the_window_is_unsaved(self):
        dlg = self.open_with(partner(), saved=False)
        self.assertTrue(dlg._btn_send.instate(['disabled']))
        self.assertFalse(dlg.send_now())

    def test_shut_when_not_sendable(self):
        dlg = self.open_with(partner(sendable=False))
        self.assertTrue(dlg._btn_send.instate(['disabled']))
        self.assertEqual(dlg._send_hint.get(), dlg._tr('bbs_netx_send_not_sendable'))

    def test_send_now_asks_the_core_and_shows_the_answer(self):
        sent = Request()
        dlg = self.open_with(partner(), sent=sent)
        self.assertTrue(dlg.send_now())
        self.tab._link.request.assert_called_once_with('bbs.netx_send_now', call='MD2BBS')
        self.assertTrue(dlg.busy())
        self.assertTrue(dlg._btn_send.instate(['disabled']))
        self.assertFalse(dlg.send_now())            # once
        sent.finish(True, '', 2)
        dlg._sent(sent.poll())
        self.assertFalse(dlg._sending)
        self.assertIn(dlg._tr('bbs_netx_sent_n').format(2), dlg._send_hint.get())
        self.assertEqual(self.tab._link.query_then.call_count, 2)       # the state asked again

    def test_a_failed_send(self):
        dlg = self.open_with(partner(), sent=Request())
        dlg.send_now()
        dlg._sent(('err', 'refused'))
        self.assertIn('refused', dlg._send_hint.get())
        self.assertFalse(dlg._btn_send.instate(['disabled']))


class Audit(unittest.TestCase):
    """ BBS.netx_send_now: one audit line - by, way, partner, runs - also when nothing went """
    def _bbs(self, partners, sent):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._netx_partners = lambda: partners
        bbs.get_netx_sender = lambda: mock.Mock(send_now=mock.Mock(return_value=sent))
        bbs._netx_rows_of = bbs._netx_key_of = bbs._netx_send_pn = None
        return bbs

    def test_line(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            from core.ui_port.actor import running
            with running('MD5ABC (admin)'):
                self.assertEqual(self._bbs([('MD2BBS', {})], 2).netx_send_now('md2bbs'), 2)
        sec.audit.assert_called_once_with('bbs', 'bbs_netx_send_now', call='MD2BBS', by='MD5ABC (admin)',
                                          way='bbs.netx_send_now', runs=2, sendable=True)

    def test_line_when_not_sendable(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self.assertEqual(self._bbs([], 9).netx_send_now('MD3BBS'), 0)
        sec.audit.assert_called_once_with('bbs', 'bbs_netx_send_now', call='MD3BBS', by='system',
                                          way='bbs.netx_send_now', runs=0, sendable=False)

    def test_audit_failure_keeps_the_result(self):
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')):
            self.assertEqual(self._bbs([('MD2BBS', {})], 1).netx_send_now('MD2BBS'), 1)


if __name__ == '__main__':
    unittest.main()
