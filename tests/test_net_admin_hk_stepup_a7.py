"""A7 housekeeping from the net (bbs_housekeeping.md 7, SECURITY>BBS-127/129, CORE>BBS-28, BBS>CORE-36): a remote
admin reaches bbs.hk_confirm and bbs.hk_run_now (no longer CORE_ONLY), but
  * bbs.hk_confirm (ends the dry run) always with the step-up (STEP_UP),
  * bbs.hk_run_now with the step-up when the run deletes for real (housekeeping on, dry run over; fail closed),
  * bbs_hk_cfg in bbs_main (bbs.cfg_apply, cfg.set, cfg.patch) with the step-up and the notice when the change
    deletes more (bbs_housekeeping.deletes_more through WIDEN_RULES['bbs_main']); the PROTECT_OFF switch of
    bbs_main (axip_no_addr_strict) still counts.
Counter-check: without WIDEN_RULES['bbs_main'] test_shorter_lifetime_needs_step_up_and_notice is red.
Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port  # noqa: F401  (registers bbs.hk_confirm / bbs.hk_run_now)
import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.cfg_apply)
from cfg.default_config import getNew_BBS_cfg
from core.ui_port import commands, leaks, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused

REC = SimpleNamespace(account='MD5ADM', id=7)


def stored_cfg(**hk):
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BOX', regio='#NRW.DEU.EU', sysop='MD1ABC')
    cfg['bbs_hk_cfg'] = dict(cfg.get('bbs_hk_cfg') or {}, **hk)
    return cfg


class Case(unittest.TestCase):
    hk = {}

    def setUp(self):
        self.stored = stored_cfg(**self.hk)
        p = mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', lambda: copy.deepcopy(self.stored))
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(net_admin, '_stored',
                              side_effect=lambda area: copy.deepcopy(self.stored) if area == 'bbs_main' else {})
        q.start()
        self.addCleanup(q.stop)

    def gate(self, name, args, step_up_ok=False):
        with mock.patch.object(secret_gate, 'step_up_on', return_value=True), \
                mock.patch.object(secret_gate, 'step_up_ok', return_value=step_up_ok):
            commands._step_up_gate(REC, 'net', 'admin', COMMANDS[name], args)

    def form(self, **hk):
        cfg = leaks.redact(copy.deepcopy(self.stored))
        cfg['bbs_hk_cfg'] = dict(cfg['bbs_hk_cfg'], **hk)
        return {'cfg': cfg}


class TestReach(Case):
    def test_no_longer_core_only(self):
        for name in ('bbs.hk_confirm', 'bbs.hk_run_now'):
            self.assertNotIn(name, net_admin.CORE_ONLY)
        self.assertIn('bbs.hk_confirm', net_admin.STEP_UP)
        self.assertIn('bbs.hk_run_now', net_admin.STEP_UP_IF)

    def test_confirm_always_needs_step_up(self):
        self.assertEqual(net_admin.step_up_need(COMMANDS['bbs.hk_confirm'], {}, REC), 'switch')
        with self.assertRaises(CommandRefused):
            self.gate('bbs.hk_confirm', {})
        self.gate('bbs.hk_confirm', {}, step_up_ok=True)


class TestRunNowDryRun(Case):
    hk = {'hk_on': True, 'hk_dry_run': True}

    def test_dry_run_is_free(self):
        self.assertEqual(net_admin.step_up_need(COMMANDS['bbs.hk_run_now'], {}, REC), '')
        self.gate('bbs.hk_run_now', {})


class TestRunNowReal(Case):
    hk = {'hk_on': True, 'hk_dry_run': False}

    def test_real_deletes_need_step_up(self):
        self.assertEqual(net_admin.step_up_need(COMMANDS['bbs.hk_run_now'], {}, REC), 'switch')
        with self.assertRaises(CommandRefused):
            self.gate('bbs.hk_run_now', {})

    def test_fail_closed(self):
        with mock.patch('bbs.bbs_housekeeping.dry_run_over', side_effect=RuntimeError('x')):
            self.assertTrue(net_admin._hk_deletes({}))


class TestCfg(Case):
    hk = {'hk_pn_read_days': 90, 'hk_archive': True}

    def test_shorter_lifetime_needs_step_up_and_notice(self):
        args = self.form(hk_pn_read_days=10)
        self.assertEqual(net_admin.step_up_need(COMMANDS['bbs.cfg_apply'], args, REC), 'switch')
        with self.assertRaises(CommandRefused):
            self.gate('bbs.cfg_apply', args)
        notice = net_admin.plan_notice(COMMANDS['bbs.cfg_apply'], args, REC)
        self.assertEqual(notice[0], 'remote_protection_off')
        self.assertIn('bbs_main.bbs_hk_cfg.hk_pn_read_days', notice[1])

    def test_archive_off_and_dry_run_end_count(self):
        got = net_admin.protection_off('bbs_main', self.stored,
                                       dict(self.stored, bbs_hk_cfg=dict(self.stored['bbs_hk_cfg'],
                                                                         hk_archive=False, hk_dry_run=False)))
        self.assertIn('bbs_main.bbs_hk_cfg.hk_archive', got)
        self.assertIn('bbs_main.bbs_hk_cfg.hk_dry_run', got)

    def test_longer_lifetime_and_unchanged_are_free(self):
        for args in (self.form(), self.form(hk_pn_read_days=200)):
            self.assertEqual(net_admin.step_up_need(COMMANDS['bbs.cfg_apply'], args, REC), '')
            self.assertIsNone(net_admin.plan_notice(COMMANDS['bbs.cfg_apply'], args, REC))

    def test_bad_form_and_broken_rule_fail_closed(self):
        self.assertEqual(net_admin.protection_off('bbs_main', self.stored, dict(self.stored, bbs_hk_cfg='x')),
                         ['bbs_main.bbs_hk_cfg'])
        self.assertEqual(net_admin.protection_off('bbs_main', self.stored, None), ['bbs_main.bbs_hk_cfg'])
        with mock.patch('bbs.bbs_housekeeping.deletes_more', side_effect=RuntimeError('x')):
            self.assertEqual(net_admin.protection_off('bbs_main', self.stored, self.stored), ['bbs_main'])

    def test_cfg_set_and_patch_too(self):
        new = dict(self.stored, bbs_hk_cfg=dict(self.stored['bbs_hk_cfg'], hk_pn_read_days=10))
        self.assertTrue(net_admin.protection_off('bbs_main', self.stored, new))
        self.assertEqual(net_admin._cfg_step_up('cfg.set', {'area': 'bbs_main', 'value': new}), 'switch')

    def test_protect_off_switch_still_counts(self):
        old = dict(self.stored, axip_no_addr_strict=True)
        self.assertEqual(net_admin.protection_off('bbs_main', old, dict(old, axip_no_addr_strict=False)),
                         ['bbs_main.axip_no_addr_strict'])


if __name__ == '__main__':
    unittest.main()
