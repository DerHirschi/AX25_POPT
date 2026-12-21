import cli  # noqa: F401  (import order: avoids circular imports)
""" Config import of the section mcast while the MCast server runs (MULTICAST>CONFIG-6/-7).

The server keeps its own copy of mcast_cfg. The import must start from the running state (else changes
made since the last save, e.g. a SETAXIP address, are lost at the reload) and the server must reload the
imported state (else it writes its old copy back at shutdown).

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from gui.settings.cfg_transfer import model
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
        # this installation: saved state = start, server running on it
        self.local = Main_CFG()
        self.local.set_MCast_CFG(dict(start))
        self.make_server(dict(start))
        self.store = _CfgStore(self.local)          # from now on the server reads/writes self.local
        self.srv.reinit_mcast_cfgs()
        self.wake_all()
        self.form = model.import_form(self.doc)
        self.form['selected'] = {name: name == 'mcast' for name in self.form['selected']}

    def _import(self):
        result, errors = model.run_import(self.local, self.doc, self.form, popt_handler=_Handler(self.srv))
        self.assertEqual(errors, [])
        self.assertEqual(result['sections'], ['mcast'])
        return result

    def test_imported_value_reaches_the_server_and_survives_shutdown(self):
        self._import()
        self.assertEqual(self.srv.get_mcast_cfgs()['mcast_member_timeout'], 77)
        self.srv.mcast_save_cfgs()                  # what popt_core does at shutdown
        self.assertEqual(self.local.get_MCast_CFG()['mcast_member_timeout'], 77)

    def test_runtime_address_is_the_local_value_kept(self):
        # SETAXIP at runtime (not saved yet): mcast_axip_list is a local field, the running value counts
        self.assertTrue(self.srv.set_member_ip('MD1AAA', (IP_C, 10096)))
        rows = model.import_rows(self.local, self.doc, self.form, popt_handler=_Handler(self.srv))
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
            result, errors = model.run_import(self.local, self.doc, self.form, popt_handler=_Handler(Broken()))
        self.assertEqual(errors, [])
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
        self.assertEqual(model.fetch_running(None, ['mcast']), [])
        self.assertEqual(model.fetch_running(_Handler(self.srv), ['gui', 'mcast']), ['mcast'])

        class Broken:
            def mcast_save_cfgs(self):
                raise RuntimeError('boom')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(model.fetch_running(_Handler(Broken()), ['mcast']), [])
        rows = model.import_rows(self.local, self.doc, self.form)
        self.assertEqual([r['name'] for r in rows], ['mcast'])


if __name__ == '__main__':
    unittest.main()
