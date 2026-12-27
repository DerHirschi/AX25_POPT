"""
R72 (Fehlersuche DEV-BBS, KOORDINATION release): bbs.cfg_apply gets the cfg.set rules from the net.

bbs_main is a NET_AREA: a forward partner's axip_add is a network endpoint (cfg/schema LOCAL_FIELDS), sf_pw_type a
secret by its name. Over cfg.set a remote admin needs a step-up for them and the endpoint raises a notice; the BBS
settings window saved the same over bbs.cfg_apply without either. Now net_admin.FACADE_ITEMS['bbs.cfg_apply'] gives
the rules what the command writes (bbs_ui_port_settings.cfg_items: '***' resolved as the command does).
Test addresses RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port_settings as ups
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from core.ui_port import commands, leaks, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused

REC = SimpleNamespace(account='MD5ADM', id=7)


def stored_cfg():
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BOX', regio='#NRW.DEU.EU', sysop='MD1ABC')
    partner = getNew_BBS_FWD_cfg()
    partner.update(dest_call='MD2BBS', regio='#NRW.DEU.EU', sf_pw_type='MD5', axip_add=('203.0.113.5', 10093))
    cfg['fwd_bbs_cfg'] = {'MD2BBS': partner}
    return cfg


class Case(unittest.TestCase):
    def setUp(self):
        self.stored = stored_cfg()
        p = mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', lambda: copy.deepcopy(self.stored))
        p.start()
        self.addCleanup(p.stop)
        self.cmd = COMMANDS['bbs.cfg_apply']

    def form(self, **partner):
        """ the window from the remote GUI: what cfg.get gave it ('***'), the partner changed by partner """
        cfg = leaks.redact(copy.deepcopy(self.stored))
        cfg['fwd_bbs_cfg']['MD2BBS'].update(partner)
        return {'cfg': cfg}

    def gate(self, args, step_up_on=True, step_up_ok=False, origin='net'):
        """ the step-up gate of the dispatch (commands._step_up_gate) as a remote admin meets it """
        with mock.patch.object(secret_gate, 'step_up_on', return_value=step_up_on), \
                mock.patch.object(secret_gate, 'step_up_ok', return_value=step_up_ok):
            commands._step_up_gate(REC, origin, 'admin', self.cmd, args)


class TestRegistered(Case):
    def test_the_rule_is_there(self):
        self.assertIn('bbs.cfg_apply', net_admin.FACADE_ITEMS)
        self.assertIn('bbs.cfg_apply', net_admin.ARG_RULES)

    def test_items_old_and_resolved_new(self):
        [(area, old, new)] = ups.cfg_items(self.form())
        self.assertEqual(area, 'bbs_main')
        self.assertEqual(old, self.stored)
        self.assertEqual(new, self.stored)                  # every '***' resolved: no change
        with self.assertRaises(TypeError):
            ups.cfg_items({'cfg': None})


class TestEndpoint(Case):
    """ a partner's AXIP address: step-up, and with it the notice """

    def test_refused_without_a_step_up(self):
        args = self.form(axip_add=('198.51.100.9', 10094))
        self.assertEqual(net_admin.step_up_need(self.cmd, args, REC), 'switch')
        with self.assertRaises(CommandRefused) as ctx:
            self.gate(args)
        self.assertIn(secret_gate.STEP_UP_REQUIRED, str(ctx.exception))

    def test_with_the_step_up_it_passes_and_the_notice_comes(self):
        args = self.form(axip_add=('198.51.100.9', 10094))
        self.gate(args, step_up_ok=True)                    # no CommandRefused
        notice = net_admin.plan_notice(self.cmd, args, REC)
        self.assertIsNotNone(notice)
        self.assertEqual(notice[0], 'remote_endpoint')
        self.assertIn('bbs_main.axip_add', notice[1])


class TestSecret(Case):
    def test_switching_the_forward_password_off_needs_a_step_up(self):
        args = self.form(sf_pw_type='OFF')
        self.assertEqual(net_admin.step_up_need(self.cmd, args, REC), 'switch')
        with self.assertRaises(CommandRefused):
            self.gate(args)
        self.gate(args, step_up_ok=True)


class TestFree(Case):
    def test_marks_and_harmless_fields_need_nothing(self):
        for args in (self.form(), dict(self.form(), cfg=dict(self.form()['cfg'], motd='Neu'))):
            self.assertEqual(net_admin.step_up_need(self.cmd, args, REC), '')
            self.assertIsNone(net_admin.plan_notice(self.cmd, args, REC))
            self.assertEqual(net_admin.refusal(self.cmd, 'net', 'admin', args, REC), '')
            self.gate(args)

    def test_local_is_free(self):
        self.gate(self.form(axip_add=('198.51.100.9', 10094)), origin='local')


if __name__ == '__main__':
    unittest.main()
