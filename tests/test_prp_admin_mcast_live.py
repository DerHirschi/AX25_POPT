import cli  # noqa: F401  (import order: avoids circular imports)
"""
MULTICAST>PRP-1: a remote GET/SET of mcast_cfg works on the MCast server's own copy, not on the last
saved one. Before, SET_CONFIG changed the stored copy and the hook (reinit_mcast_cfgs) reloaded the server
from it: members, channel moves and addresses since the last save were lost.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

from mcast_fake import McastEnv, mcast_cfg, IP_A, IP_B
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode, _cfg_decode


class _Cfg:
    """ the POPT_CFG part SET_CONFIG uses for mcast_cfg, backed by the McastCfgStore of McastEnv """
    def __init__(self, store):
        self.store = store
        self.saved = 0

    def get_CFG_by_key(self, key):
        return self.store.get() if key == 'mcast_cfg' else None

    def set_CFG_by_key(self, key, value):
        assert key == 'mcast_cfg', key
        self.store.set(copy.deepcopy(value))

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class PRPAdminMcastLiveTest(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)},
                                   channels={0: ['MD1AAA'], 1: []}))
        self.cfg = _Cfg(self.store)
        p = patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.core = SimpleNamespace(get_mcast_server=lambda: self.srv)
        root = SimpleNamespace(prp_rights=None, port_handler=self.core)
        handler = SimpleNamespace(prp_root=root, uid='MD1XXX:MD2XXX', has_admin_access=True,
                                  remote_logged_in=True)
        self.mod = AdminConfigModule(handler)
        # since the last save: a new member with a fixed address (sysop/SETAXIP), MD1AAA changed channel
        self.assertTrue(self.srv.set_member_ip('MD2BBB', (IP_B, 10094)))
        self.assertTrue(self.srv.move_member_to_channel('MD2BBB', 0))
        self.assertTrue(self.srv.move_member_to_channel('MD1AAA', 1))
        self.assertNotIn('MD2BBB', self.store.cfg['mcast_axip_list'])     # not saved yet

    def _req(self, **req):
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _set(self, key, value):
        return self._req(op='set', key=key, value=_cfg_encode(value))

    def _assert_runtime_kept(self):
        self.assertEqual(self.srv.get_member_channel('MD2BBB'), 0)
        self.assertEqual(self.srv.get_member_channel('MD1AAA'), 1)
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), (IP_B, 10094))
        self.assertTrue(self.srv.is_fixed('MD2BBB'))

    def test_set_one_field_keeps_members_channels_and_addresses(self):
        ret = self._set('mcast_cfg.mcast_welcome_text', 'Hallo')
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'))
        self._assert_runtime_kept()
        self.assertEqual(self.srv.get_mcast_cfgs()['mcast_welcome_text'], 'Hallo')
        # stored as well: the next start and the MCast tab see the same
        self.assertEqual(self.store.cfg['mcast_welcome_text'], 'Hallo')
        self.assertIn('MD2BBB', self.store.cfg['mcast_axip_list'])
        self.assertEqual(self.store.cfg['mcast_fixed_add'], ['MD2BBB'])
        self.assertEqual(self.cfg.saved, 1)

    def test_get_shows_the_running_state(self):
        ret = self._req(op='get', key='mcast_cfg')
        value = _cfg_decode(ret['value'])
        self.assertEqual(set(value['mcast_axip_list']), {'MD1AAA', 'MD2BBB'})
        ch = {str(k): v for k, v in value['mcast_ch_conf'].items()}
        self.assertEqual(ch['1']['ch_members'], ['MD1AAA'])
        ret = self._req(op='get', key='mcast_cfg.mcast_fixed_add')
        self.assertEqual(_cfg_decode(ret['value']), ['MD2BBB'])

    def test_whole_section_from_get_is_accepted(self):
        """ mcast_axip_list is local only: compared with the running state, the section the admin read
        back is unchanged (compared with the stored copy it was refused) """
        value = _cfg_decode(self._req(op='get', key='mcast_cfg')['value'])
        value['mcast_member_timeout'] = 30
        ret = self._req(op='set', key='mcast_cfg', value=_cfg_encode(value))
        self.assertEqual(ret['status'], 'ok', ret)
        self._assert_runtime_kept()
        self.assertEqual(self.srv.get_mcast_cfgs()['mcast_member_timeout'], 30)

    def test_without_server_the_stored_copy_is_used(self):
        self.core.get_mcast_server = lambda: None
        ret = self._set('mcast_cfg.mcast_welcome_text', 'Hallo')
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'restart'))
        self.assertEqual(self.store.cfg['mcast_welcome_text'], 'Hallo')
        self.assertNotIn('MD2BBB', self.store.cfg['mcast_axip_list'])

    def test_unreadable_server_state_falls_back_to_the_stored_copy(self):
        broken = SimpleNamespace(get_mcast_cfgs=lambda: 1 / 0, reinit_mcast_cfgs=lambda: None)
        self.core.get_mcast_server = lambda: broken
        ret = self._req(op='get', key='mcast_cfg.mcast_axip_list')
        self.assertEqual(set(_cfg_decode(ret['value'])), {'MD1AAA'})
