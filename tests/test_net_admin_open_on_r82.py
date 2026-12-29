"""
SECURITY>BBS-134 MUSS 1 (BBS-557): the NETX sharing switches and wp_server go on from the net only with a step-up,
for every way - bbs.cfg_apply (the BBS settings window, also the WP / NETX and box dialogs), cfg.set on bbs_main and
bbs.netx_set (one list: net_admin.OPEN_ON). Off stays free; the reroute switches and the timing keys need nothing.
(a)-(g) of the post, (f) the counter test without OPEN_ON. Invented calls, RFC 5737 addresses only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from core.ui_port import leaks, net_admin
from core.ui_port.commands import COMMANDS

REC = SimpleNamespace(account='MD5ADM', id=7)
PARTNER_KEYS = ('netx', 'netx_routes', 'netx_links', 'netx_udb')
BOX_KEYS = ('netx_tell_ip_links', 'wp_server')


def stored_cfg():
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BOX', regio='#NRW.DEU.EU', sysop='MD1ABC')
    partner = getNew_BBS_FWD_cfg()
    partner.update(dest_call='MD2BBS', regio='#NRW.DEU.EU', axip_add=('203.0.113.5', 10093))
    cfg['fwd_bbs_cfg'] = {'MD2BBS': partner}
    return cfg


class Case(unittest.TestCase):
    def setUp(self):
        import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.cfg_apply / bbs.netx_set)
        self.stored = stored_cfg()
        p = mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', lambda: copy.deepcopy(self.stored))
        p.start()
        self.addCleanup(p.stop)
        self.cmd = COMMANDS['bbs.cfg_apply']

    def form(self, partner=None, rename=None, add=None, **box):
        cfg = leaks.redact(copy.deepcopy(self.stored))
        cfg['fwd_bbs_cfg']['MD2BBS'].update(partner or {})
        if rename:
            cfg['fwd_bbs_cfg'][rename] = cfg['fwd_bbs_cfg'].pop('MD2BBS')
        if add:
            new = getNew_BBS_FWD_cfg()
            new.update(dest_call=add, regio='#NRW.DEU.EU', netx=True)
            cfg['fwd_bbs_cfg'][add] = new
        cfg.update(box)
        return {'cfg': cfg}

    def need(self, args):
        return net_admin.step_up_need(self.cmd, args, REC)


class TestOpenOn(Case):
    def test_a_each_key_off_to_on(self):
        for key in PARTNER_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.need(self.form(partner={key: True})), 'switch')
        for key in BOX_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.need(self.form(**{key: True})), 'switch')

    def test_b_new_partner_with_netx_on(self):
        self.assertEqual(self.need(self.form(add='MD3BBS')), 'switch')

    def test_c_renamed_partner_with_netx_on(self):
        self.stored['fwd_bbs_cfg']['MD2BBS']['netx'] = True
        self.assertEqual(self.need(self.form()), '')                       # stays on: nothing
        self.assertEqual(self.need(self.form(rename='MD4BBS')), 'switch')  # the same partner under a new name

    def test_d_off_and_unchanged_on_are_free(self):
        for key in PARTNER_KEYS:
            self.stored['fwd_bbs_cfg']['MD2BBS'][key] = True
        for key in BOX_KEYS:
            self.stored[key] = True
        self.assertEqual(self.need(self.form()), '')
        for key in PARTNER_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.need(self.form(partner={key: False})), '')
        for key in BOX_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.need(self.form(**{key: False})), '')

    def test_e_timing_and_reroute_keys_are_free(self):
        self.assertEqual(self.need(self.form(partner={'netx_interval': 'monthly'})), '')
        for key, value in (('netx_change_quiet_min', 60), ('fwd_auto_reroute', True), ('noroute_reroute', True),
                           ('netx_change_update', False), ('noroute_block_days', 90)):
            with self.subTest(key=key):
                self.assertEqual(self.need(self.form(**{key: value})), '')

    def test_f_counter_without_open_on_a_is_red(self):
        with mock.patch.dict(net_admin.OPEN_ON, {'bbs_main': frozenset()}):
            self.assertEqual(self.need(self.form(partner={'netx': True})), '')
            self.assertEqual(self.need(self.form(wp_server=True)), '')

    def test_another_form_fails_closed(self):
        self.assertEqual(self.need(self.form(partner={'netx': 1})), 'switch')
        self.assertEqual(self.need(self.form(wp_server='on')), 'switch')
        self.stored['wp_server'] = 'on'                                     # unchanged: the save changes nothing
        self.assertEqual(self.need(self.form()), '')

    def test_cfg_set_on_bbs_main_too(self):
        new = copy.deepcopy(self.stored)
        new['fwd_bbs_cfg']['MD2BBS']['netx_links'] = True
        self.assertEqual(net_admin.protection_off('bbs_main', self.stored, new),
                         ['bbs_main.fwd_bbs_cfg.MD2BBS.netx_links'])

    def test_netx_set_uses_the_same_list(self):
        pred = net_admin.STEP_UP_IF['bbs.netx_set']
        for key in sorted(net_admin.OPEN_ON['bbs_main']):
            self.assertTrue(pred({'call': '', 'name': key, 'value': True}), key)
            self.assertFalse(pred({'call': '', 'name': key, 'value': False}), key)
        with mock.patch.dict(net_admin.OPEN_ON, {'bbs_main': frozenset()}):
            self.assertFalse(pred({'call': 'MD2BBS', 'name': 'netx', 'value': True}))     # one source


class TestImport(unittest.TestCase):
    def test_g_config_import_from_the_net_does_not_pass_by(self):
        """ cfg.import reads a file of the core's computer: from the net only with the switch 'remote system'
            (REMOTE_SYSTEM) and then a step-up each time (STEP_UP holds REMOTE_SYSTEM) - and the wizard 'bbs'
            runs dry through the cfg.set rules (WIZARD_DRY) """
        import core.ui_port.cfg_transfer_port  # noqa: F401
        self.assertIn('cfg.import', net_admin.REMOTE_SYSTEM)
        entry = COMMANDS['cfg.import']
        with mock.patch.object(net_admin, 'remote_system_on', return_value=False):
            reason = net_admin.refusal(entry, 'net', 'admin', {'path': '/x/popt_config.json', 'sections': None,
                                                               'modes': None, 'dry_run': False}, REC)
        self.assertTrue(reason)
        self.assertIn('cfg.import', net_admin.STEP_UP)
        self.assertEqual(net_admin.step_up_need(entry, {}, REC), 'switch')
        self.assertIn('bbs', net_admin.WIZARD_DRY)


if __name__ == '__main__':
    unittest.main()
