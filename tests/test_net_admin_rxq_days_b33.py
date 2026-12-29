"""
Lücken-Audit B33 (DEV-Core, PRIO 162 rest): mh_cfg.parm_rxq_days (days of the receive quality of Dire Wolf
stations in the MH list) was not settable from the net - the line of N172/N173 (a remote admin may do all a local
one may) wants it remote, with a step-up and a notice where the change drops data: a lower value deletes the days
beyond it (net_admin._mh_widened through WIDEN_RULES['mh_cfg']). A higher or the same value is free.
Counter-check: without WIDEN_RULES['mh_cfg'] test_lower_days_need_step_up_and_notice is red; without remote=True in
cfg/schema/mh.py test_settable_from_the_net is red. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_schema as S
from cfg.default_config import getNew_MH_cfg
from core.ui_port import commands, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused

REC = SimpleNamespace(account='MD5ADM', id=7)


class Case(unittest.TestCase):
    def setUp(self):
        self.stored = dict(getNew_MH_cfg(), parm_rxq_days=90)
        p = mock.patch.object(net_admin, '_stored',
                              side_effect=lambda area: copy.deepcopy(self.stored) if area == 'mh_cfg' else {})
        p.start()
        self.addCleanup(p.stop)

    def args(self, **kw):
        return {'area': 'mh_cfg', 'value': dict(self.stored, **kw)}

    def gate(self, args, step_up_ok=False):
        with mock.patch.object(secret_gate, 'step_up_on', return_value=True), \
                mock.patch.object(secret_gate, 'step_up_ok', return_value=step_up_ok):
            commands._step_up_gate(REC, 'net', 'admin', COMMANDS['cfg.set'], args)


class TestRemote(Case):
    def test_settable_from_the_net(self):
        allowed, refused, errors = S.check_remote_set('mh_cfg', dict(self.stored, parm_rxq_days=30), self.stored)
        self.assertEqual((refused, errors), ([], []))
        self.assertEqual(allowed['parm_rxq_days'], 30)

    def test_out_of_range_is_an_error(self):
        for value in (6, 366):
            with self.subTest(value=value):
                allowed, refused, errors = S.check_remote_set('mh_cfg', dict(self.stored, parm_rxq_days=value),
                                                              self.stored)
                self.assertIsNone(allowed)
                self.assertEqual([path for path, _ in errors], ['mh_cfg.parm_rxq_days'])

    def test_lower_days_need_step_up_and_notice(self):
        args = self.args(parm_rxq_days=30)
        self.assertEqual(net_admin.step_up_need(COMMANDS['cfg.set'], args, REC), 'switch')
        with self.assertRaises(CommandRefused):
            self.gate(args)
        self.gate(args, step_up_ok=True)                # with the step-up: through
        notice = net_admin.plan_notice(COMMANDS['cfg.set'], args, REC)
        self.assertEqual(notice[0], 'remote_protection_off')
        self.assertIn('mh_cfg.parm_rxq_days', notice[1])

    def test_higher_same_and_left_out_are_free(self):
        for args in (self.args(parm_rxq_days=180), self.args(),
                     {'area': 'mh_cfg', 'value': {'parm_distance_alarm': 60}}):
            with self.subTest(args=args):
                self.assertEqual(net_admin.step_up_need(COMMANDS['cfg.set'], args, REC), '')
                self.assertIsNone(net_admin.plan_notice(COMMANDS['cfg.set'], args, REC))

    def test_as_the_mh_list_reads_it(self):
        # out of range or no number stored is the factory 90 (rx_quality.keep_days): 30 drops days, 90 not
        self.stored['parm_rxq_days'] = 'x'
        self.assertEqual(net_admin.protection_off('mh_cfg', self.stored, dict(self.stored, parm_rxq_days=30)),
                         ['mh_cfg.parm_rxq_days'])
        self.assertEqual(net_admin.protection_off('mh_cfg', self.stored, dict(self.stored, parm_rxq_days=90)), [])
        self.assertEqual(net_admin.protection_off('mh_cfg', {}, {'parm_rxq_days': 400}), [])   # 400 = 90

    def test_bad_form_and_broken_rule_fail_closed(self):
        self.assertEqual(net_admin.protection_off('mh_cfg', self.stored, None), ['mh_cfg'])
        self.assertEqual(net_admin.protection_off('mh_cfg', self.stored, 'x'), ['mh_cfg'])
        with mock.patch('core.ext_process.rx_quality.keep_days', side_effect=RuntimeError('x')):
            self.assertEqual(net_admin.protection_off('mh_cfg', self.stored, dict(self.stored, parm_rxq_days=30)),
                             ['mh_cfg'])


if __name__ == '__main__':
    unittest.main()
