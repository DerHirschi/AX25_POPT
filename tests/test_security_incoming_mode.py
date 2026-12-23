import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest
from unittest.mock import patch

from core.port_manager import PortManager
from core.security import cli_view
from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity, SecurityAPI
from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg
from core.security.engine import SecurityEngine
from core.security.incoming import import_mode, norm_mode, port_state
from gui.security import model

NOW = 1_800_000_000.0


class FakePort:
    def __init__(self):
        self.block = 1          # ax25Port starts blocked (ignore) until the release

    def set_block_incoming_conn(self, state=0):
        self.block = state


def port_manager(ports=3):
    pm = object.__new__(PortManager)
    pm.ax25_ports = {pid: FakePort() for pid in range(ports)}
    pm._glb_port_blocking = 1
    pm._ports_released = False
    pm._incoming_warned = False
    return pm


class Stub:
    """ get_security() stand-in for the port manager """
    def __init__(self, mode='allow', fail=False):
        self.mode = mode
        self.fail = fail
        self.applier = None

    def incoming_mode(self):
        if self.fail:
            raise RuntimeError('broken')
        return self.mode

    def register_incoming_applier(self, fnc):
        self.applier = fnc


class TestModeValues(unittest.TestCase):
    def test_norm_and_port_state(self):
        self.assertEqual(norm_mode(None), 'allow')
        self.assertEqual(norm_mode('IGNORE'), 'ignore')
        self.assertEqual(norm_mode(2), 'reject')
        self.assertEqual(norm_mode(3), 'reject')            # old 'reject with text'
        for broken in ('open', 'yes', True, 7, 1.5, [], {}):
            self.assertEqual(norm_mode(broken), 'ignore', broken)     # test 6: broken never opens
        self.assertEqual([port_state(m) for m in ('allow', 'ignore', 'reject')], [0, 1, 2])

    def test_config_default_normalize_validate(self):
        self.assertEqual(getNew_security_cfg()['incoming_mode'], 'allow')
        self.assertEqual(normalize_security_cfg({})['incoming_mode'], 'allow')            # older config
        self.assertEqual(normalize_security_cfg({'incoming_mode': 'reject'})['incoming_mode'], 'reject')
        self.assertEqual(normalize_security_cfg({'incoming_mode': 'whatever'})['incoming_mode'], 'ignore')
        self.assertEqual(validate_security_cfg({'incoming_mode': 'ignore'}), [])
        self.assertTrue(validate_security_cfg({'incoming_mode': 'open'}))

    def test_import_never_opens(self):
        # test 5: a file may close the station, never open it
        self.assertEqual(import_mode('ignore', 'allow'), 'ignore')
        self.assertEqual(import_mode('reject', 'allow'), 'reject')
        self.assertEqual(import_mode('allow', 'reject'), 'reject')
        self.assertEqual(import_mode('ignore', 'reject'), 'reject')
        self.assertEqual(import_mode('allow', None), 'allow')
        self.assertEqual(import_mode('allow', 'nonsense'), 'ignore')

    def test_security_stays_local_only(self):
        # test 8: PRP remote admin and web never set the section (with it the incoming mode)
        from cfg.schema import LOCAL_ONLY_SECTIONS
        self.assertIn('security', LOCAL_ONLY_SECTIONS)


class TestPortManager(unittest.TestCase):
    def _release(self, pm, sec):
        with patch('core.port_manager.get_security', return_value=sec):
            pm.unblock_all_ports()

    def test_release_takes_the_stored_mode(self):
        # test 3: stored 'reject', start: every port rejects, one WARNING
        pm, sec = port_manager(), Stub('reject')
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self._release(pm, sec)
        self.assertEqual([p.block for p in pm.ax25_ports.values()], [2, 2, 2])
        self.assertEqual(pm.get_glb_port_blocking(), 2)
        self.assertTrue(any('rejected' in line for line in logs.output))
        self.assertIsNotNone(sec.applier)

    def test_release_allow_opens_as_before(self):
        pm = port_manager()
        self._release(pm, Stub('allow'))
        self.assertEqual([p.block for p in pm.ax25_ports.values()], [0, 0, 0])

    def test_reinit_keeps_the_mode(self):
        # test 1: before R43 a reinit set the port to 0 (open)
        pm = port_manager()
        self._release(pm, Stub('ignore'))
        pm.ax25_ports[1].block = 0                  # the new port object of a reinit
        pm._start_reinit_port(1)
        self.assertEqual(pm.ax25_ports[1].block, 1)

    def test_saving_port_settings_keeps_the_mode(self):
        # test 2: guiPortSettings calls unblock_all_ports() after a reinit - before R43 that opened every port
        pm, sec = port_manager(), Stub('ignore')
        self._release(pm, sec)
        self._release(pm, sec)
        self.assertEqual([p.block for p in pm.ax25_ports.values()], [1, 1, 1])

    def test_unreadable_mode_ignores(self):
        # test 6: an error never opens the station
        pm = port_manager()
        self._release(pm, Stub(fail=True))
        self.assertEqual([p.block for p in pm.ax25_ports.values()], [1, 1, 1])

    def test_applier_before_the_release_keeps_the_start_block(self):
        pm = port_manager()
        pm.apply_incoming_state(0)
        self.assertEqual([p.block for p in pm.ax25_ports.values()], [1, 1, 1])
        self.assertEqual(pm.get_glb_port_blocking(), 1)


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_incoming_')
        self.eng = SecurityEngine(getNew_security_cfg(), self.dir, clock=lambda: NOW)
        self.eng._running = True
        self.saved = []
        self.saves = []
        self.admin = SecurityAdmin(self.eng, cfg_get=lambda: self.eng.cfg, cfg_set=self.saved.append,
                                   cfg_save=lambda: self.saves.append(1))
        self.api = SecurityAPI(self.eng, self.admin)

    def tearDown(self):
        self.eng.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


class TestApi(EngineCase):
    def test_set_mode_stores_audits_and_applies(self):
        # test 7: one way for menu, icon and security center - with an audit line
        pm = port_manager()
        with patch('core.port_manager.get_security', return_value=self.api):
            pm.unblock_all_ports()
        self.assertEqual(pm.get_glb_port_blocking(), 0)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.api.set_incoming_mode('ignore', who='GUI'), [])
        self.assertEqual(self.api.incoming_mode(), 'ignore')
        self.assertEqual(self.saved[-1]['incoming_mode'], 'ignore')
        self.assertEqual(self.saves, [1])                        # closing: saved at once, not in a thread
        self.assertEqual([p.block for p in pm.ax25_ports.values()], [1, 1, 1])
        audit = [a for a in self.eng._audit if a.get('action') == 'sec_incoming_mode']
        self.assertTrue(audit)
        self.assertEqual(audit[-1]['service'], 'gui')
        self.assertEqual(audit[-1]['detail'].get('old'), 'allow')
        self.assertEqual(audit[-1]['detail'].get('new'), 'ignore')

    def test_bad_mode_changes_nothing(self):
        self.assertTrue(self.api.set_incoming_mode('open', who='GUI'))
        self.assertEqual(self.api.incoming_mode(), 'allow')

    def test_mode_holds_with_the_system_off(self):
        self.admin.update(save=False, enabled=False)
        self.api.set_incoming_mode('reject', who='GUI', save=False)
        self.assertEqual(self.eng.incoming_mode(), 'reject')
        self.assertEqual(self.eng.port_allow_state(2)['global'], 'reject')

    def test_unreadable_engine_mode_is_ignore(self):
        self.eng._cfg = dict(self.eng._cfg, incoming_mode='garbage')
        self.assertEqual(self.eng.incoming_mode(), 'ignore')

    def test_null_security(self):
        null = NullSecurity()
        self.assertEqual(null.incoming_mode(), 'allow')
        self.assertTrue(null.set_incoming_mode('ignore'))
        self.assertEqual(null.port_allow_state(1)['global'], 'allow')


class TestReloadAfterImport(unittest.TestCase):
    """ CONFIG>SECURITY-28: a config import writes POPT_CFG['security'] itself. set_incoming_mode() after it would
        write the stale engine copy back over the import; reload_stored_cfg() takes the stored one instead. """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_incoming_')
        self.eng = SecurityEngine(getNew_security_cfg(), self.dir, clock=lambda: NOW)
        self.eng._running = True
        self.stored = {'cfg': getNew_security_cfg()}
        self.writes = []

        def cfg_set(cfg):
            self.writes.append(cfg)
            self.stored['cfg'] = cfg
        self.admin = SecurityAdmin(self.eng, cfg_get=lambda: self.stored['cfg'], cfg_set=cfg_set,
                                   cfg_save=lambda: None)
        self.api = SecurityAPI(self.eng, self.admin)
        self.pm = port_manager()
        with patch('core.port_manager.get_security', return_value=self.api):
            self.pm.unblock_all_ports()

    def tearDown(self):
        self.eng.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _import(self):
        imported = getNew_security_cfg()
        imported['incoming_mode'] = 'reject'
        imported['retention_days'] = 30          # another key of the import
        self.stored['cfg'] = imported
        return imported

    def test_reload_takes_the_import_and_never_writes_back(self):
        imported = self._import()
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.api.reload_stored_cfg(who='GUI'), [])
        self.assertEqual(self.writes, [])
        self.assertIs(self.stored['cfg'], imported)
        self.assertEqual(self.eng.incoming_mode(), 'reject')
        self.assertEqual(self.eng.cfg['retention_days'], 30)
        self.assertEqual([p.block for p in self.pm.ax25_ports.values()], [2, 2, 2])
        self.assertTrue([a for a in self.eng._audit if a.get('action') == 'sec_cfg_reload'])

    def test_unreadable_store_keeps_the_engine(self):
        def broken():
            raise OSError('gone')
        self.admin._cfg_get = broken
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertTrue(self.api.reload_stored_cfg(who='GUI'))
        self.assertEqual(self.eng.incoming_mode(), 'allow')
        self.stored['cfg'] = {'incoming_mode': 'open', 'rules': []}
        self.admin._cfg_get = lambda: self.stored['cfg']
        self.assertTrue(self.api.reload_stored_cfg(who='GUI'))      # invalid: nothing taken
        self.assertEqual(self.eng.incoming_mode(), 'allow')

    def test_null_security(self):
        self.assertTrue(NullSecurity().reload_stored_cfg(who='GUI'))


class TestDisplay(EngineCase):
    def test_allow_state_and_situation_never_say_open(self):
        # test 4: the user's finding - global 'ignore', the security center showed every port as 'open'
        self.api.set_incoming_mode('ignore', who='GUI', save=False)
        self.assertEqual(self.eng.port_allow_state(1)['global'], 'ignore')
        snap = {'status': {'running': True, 'enabled': True, 'incoming_mode': 'ignore', 'events_1h': 0,
                           'bans': 0}, 'alerts': [], 'bans': []}
        text, state = model.state_sentence(snap, now=NOW)
        self.assertTrue(text.startswith(model.tr('sec_incoming_state_ignore')))
        self.assertNotEqual(state, 'ok')
        snap['status']['incoming_mode'] = 'allow'
        text, state = model.state_sentence(snap, now=NOW)
        self.assertFalse(text.startswith(model.tr('sec_incoming_state_ignore')))
        self.assertEqual(state, 'ok')
        cfg = {'1': {'on': False, 'action': 'reject', 'calls': [], 'stations': [], 'digi': True, 'netrom': False}}
        table = cli_view.show_allow(cfg, self.eng.port_allow_state)
        self.assertIn('ALL IGN', table)
        self.assertNotIn(' open ', table)
        self.eng.publish_snapshot()
        self.assertEqual(self.api.snapshot()['status']['incoming_mode'], 'ignore')
        self.assertIn('ALL PORTS IGNORE', cli_view.show_overview(self.api.snapshot()))


if __name__ == '__main__':
    unittest.main()
