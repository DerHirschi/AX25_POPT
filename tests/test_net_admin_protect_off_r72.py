"""
R72 (Fehlersuche DEV-BBS, SECURITY>BBS-76 (b), KOORDINATION release): a protection switch turned off from the net.

A forward partner's axip_no_addr_strict (on: an AXIP partner without address and without password is refused,
bbs_fwd_partner) is neither an endpoint nor a secret by name: a remote admin turned it off over cfg.set and over
bbs.cfg_apply without a step-up and without a notice. net_admin.PROTECT_OFF: turning it off (True -> False, or the
key left out) needs the step-up and raises the notice remote_protection_off; turning it on stays free.
Test addresses RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.cfg_apply)
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from core.ui_port import commands, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused

REC = SimpleNamespace(account='MD5ADM', id=7)


def bbs_cfg(strict):
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BOX', regio='#NRW.DEU.EU', sysop='MD1ABC')
    partner = getNew_BBS_FWD_cfg()
    partner.update(dest_call='MD2BBS', regio='#NRW.DEU.EU', axip_no_addr_strict=strict)
    cfg['fwd_bbs_cfg'] = {'MD2BBS': partner}
    return cfg


class Case(unittest.TestCase):
    def setUp(self):
        self.stored = bbs_cfg(True)
        p = mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', lambda: copy.deepcopy(self.stored))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(self.stored)
                              if area == 'bbs_main' else {})
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def ways(new):
        """ the same change over both commands """
        return [(COMMANDS['cfg.set'], {'area': 'bbs_main', 'value': new}),
                (COMMANDS['bbs.cfg_apply'], {'cfg': new})]

    def gate(self, cmd, args, step_up_ok=False, origin='net'):
        with mock.patch.object(secret_gate, 'step_up_on', return_value=True), \
                mock.patch.object(secret_gate, 'step_up_ok', return_value=step_up_ok):
            commands._step_up_gate(REC, origin, 'admin', cmd, args)


class TestOff(Case):
    def test_off_needs_a_step_up_and_raises_the_notice(self):
        for new in (bbs_cfg(False), bbs_cfg(None)):
            for cmd, args in self.ways(new):
                with self.subTest(cmd=cmd.name, new=new['fwd_bbs_cfg']['MD2BBS']['axip_no_addr_strict']):
                    self.assertEqual(net_admin.step_up_need(cmd, args, REC), 'switch')
                    with self.assertRaises(CommandRefused) as ctx:
                        self.gate(cmd, args)
                    self.assertIn(secret_gate.STEP_UP_REQUIRED, str(ctx.exception))
                    self.gate(cmd, args, step_up_ok=True)
                    kind, text = net_admin.plan_notice(cmd, args, REC)
                    self.assertEqual(kind, 'remote_protection_off')
                    self.assertIn('bbs_main.fwd_bbs_cfg.MD2BBS.axip_no_addr_strict', text)

    def test_key_left_out_counts_as_off(self):
        new = bbs_cfg(True)
        del new['fwd_bbs_cfg']['MD2BBS']['axip_no_addr_strict']
        self.assertEqual(net_admin.protection_off('bbs_main', self.stored, new),
                         ['bbs_main.fwd_bbs_cfg.MD2BBS.axip_no_addr_strict'])

    def test_partner_removed_renamed_or_odd_form_counts_as_off(self):
        """ SECURITY>BBS-77: else 'remove the partner, add it again without the switch' passes """
        removed, renamed, odd = bbs_cfg(True), bbs_cfg(True), bbs_cfg(True)
        removed['fwd_bbs_cfg'] = {}
        renamed['fwd_bbs_cfg'] = {'MD3BBS': dict(renamed['fwd_bbs_cfg']['MD2BBS'], dest_call='MD3BBS',
                                                 axip_no_addr_strict=False)}
        odd['fwd_bbs_cfg'] = ['MD2BBS']
        for new in (removed, renamed, odd):
            for cmd, args in self.ways(new):
                with self.subTest(cmd=cmd.name, partners=new['fwd_bbs_cfg']):
                    self.assertEqual(net_admin.protection_off('bbs_main', self.stored, new),
                                     ['bbs_main.fwd_bbs_cfg.MD2BBS.axip_no_addr_strict'])
                    self.assertEqual(net_admin.step_up_need(cmd, args, REC), 'switch')
                    with self.assertRaises(CommandRefused):
                        self.gate(cmd, args)
                    kind, text = net_admin.plan_notice(cmd, args, REC)
                    self.assertIn(kind, ('remote_protection_off', 'remote_endpoint'))   # a partner gone: both
                    self.assertIn('MD2BBS.axip_no_addr_strict', text)

    def test_two_steps_delete_then_add_without_the_switch(self):
        """ SECURITY>BBS-78: step 1 (delete the partner with the switch on) is the gated one; step 2 then only adds
            a new partner and is free by itself - so the way round needs the step-up and raises the notice """
        deleted = bbs_cfg(True)
        deleted['fwd_bbs_cfg'] = {}
        for cmd, args in self.ways(deleted):
            with self.subTest(step=1, cmd=cmd.name):
                with self.assertRaises(CommandRefused):
                    self.gate(cmd, args)
                self.gate(cmd, args, step_up_ok=True)
                self.assertIn('MD2BBS.axip_no_addr_strict', net_admin.plan_notice(cmd, args, REC)[1])
        self.stored = deleted                               # step 1 done (with the step-up)
        for cmd, args in self.ways(bbs_cfg(False)):
            with self.subTest(step=2, cmd=cmd.name):
                self.assertEqual(net_admin.protection_off('bbs_main', self.stored, args.get('value') or
                                                          args.get('cfg')), [])

    def test_local_is_free(self):
        for cmd, args in self.ways(bbs_cfg(False)):
            self.gate(cmd, args, origin='local')


class TestOnAndUnchanged(Case):
    def test_on_and_unchanged_are_free(self):
        for stored, new in ((False, True), (True, True), (False, False)):
            self.stored = bbs_cfg(stored)
            for cmd, args in self.ways(bbs_cfg(new)):
                with self.subTest(cmd=cmd.name, stored=stored, new=new):
                    self.assertEqual(net_admin.step_up_need(cmd, args, REC), '')
                    self.assertIsNone(net_admin.plan_notice(cmd, args, REC))
                    self.gate(cmd, args)

    def test_a_partner_without_the_switch_on_may_go(self):
        self.stored = bbs_cfg(False)
        new = bbs_cfg(False)
        new['fwd_bbs_cfg'] = {}
        for cmd, args in self.ways(new):
            self.assertEqual(net_admin.step_up_need(cmd, args, REC), '')

    def test_other_areas_untouched(self):
        self.assertEqual(net_admin.protection_off('mqtt_cfg', {'axip_no_addr_strict': True}, {}), [])


if __name__ == '__main__':
    unittest.main()
