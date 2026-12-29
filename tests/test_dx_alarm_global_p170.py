"""PRIO 170 (user 29.12., KOORDINATION>CORE-192/233): the DX alarm switch is the station's, in the core
(mh_cfg.parm_dx_alarm_on), no longer only the local GUI's gui_cfg_dx_alarm. Off: an alarm is still listed and
emitted as a station alarm event, but there is no trigger - no symbol, GPIO, tracer, and no automatic DX mode
start. Settable through mh.set_alarm_cfg and so remotely (cfg mh_cfg, PRP check_section); switching it off ends a
running alarm. Migration: a config without the key takes the local GUI's switch once.
Counter-check: without the parm_dx_alarm_on gate in _set_dx_alarm - test_off_no_trigger is red. Calls invented."""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_util import ax25MHList as mhl
from cfg.schema import mh as schema_mh
from test_dx_mode_reasons import _Case, _ev


def _mh(on=True):
    mh = mhl.MHList.__new__(mhl.MHList)
    mh._port_handler = mock.Mock()
    mh.dx_alarm_trigger = False
    mh.last_dx_alarm = 0
    mh._MH_db = {}
    mh._short_MH = deque([], maxlen=mhl.SHORT_MH_LEN)
    mh._dx_alarm_hist = []
    mh.dx_alarm_perma_hist = {}
    mh.parm_alarm_ports = [0]
    mh.parm_dx_alarm_on = on
    mh.events = []
    mh._emit_station_alarm = mh.events.append
    return mh


def _ent(call='MD5DX'):
    return SimpleNamespace(port_id=0, own_call=call, distance=900.0, locator='JO00AA', route=[])


class Trigger(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(mhl, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    def test_on_as_before(self):
        mh = _mh(True)
        mh._set_dx_alarm(_ent(), reason='dist')
        self.assertTrue(mh.dx_alarm_trigger)
        mh._port_handler.api.set_dxAlarm.assert_called_once_with()
        self.assertEqual(len(mh.events), 1)

    def test_off_no_trigger(self):
        mh = _mh(False)
        mh._set_dx_alarm(_ent(), reason='dist')
        self.assertFalse(mh.dx_alarm_trigger)
        mh._port_handler.api.set_dxAlarm.assert_not_called()       # no symbol, tracer, GPIO, DX mode
        self.assertEqual(len(mh.dx_alarm_perma_hist), 1)            # still listed
        self.assertEqual([e['call'] for e in mh.events], ['MD5DX'])  # and notify still gets it
        self.assertEqual(mh._dx_alarm_hist, [])                     # no marked station in the MH list


class Setting(unittest.TestCase):
    def setUp(self):
        self.cfg = mock.MagicMock()
        self.cfg.get_CFG_MH.return_value = {}
        p = mock.patch.object(mhl, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def _full(self, on=True):
        mh = _mh(on)
        for key, _att, default in mhl.ALARM_KEYS:
            setattr(mh, key, list(default) if isinstance(default, list) else default)
        mh.parm_new_call_alarm, mh.parm_distance_alarm, mh.parm_lastseen_alarm = False, 50, 30
        mh.parm_alarm_auto_reset_min, mh.parm_distance_direct_only = 10, True
        mh._station_alarm = lambda: None
        return mh

    def test_in_get_and_set_alarm_cfg(self):
        mh = self._full()
        self.assertIs(mh.get_alarm_cfg()['parm_dx_alarm_on'], True)
        self.assertTrue(mh.set_alarm_cfg({'parm_dx_alarm_on': False}))
        self.assertFalse(mh.parm_dx_alarm_on)
        self.assertIs(self.cfg.set_CFG_MH.call_args[0][0]['parm_dx_alarm_on'], False)    # stored in mh_cfg

    def test_switching_off_ends_a_running_alarm(self):
        mh = self._full()
        mh.dx_alarm_trigger = True
        mh.set_alarm_cfg({'parm_dx_alarm_on': False})
        mh._port_handler.api.set_dxAlarm.assert_called_once_with(False)

    def test_other_settings_leave_a_running_alarm(self):
        mh = self._full()
        mh.dx_alarm_trigger = True
        mh.set_alarm_cfg({'parm_distance_alarm': 80})
        mh._port_handler.api.set_dxAlarm.assert_not_called()

    def test_migration_from_the_gui_switch(self):
        self.cfg.load_guiPARM_main.return_value = {'gui_cfg_dx_alarm': False}
        with self.assertLogs(mhl.logger, 'INFO'):
            self.assertFalse(mhl.MHList._dx_alarm_on_fm_cfg({}))
        self.cfg.load_guiPARM_main.return_value = {}
        with self.assertLogs(mhl.logger, 'INFO'):
            self.assertTrue(mhl.MHList._dx_alarm_on_fm_cfg({}))             # GUI default: on
        self.assertTrue(mhl.MHList._dx_alarm_on_fm_cfg({'parm_dx_alarm_on': True}))     # stored value wins
        self.cfg.load_guiPARM_main.return_value = {'gui_cfg_dx_alarm': True}
        self.assertFalse(mhl.MHList._dx_alarm_on_fm_cfg({'parm_dx_alarm_on': False}))

    def test_remote_settable_in_the_schema(self):
        entry = [e for e in schema_mh.ENTRIES if e['path'] == 'mh_cfg.parm_dx_alarm_on']
        self.assertEqual(len(entry), 1)
        self.assertTrue(entry[0]['remote'])
        from cfg.default_config import getNew_MH_cfg
        self.assertIs(getNew_MH_cfg()['parm_dx_alarm_on'], True)


class DxModeStart(_Case):
    def test_off_no_automatic_start(self):
        self.auto()
        self.core.get_MH.parm_dx_alarm_on = False
        dx = self.dx()
        dx.on_station_alarm(_ev('dx', port=2))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset())

    def test_on_starts_as_before(self):
        self.auto()
        self.core.get_MH.parm_dx_alarm_on = True
        dx = self.dx()
        dx.on_station_alarm(_ev('dx', port=2))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset({2}))

    def test_old_listener_path_off(self):
        self.auto()
        self.core.get_MH.parm_dx_alarm_on = False
        dx = self.dx()
        dx.station_alarm_on = False
        self.assertFalse(dx.on_dx_alarm(True))
        self.assertEqual(dx.active_ports(), frozenset())


if __name__ == '__main__':
    unittest.main()
