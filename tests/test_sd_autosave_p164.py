import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 164 S4 (KOORDINATION>CORE-233/234): fewer full rewrites.
M4: the autosave interval while the SD mode is active is at least its autosave_min (240 min from the factory; a
larger param_autosave stays, 0 stays off); the MH file is not rewritten when its bytes did not change.
M5: the main config is not rewritten (nor fsynced) when the same bytes are in the file and nothing else waits.
M6: the uptime journal's beat from the SD mode (1800 s) or BEAT_S.
Counter-check: without the digest check in save_mh_data test_unchanged_mh_not_rewritten is red (2 writes). """
import copy
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import popt_config, sd_mode
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = CFG_data_path + CFG_MAIN_data_file
WAIT = 30


class _SdState(unittest.TestCase):
    def setUp(self):
        super().setUp()
        saved = copy.deepcopy(sd_mode._state)
        self.addCleanup(lambda: sd_mode._state.update(saved))


class Interval(_SdState):
    def test_minutes(self):
        from core.core_tasker import autosave_minutes
        sd_mode.init({'mode': 'off'}, '/')
        self.assertEqual(autosave_minutes(60), 60)
        self.assertEqual(autosave_minutes(0), 0)
        self.assertEqual(autosave_minutes('x'), 0)
        sd_mode.init({'mode': 'on'}, '/')
        self.assertEqual(autosave_minutes(60), 240)
        self.assertEqual(autosave_minutes(300), 300)        # a larger own value stays
        self.assertEqual(autosave_minutes(0), 0)            # off stays off
        sd_mode.init({'mode': 'on', 'autosave_min': 30}, '/')
        self.assertEqual(autosave_minutes(60), 60)

    def test_tasker_deadline(self):
        from core.core_tasker import PoPTCoreTasker
        tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
        tasker._parm_save_data_task_timer = 60
        sd_mode.init({'mode': 'on'}, '/')
        with mock.patch('core.core_tasker.time.monotonic', return_value=1000.0):
            self.assertEqual(tasker._next_autosave(), 1000.0 + 240 * 60)


class MhFile(_SdState):
    def setUp(self):
        super().setUp()
        from ax25.ax25_util import ax25MHList, ax25Statistics
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = self._tmp.name + '/mh.popt'
        p = mock.patch.object(ax25MHList, 'CFG_mh_data_file', self.path)
        p.start()
        self.addCleanup(p.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        self.writes = []
        real = ax25MHList.write_file_atomic

        self.alarm_writes = []

        def spy(path, fn, *args, **kwargs):
            if path == self.path:
                self.writes.append(path)
            elif path == self.mh._alarm_state_file():
                self.alarm_writes.append(path)
            return real(path, fn, *args, **kwargs)
        p = mock.patch.object(ax25MHList, 'write_file_atomic', spy)
        p.start()
        self.addCleanup(p.stop)

    def test_unchanged_mh_not_rewritten(self):
        self.mh.save_mh_data()
        self.mh.save_mh_data()
        self.assertEqual(len(self.writes), 1)

    def test_changed_mh_written(self):
        from ax25.ax25_util.ax25MHList import MyHeard
        self.mh.save_mh_data()
        with self.mh._lock:
            self.mh._MH_db.setdefault(0, {})['MD1ABC'] = MyHeard()
        self.mh.save_mh_data()
        self.assertEqual(len(self.writes), 2)

    def test_unchanged_alarm_days_not_rewritten(self):
        """ S8 (the budget test found it): the station alarm days file was rewritten at every autosave """
        self.mh.save_mh_data()
        self.mh.save_mh_data()
        self.assertEqual(len(self.alarm_writes), 1)
        with self.mh._lock:
            self.mh._station_alarm().seed([('MD1NEW', time.time())])
        self.mh.save_mh_data()
        self.assertEqual(len(self.alarm_writes), 2)

    def test_a_lost_file_is_written_again(self):
        import os
        self.mh.save_mh_data()
        os.remove(self.path)
        self.mh.save_mh_data()
        self.assertEqual(len(self.writes), 2)
        self.assertTrue(os.path.isfile(self.path))


class MainConfig(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.writes = []
        real = popt_config.write_file_atomic

        def spy(path, fn, *args, **kwargs):
            if path == MAIN_FILE:
                self.writes.append(threading.current_thread().name)
            return real(path, fn, *args, **kwargs)
        p = mock.patch.object(popt_config, 'write_file_atomic', spy)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.cfg.close_saves(timeout=WAIT)
        super().tearDown()

    def _save(self):
        self.assertTrue(self.cfg.request_save())
        self.assertTrue(self.cfg.flush_saves(WAIT))

    def test_unchanged_config_not_rewritten(self):
        self._save()
        self._save()
        self.assertEqual(self.writes, ['CFG-Writer'])

    def test_changed_config_written(self):
        self._save()
        self.cfg.set_rx_echo_cfg({'links': [(0, 1, ['MD1ABC'])]})
        self._save()
        self.assertEqual(len(self.writes), 2)
        self.assertEqual(len(Main_CFG().get_rx_echo_links()), 1)

    def test_back_to_the_saved_state_while_another_waits(self):
        """ A (saved) -> B submitted, not yet written -> A again: A must be written, else B lands in the file """
        self._save()
        gen_a, raw_a = self.cfg._dump_snapshot()
        self.cfg.set_rx_echo_cfg({'links': [(0, 1, ['MD1ABC'])]})
        gen_b, raw_b = self.cfg._dump_snapshot()
        with self.cfg._bg_lock:
            self.cfg._bg_gen, self.cfg._bg_digest = gen_b, popt_config.hashlib.sha256(raw_b).digest()
        self.cfg.set_rx_echo_cfg({'links': []})
        self._save()
        self.assertEqual(Main_CFG().get_rx_echo_links(), [])
        self.assertEqual(len(self.writes), 2)

    def test_a_lost_file_is_written_again(self):
        import os
        self._save()
        os.remove(MAIN_FILE)
        self._save()
        self.assertTrue(os.path.isfile(MAIN_FILE))
        self.assertEqual(len(self.writes), 2)


class Beat(_SdState):
    def test_beat_from_the_sd_mode(self):
        from core.notify import uptime, uptime_beat_s
        sd_mode.init({'mode': 'on'}, '/')
        self.assertEqual(uptime_beat_s(), 1800.0)
        sd_mode.init({'mode': 'off'}, '/')
        self.assertEqual(uptime_beat_s(), uptime.BEAT_S)


if __name__ == '__main__':
    unittest.main()
