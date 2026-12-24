import cli  # noqa: F401  (import order: avoids circular imports)
""" Config import of the section mcast while the MCast server runs (MULTICAST>CONFIG-6/-7).

The server keeps its own copy of mcast_cfg. The import must start from the running state (else changes
made since the last save, e.g. a SETAXIP address, are lost at the reload) and the server must reload the
imported state (else it writes its old copy back at shutdown).
R55: the core's command cfg.import does both (core/ui_port/cfg_transfer_port, was the settings tab's model);
the tests call its handler with a core that has the running server.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import os
import unittest
from unittest import mock

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import cfg_transfer_port as P
from mcast_fake import McastEnv, make_frame, mcast_cfg, SERVER_CALL, IP_A, IP_B, IP_C


class _CfgStore:
    """ The server reads and writes the mcast part of this Main_CFG (instead of POPT_CFG) """
    def __init__(self, cfg):
        self.cfg_obj = cfg
        self.set_calls = 0

    @property
    def cfg(self):
        return self.cfg_obj.get_MCast_CFG()

    def get(self):
        return dict(self.cfg_obj.get_MCast_CFG())

    def set(self, conf):
        self.set_calls += 1
        self.cfg_obj.set_MCast_CFG(dict(conf))
        return True


class _Handler:
    def __init__(self, server):
        self.server = server

    def get_mcast_server(self):
        return self.server


class ImportWhileServerRuns(TmpDataDirMixin, McastEnv):
    def setUp(self):
        super().setUp()
        start = mcast_cfg(members={'MD1AAA': (IP_A, 10094)})
        # the file: same channels, other member timeout, written by another installation
        src = Main_CFG()
        src.set_MCast_CFG(dict(start, mcast_member_timeout=77))
        self.doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['mcast'])))
        self.file = os.path.join(os.getcwd(), 'mcast.json')
        T.save_export(self.file, self.doc)
        # this installation: saved state = start, server running on it
        self.local = Main_CFG()
        self.local.set_MCast_CFG(dict(start))
        self.make_server(dict(start))
        self.store = _CfgStore(self.local)          # from now on the server reads/writes self.local
        self.srv.reinit_mcast_cfgs()
        self.wake_all()
        patcher = mock.patch.object(P, '_cfg', return_value=self.local)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, core, dry_run=False):
        return P._cfg_import(core, path=self.file, sections=['mcast'], modes=None, dry_run=dry_run)

    def _import(self):
        result = self._run(_Handler(self.srv))
        self.assertEqual(result['sections'], ['mcast'])
        self.assertEqual(result['reloaded'], ['mcast'])
        return result

    def test_imported_value_reaches_the_server_and_survives_shutdown(self):
        self._import()
        self.assertEqual(self.srv.get_mcast_cfgs()['mcast_member_timeout'], 77)
        self.srv.mcast_save_cfgs()                  # what popt_core does at shutdown
        self.assertEqual(self.local.get_MCast_CFG()['mcast_member_timeout'], 77)

    def test_runtime_address_is_the_local_value_kept(self):
        # SETAXIP at runtime (not saved yet): mcast_axip_list is a local field, the running value counts
        self.assertTrue(self.srv.set_member_ip('MD1AAA', (IP_C, 10096)))
        rows = self._run(_Handler(self.srv), dry_run=True)['preview']
        self.assertIn('mcast_cfg.mcast_axip_list', rows[0].get('kept_local', []))
        self._import()
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_C, 10096))
        self.srv.mcast_save_cfgs()
        self.assertEqual(tuple(self.local.get_MCast_CFG()['mcast_axip_list']['MD1AAA']), (IP_C, 10096))

    def test_runtime_registration_keeps_its_address(self):
        # MD2BBB registers at runtime; the channel list comes from the file (merge replaces lists),
        # but its address (local field) must not get lost with the reload
        self.rx(make_frame('MD2BBB', IP_B, 10095, to_call=SERVER_CALL))
        self.assertIn('registered', self.srv.register_new_member('MD2BBB', port_id=self.port.port_id))
        self._import()
        self.assertEqual(tuple(self.srv._mcast_member_add_list.get('MD2BBB', ())), (IP_B, 10095))

    def test_reload_fails_import_stays_written(self):
        class Broken:
            def mcast_save_cfgs(self):
                raise RuntimeError('boom')

            def reinit_mcast_cfgs(self):
                raise RuntimeError('boom')
        with self.assertLogs('PoPT', 'ERROR'):
            result = self._run(_Handler(Broken()))
        self.assertEqual((result['sections'], result['reloaded']), (['mcast'], []))
        self.assertEqual(self.local.get_MCast_CFG()['mcast_member_timeout'], 77)

    def test_fixed_mark_stays_local(self):
        # MULTICAST>CONFIG-8: the 'fixed' mark belongs to the local address; a file without it must not
        # take the protection away (and a file with other fixed calls must not set it)
        self.assertTrue(self.srv.set_member_ip('MD1AAA', (IP_C, 10096)))          # SETAXIP: fixed
        self.assertTrue(self.srv.is_fixed('MD1AAA'))
        self._import()
        self.assertTrue(self.srv.is_fixed('MD1AAA'))
        self.srv.mcast_save_cfgs()
        self.assertEqual(self.local.get_MCast_CFG()['mcast_fixed_add'], ['MD1AAA'])

    def test_preview_without_handler_and_failing_fetch(self):
        # without a running part: the stored state, as before; a failing fetch is logged, never raised
        P._fetch_running(object(), ['mcast'])                       # a core without MCast server
        saved = []
        self.srv.mcast_save_cfgs = lambda: saved.append(1)
        P._fetch_running(_Handler(self.srv), ['gui', 'mcast'])
        self.assertEqual(saved, [1])

        class Broken:
            def mcast_save_cfgs(self):
                raise RuntimeError('boom')
        with self.assertLogs('PoPT', 'ERROR'):
            P._fetch_running(_Handler(Broken()), ['mcast'])
        rows = self._run(object(), dry_run=True)['preview']
        self.assertEqual([r['name'] for r in rows], ['mcast'])


if __name__ == '__main__':
    unittest.main()
