"""
Lücken-Audit B33 (DEV-Core, PRIO 162 rest): mh_cfg.parm_rxq_days (days of the receive quality of Dire Wolf
stations in the MH list) was not settable from the net - the line of N172/N173 (a remote admin may do all a local
one may) wants it remote. A lower value deletes the days beyond it: user decision 30.12. (KOORDINATION, B33) no
step-up, only the notice and an audit line with old→new (net_admin.DATA_DROP_RULES['mh_cfg']). A higher or the same
value is free. Counter-check: without DATA_DROP_RULES['mh_cfg'] test_lower_days_notice_and_audit_no_step_up is red;
without remote=True in cfg/schema/mh.py test_settable_from_the_net is red. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_schema as S
from cfg.default_config import getNew_MH_cfg
from core.ui_port import commands, net_admin, secret_gate
from core.ui_port.commands import COMMANDS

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

    def test_lower_days_notice_and_audit_no_step_up(self):
        args = self.args(parm_rxq_days=30)
        self.assertEqual(net_admin.step_up_need(COMMANDS['cfg.set'], args, REC), '')
        self.gate(args)                                 # no step-up asked: through (user decision 30.12.)
        plan = net_admin.plan_notice(COMMANDS['cfg.set'], args, REC)
        self.assertEqual(plan[0], 'remote_protection_off')
        self.assertIn('mh_cfg.parm_rxq_days:90->30', plan[1])
        self.assertIn('deletes older data', plan[1])
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            net_admin.after_dispatch(COMMANDS['cfg.set'], args, REC, plan)
        sec.notice.assert_called_once()
        self.assertEqual(sec.notice.call_args.kwargs['severity'], 'warn')
        sec.audit.assert_called_once_with('gui', 'remote_protection_off', by='MD5ADM',
                                          keys=['mh_cfg.parm_rxq_days:90->30'])

    def test_step_up_rules_unchanged(self):
        self.assertNotIn('mh_cfg', net_admin.WIDEN_RULES)       # no new step-up rule (user decision 30.12.)
        self.assertEqual(net_admin.protection_off('mh_cfg', self.stored, dict(self.stored, parm_rxq_days=7)), [])

    def test_higher_same_and_left_out_are_free(self):
        for args in (self.args(parm_rxq_days=180), self.args(),
                     {'area': 'mh_cfg', 'value': {'parm_distance_alarm': 60}}):
            with self.subTest(args=args):
                self.assertEqual(net_admin.step_up_need(COMMANDS['cfg.set'], args, REC), '')
                self.assertIsNone(net_admin.plan_notice(COMMANDS['cfg.set'], args, REC))

    def test_as_the_mh_list_reads_it(self):
        # out of range or no number stored is the factory 90 (rx_quality.keep_days): 30 drops days, 90 not
        self.stored['parm_rxq_days'] = 'x'
        self.assertEqual(net_admin.data_drops('mh_cfg', self.stored, dict(self.stored, parm_rxq_days=30)),
                         ['mh_cfg.parm_rxq_days:90->30'])
        self.assertEqual(net_admin.data_drops('mh_cfg', self.stored, dict(self.stored, parm_rxq_days=90)), [])
        self.assertEqual(net_admin.data_drops('mh_cfg', {}, {'parm_rxq_days': 400}), [])   # 400 = 90
        self.assertEqual(net_admin.data_drops('bbs_main', {}, {}), [])                       # no rule: nothing

    def test_bad_form_and_broken_rule_notice(self):
        # in doubt the notice, never a step-up
        self.assertEqual(net_admin.data_drops('mh_cfg', self.stored, None), ['mh_cfg'])
        self.assertEqual(net_admin.data_drops('mh_cfg', self.stored, 'x'), ['mh_cfg'])
        with mock.patch('core.ext_process.rx_quality.keep_days', side_effect=RuntimeError('x')):
            args = self.args(parm_rxq_days=30)
            self.assertEqual(net_admin.data_drops('mh_cfg', self.stored, args['value']), ['mh_cfg'])
            self.assertEqual(net_admin.step_up_need(COMMANDS['cfg.set'], args, REC), '')
            self.assertEqual(net_admin.plan_notice(COMMANDS['cfg.set'], args, REC)[0], 'remote_protection_off')


if __name__ == '__main__':
    unittest.main()
