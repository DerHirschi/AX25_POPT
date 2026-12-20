""" N18/7, KOORDINATION>BBS-10: the way out of the BBS is only a sysop alias; cliBOX adds its own lock
    (no exit while writing a mail, not for forward partners or BBS/NODE stations) and a PN note on return. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli_fake import make_cli
from test_cli_alias import FakeEngine, run


class TestBoxLocalExit(unittest.TestCase):
    def setUp(self):
        self.cfg = {'BOX': {'NODE': 'C MD2BOX'}}
        self.link = FakeEngine()
        self.p = patch('cfg.popt_config.POPT_CFG.get_cli_alias_cfg', create=True, side_effect=lambda: self.cfg)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def state(self, c, value):
        """ state_index is a read-only property: patch it on the class for this test """
        p = patch.object(type(c), 'state_index', new=property(lambda _self: value))
        p.start()
        self.addCleanup(p.stop)

    def box(self, call='MD1USR', fwd=()):
        c, sent = make_cli('BOX', call=call)
        c._port_handler = MagicMock()
        c._port_handler.get_routing_engine.return_value = self.link
        self.bbs = c._port_handler.get_bbs.return_value
        self.bbs.get_pms_cfg.return_value = {'fwd_bbs_cfg': {k: {} for k in fwd}}
        self.bbs.get_new_pn_count_by_call.return_value = 0
        c._to_call = call
        c.change_cli_state = MagicMock()
        return c, sent

    def test_alias_works_in_command_mode(self):
        c, _ = self.box()
        self.state(c, 1)
        self.assertEqual('', run(c, 'NODE'))
        self.assertEqual(['MD2BOX'], self.link.calls)

    def test_no_exit_while_writing(self):
        for state in (2, 8, 9):
            c, _ = self.box()
            self.state(c, state)
            self.assertIn('Not possible', run(c, 'NODE'))
        self.assertEqual([], self.link.calls)

    def test_not_for_forward_partner_or_bbs(self):
        c, _ = self.box(call='MD7BOX', fwd=('MD7BOX',))
        self.state(c, 1)
        self.assertIn('Not for BBS', run(c, 'NODE'))
        c, _ = self.box()
        self.state(c, 1)
        c.stat_identifier = SimpleNamespace(typ='NODE')
        self.assertIn('Not for BBS/NODE', run(c, 'NODE'))
        c, _ = self.box()
        self.state(c, 1)
        c._connection.bbs_connection = object()
        self.assertIn('Not possible', run(c, 'NODE'))
        self.assertEqual([], self.link.calls)

    def test_pn_note_only_if_new_mail_came(self):
        c, sent = self.box()
        self.state(c, 1)
        self.bbs.get_new_pn_count_by_call.return_value = 1
        run(c, 'NODE')
        self.bbs.get_new_pn_count_by_call.return_value = 3
        c.send_prompt()
        out = b''.join(sent)
        self.assertIn(b'3', out)
        self.assertEqual(1, out.count(b'BOX:'))
        sent.clear()
        c.send_prompt()                     # normal prompt later: no note again
        self.assertNotIn(b'BOX:', b''.join(sent))

    def test_no_note_without_new_mail(self):
        c, sent = self.box()
        self.state(c, 1)
        self.bbs.get_new_pn_count_by_call.return_value = 2
        run(c, 'NODE')
        c.send_prompt()
        self.assertNotIn(b'BOX:', b''.join(sent))


if __name__ == '__main__':
    unittest.main()
