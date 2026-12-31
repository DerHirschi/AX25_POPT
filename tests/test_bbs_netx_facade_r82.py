"""
NETX facades (bbs_netx.md 3.2, 6.4; SECURITY>BBS-133): bbs.netx_state (Q admin), bbs.netx_set (C admin, step-up
when a sharing switch goes on), bbs.netx_send_now (C admin, SELF_CHECKED). The BBS methods over apply_cfg, the
values of the K1 keys only, the audit, the step-up rule with its counter cases. Fake BBS, no DB, no Tk.
Invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)

import copy
import unittest
from unittest import mock

from core.ui_port import COMMANDS, QUERIES
from tests.test_bbs_pn_route import box, part

CFG = {'user': 'MD1BBS', 'fwd_bbs_cfg': {'MD2BBS': part(), 'MD3BBS': part(netx=True, netx_routes=True)}}


class TestSet(unittest.TestCase):
    def setUp(self):
        from bbs import bbs_main
        self.cfg = mock.MagicMock(get_BBS_cfg=mock.Mock(side_effect=lambda: copy.deepcopy(CFG)))
        patch = mock.patch.object(bbs_main, 'POPT_CFG', self.cfg)
        patch.start()
        self.addCleanup(patch.stop)
        self.b = box()
        self.b.apply_cfg = mock.Mock(return_value=(True, [], False))
        self.sec = mock.Mock()
        patch = mock.patch('core.security.get_security', return_value=self.sec)
        patch.start()
        self.addCleanup(patch.stop)

    def saved(self):
        return self.b.apply_cfg.call_args[0][0]

    def test_partner_key_saved_and_audited(self):
        self.assertEqual(self.b.netx_set('md2bbs', 'netx_links', True), (True, []))
        self.assertIs(self.saved()['fwd_bbs_cfg']['MD2BBS']['netx_links'], True)
        self.assertNotIn('netx_links', self.saved())
        self.sec.audit.assert_called_once_with('bbs', 'bbs_netx_set', call='MD2BBS', key='netx_links', value='True')

    def test_box_key(self):
        self.assertEqual(self.b.netx_set('', 'netx_change_quiet_min', 45), (True, []))
        self.assertEqual(self.saved()['netx_change_quiet_min'], 45)
        self.sec.audit.assert_called_once_with('bbs', 'bbs_netx_set', call='-', key='netx_change_quiet_min',
                                               value='45')

    def test_same_value_writes_nothing(self):
        self.assertEqual(self.b.netx_set('MD3BBS', 'netx', True), (True, []))
        self.b.apply_cfg.assert_not_called()
        self.sec.audit.assert_not_called()

    def test_only_the_key_forms(self):
        for call, key, value in (('MD2BBS', 'netx', 1), ('MD2BBS', 'netx', 'on'), ('MD2BBS', 'netx_interval', 'hourly'),
                                 ('', 'netx_change_quiet_min', 9), ('', 'netx_change_quiet_min', 241),
                                 ('', 'netx_change_quiet_min', True), ('', 'netx_change_quiet_min', 30.0),
                                 ('MD2BBS', 'netx_tell_ip_links', True),    # a box key with a call
                                 ('', 'netx', True),                         # a partner key without one
                                 ('MD2BBS', 'pn_fwd', False),                # no NETX key
                                 ('MD2BBS', 'netx_udb', 1),                  # R83 A6: built, 1 is no True
                                 ('MD9BBS', 'netx', True)):                  # no partner
            with self.subTest(call=call, key=key, value=value):
                with self.assertRaises(ValueError):
                    self.b.netx_set(call, key, value)
        self.b.apply_cfg.assert_not_called()

    def test_counter_valid_edges(self):
        for value in (10, 240):
            self.assertTrue(self.b.netx_set('', 'netx_change_quiet_min', value)[0])
        self.assertTrue(self.b.netx_set('MD2BBS', 'netx_interval', 'monthly')[0])
        self.assertTrue(self.b.netx_set('MD2BBS', 'netx_udb', True)[0])           # R83 A6: the kind is built

    def test_errors_pass_through_and_audit_never_breaks(self):
        self.b.apply_cfg.return_value = (False, [('x', 'bbs_err', 'y')], False)
        self.assertEqual(self.b.netx_set('MD2BBS', 'netx', True), (False, [('x', 'bbs_err', 'y')]))
        self.sec.audit.assert_not_called()
        self.b.apply_cfg.return_value = (True, [], False)
        self.sec.audit.side_effect = RuntimeError('off')
        with self.assertLogs('BBS', 'WARNING'):
            self.assertTrue(self.b.netx_set('MD2BBS', 'netx', True)[0])


class TestState(unittest.TestCase):
    def test_state_without_reader_and_sender(self):
        b = box(fwd_cfg=copy.deepcopy(CFG['fwd_bbs_cfg']))
        sid = mock.Mock(is_popt=lambda c: c == 'MD3BBS', popt_version=lambda c: (2, 128, 1),
                        get=lambda c: {'software': 'POPTBOX', 'version': '2.128.1'} if c == 'MD3BBS' else {})
        b.get_partner_sid = lambda: sid
        b._netx_box_key = lambda k: {'netx_tell_ip_links': False, 'netx_change_update': True,
                                     'netx_change_quiet_min': 30, 'route_auto': 0}[k]
        st = b.netx_state()
        self.assertEqual(st['box'], {'netx_tell_ip_links': False, 'netx_change_update': True,
                                     'netx_change_quiet_min': 30, 'wp_ask': False})     # R83 F5: off, fail closed
        self.assertEqual([p['call'] for p in st['partners']], ['MD2BBS', 'MD3BBS'])
        p2, p3 = st['partners']
        self.assertEqual((p2['popt'], p2['version'], p2['sendable']), (False, '', False))
        self.assertEqual((p3['popt'], p3['version'], p3['sendable']), (True, '2.128.1', True))
        self.assertEqual([(p['capable'], p['sid_known']) for p in (p2, p3)], [(False, False), (True, True)])
        self.assertIs(p3['keys']['netx_routes'], True)
        self.assertEqual((st['reader'], st['sender']), ({}, {}))
        self.assertNotIn('_netx_sender', b.__dict__)                 # the view builds nothing
        self.assertNotIn('axip', repr(st))
        self.assertEqual(p2['wp'], {'out': 'off', 'interval': 'daily', 'last': 0.0, 'rx': 0.0, 'ask_auto': False})

    def test_sender_counts_shown(self):
        """ SECURITY>BBS-133 KANN 1: ip_dropped, not_queued, no_seq visible """
        b = box(fwd_cfg={})
        b.get_partner_sid = lambda: mock.Mock(is_popt=lambda c: False)
        b._netx_box_key = lambda k: None
        b._netx_sender = mock.Mock(counts={'ip_dropped': 2, 'not_queued': 1, 'no_seq': 0})
        self.assertEqual(b.netx_state()['sender']['ip_dropped'], 2)


class TestFacade(unittest.TestCase):
    def test_registered(self):
        import bbs.bbs_ui_port_settings  # noqa: F401
        self.assertEqual((QUERIES['bbs.netx_state'].role, QUERIES['bbs.netx_state'].local_only), ('admin', True))
        for name in ('bbs.netx_set', 'bbs.netx_send_now'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)

    def test_args(self):
        from bbs import bbs_ui_port_settings as port
        from core.ui_port.jobs import JobFailed
        core = mock.Mock()
        core.get_bbs.return_value.netx_set.side_effect = ValueError('netx key: x')
        with self.assertRaises(JobFailed):
            port._netx_set(core, 'MD2BBS', 'x', True)
        with self.assertRaises(ValueError):
            port._netx_set(core, 'MD2 BBS', 'netx', True)
        core.get_bbs.return_value.netx_set.side_effect = None
        core.get_bbs.return_value.netx_set.return_value = (True, [])
        self.assertEqual(port._netx_set(core, '', 'netx_change_update', False), {'ok': True, 'errors': []})
        core.get_bbs.return_value.netx_set.assert_called_with('', 'netx_change_update', False)
        core.get_bbs.return_value.netx_send_now.return_value = 2
        self.assertEqual(port._netx_send_now(core, 'md3bbs'), 2)
        core.get_bbs.return_value.netx_send_now.assert_called_with('MD3BBS')


class TestNoStepUp(unittest.TestCase):
    def test_user_decision_no_step_up(self):
        """ user 29.12. (KOORDINATION>BBS-263/266): no step-up for a sharing switch - audit instead
            (tests/test_bbs_share_audit_r82.py); the command stays decided in the setter inventory """
        from core.ui_port import net_admin
        self.assertNotIn('bbs.netx_set', net_admin.STEP_UP_IF)
        self.assertNotIn('bbs.netx_set', net_admin.STEP_UP)
        self.assertIn('bbs.netx_set', net_admin.SELF_CHECKED)
        self.assertIn('bbs.netx_send_now', net_admin.SELF_CHECKED)


if __name__ == '__main__':
    unittest.main()
