import cli  # noqa: F401  (import order: avoids circular imports)
"""
KOORDINATION R27: a remote SET of mcast_cfg reads the MCast server state (live_section), changes it,
stores it and reloads the server (reinit_mcast_cfgs). A member that registered in between was lost: the
reinit loaded the state read before. Now the SET holds the server's state lock (ax25Multicast.cfg_lock,
prp/prp_admin/cfg_apply.section_lock) from reading to the reinit; the registration waits and comes after.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import contextlib
import copy
import json
import threading
from types import SimpleNamespace
from unittest.mock import patch

from mcast_fake import McastEnv, mcast_cfg, IP_A, IP_C
from prp.prp_admin import cfg_apply
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode

JOIN_S = 0.5        # how long the SET waits for the concurrent registration inside its window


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


class McastSetRaceTest(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}, channels={0: ['MD1AAA'], 1: []}))
        self.cfg = _Cfg(self.store)
        p = patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.core = SimpleNamespace(get_mcast_server=lambda: self.srv)
        root = SimpleNamespace(prp_rights=None, port_handler=self.core)
        handler = SimpleNamespace(prp_root=root, uid='MD1XXX:MD2XXX', has_admin_access=True,
                                  remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _set(self, key, value):
        req = dict(op='set', key=key, value=_cfg_encode(value))
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _register_md3ccc(self):
        """ what a registration / SETAXIP of the CLI does on the server (other thread) """
        self.srv.set_member_ip('MD3CCC', (IP_C, 10095))
        self.srv.move_member_to_channel('MD3CCC', 1)

    def _set_with_registration_in_the_window(self):
        """ The SET has read the server state; while it stores the section another thread registers.
            Returns (answer, the registration thread finished inside the window) """
        real_write = cfg_apply.write_section
        seen = {}

        def write_and_race(cfg, top_key, value):
            worker = threading.Thread(target=self._register_md3ccc, name='mcast-race-register', daemon=True)
            worker.start()
            worker.join(JOIN_S)
            seen['inside'] = not worker.is_alive()
            seen['worker'] = worker
            return real_write(cfg, top_key, value)

        with patch.object(cfg_apply, 'write_section', side_effect=write_and_race):
            ret = self._set('mcast_cfg.mcast_welcome_text', 'Hallo')
        seen['worker'].join(5)
        self.assertFalse(seen['worker'].is_alive())
        return ret, seen['inside']

    def test_registration_during_set_is_kept(self):
        ret, inside = self._set_with_registration_in_the_window()
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'), ret)
        self.assertFalse(inside)                    # it had to wait for the SET
        self.assertEqual(self.srv.get_mcast_cfgs()['mcast_welcome_text'], 'Hallo')
        self.assertEqual(self.srv.get_member_channel('MD3CCC'), 1)
        # address stored (get_member_ip() is empty until MD3CCC is heard: member time limit)
        self.assertEqual(tuple(self.srv.get_mcast_cfgs()['mcast_axip_list']['MD3CCC']), (IP_C, 10095))
        self.assertTrue(self.srv.is_fixed('MD3CCC'))
        self.assertEqual(self.srv.get_member_channel('MD1AAA'), 0)

    def test_without_the_lock_the_registration_is_lost(self):
        """ the race this fixes (and proof that the test above can see it) """
        with patch.object(cfg_apply, 'section_lock', return_value=contextlib.nullcontext()):
            ret, inside = self._set_with_registration_in_the_window()
        self.assertEqual(ret['status'], 'ok', ret)
        self.assertTrue(inside)
        self.assertIsNone(self.srv.get_member_channel('MD3CCC'))

    def test_refused_set_releases_the_lock(self):
        ret = self._set('mcast_cfg.mcast_axip_list', {'MD9ZZZ': [IP_C, 10096]})   # local only
        self.assertEqual(ret['status'], 'error', ret)
        worker = threading.Thread(target=self._register_md3ccc, daemon=True)
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.srv.get_member_channel('MD3CCC'), 1)


class SectionLockTest(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))

    def test_mcast_uses_the_server_lock(self):
        core = SimpleNamespace(get_mcast_server=lambda: self.srv)
        self.assertIs(cfg_apply.section_lock(core, 'mcast_cfg'), self.srv.cfg_lock())

    def test_no_lock_otherwise(self):
        core = SimpleNamespace(get_mcast_server=lambda: self.srv)
        for core_, key in ((core, 'beacon_tasks'), (None, 'mcast_cfg'),
                           (SimpleNamespace(get_mcast_server=lambda: None), 'mcast_cfg'),
                           (SimpleNamespace(get_mcast_server=lambda: SimpleNamespace()), 'mcast_cfg')):
            with cfg_apply.section_lock(core_, key) as entered:
                self.assertIsNone(entered)

    def test_broken_server_lock_never_blocks_the_admin(self):
        broken = SimpleNamespace(cfg_lock=lambda: 1 / 0)
        with self.assertLogs('PRP-Admin', 'WARNING'):
            ctx = cfg_apply.section_lock(SimpleNamespace(get_mcast_server=lambda: broken), 'mcast_cfg')
        with ctx as entered:
            self.assertIsNone(entered)
        not_a_lock = SimpleNamespace(cfg_lock=lambda: object())
        with cfg_apply.section_lock(SimpleNamespace(get_mcast_server=lambda: not_a_lock), 'mcast_cfg') as e:
            self.assertIsNone(e)
