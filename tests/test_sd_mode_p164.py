import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 164 S2 (KOORDINATION>CORE-233, the user's decisions): cfg/sd_mode.py - the SD protection mode. Factory
'auto' with the most protection (10 min statistics / database, 4 h autosave, 30 min uptime beat), every interval
adjustable within LIMITS, BBS forward paths kept 3650 days (always). 'auto' is on on a Raspberry Pi or when the data
directory is on an SD card (mmcblk*) or a removable, non rotating disk; detected against a fake /sys tree here.
While off, effective() gives today's values (NORMAL). Local only in the schema; sd.status for the settings line.
Counter-check: with detect() always False test_auto_on_an_sd_card_partition and test_auto_on_a_pi are red. """
import copy
import os
import shutil
import tempfile
import unittest
from unittest import mock

from cfg import sd_mode as sd


class _Tree(unittest.TestCase):
    def setUp(self):
        self._saved = copy.deepcopy(sd._state)
        self.addCleanup(lambda: sd._state.update(self._saved))
        self.root = tempfile.mkdtemp(prefix='p164_')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.data = os.path.join(self.root, 'data')
        os.makedirs(self.data)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    def block(self, disk, part=None, rotational='1', removable='0'):
        """ /sys/devices/x/<disk>[/<part>] and /sys/dev/block/<maj>:<min> of the data directory pointing there """
        base = os.path.join('sys', 'devices', 'x', disk)
        self.write(os.path.join(base, 'queue', 'rotational'), rotational + '\n')
        self.write(os.path.join(base, 'removable'), removable + '\n')
        target = base
        if part:
            target = os.path.join(base, part)
            self.write(os.path.join(target, 'partition'), '2\n')
        dev = os.stat(self.data).st_dev
        link = os.path.join(self.root, 'sys', 'dev', 'block', f'{os.major(dev)}:{os.minor(dev)}')
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(os.path.join(self.root, target), link)


class Values(unittest.TestCase):
    def test_factory_most_protection(self):
        cfg = sd.getNew_sd_mode_cfg()
        self.assertEqual(cfg, {'mode': 'auto', 'checkpoint_idle_s': 600, 'stat_flush_s': 600, 'autosave_min': 240,
                               'notify_beat_s': 1800, 'fwd_paths_days': 3650})
        self.assertIsNot(sd.getNew_sd_mode_cfg(), sd.getNew_sd_mode_cfg())

    def test_every_interval_adjustable_within_limits(self):
        self.assertEqual(set(sd.LIMITS), set(sd.DEFAULTS) - {'mode'})
        for key, (low, high) in sd.LIMITS.items():
            with self.subTest(key=key):
                self.assertLessEqual(low, sd.DEFAULTS[key])
                self.assertLessEqual(sd.DEFAULTS[key], high)
                self.assertEqual(sd.normalize_sd_mode_cfg({key: low - 1})[key], low)
                self.assertEqual(sd.normalize_sd_mode_cfg({key: high + 1})[key], high)
        self.assertEqual(sd.LIMITS['fwd_paths_days'][1], 3650)

    def test_normalize_drops_the_wrong(self):
        out = sd.normalize_sd_mode_cfg({'mode': 'turbo', 'stat_flush_s': '9', 'autosave_min': True, 'x': 1})
        self.assertEqual(out, sd.getNew_sd_mode_cfg())
        self.assertEqual(sd.normalize_sd_mode_cfg(None), sd.getNew_sd_mode_cfg())
        self.assertEqual(sd.normalize_sd_mode_cfg({'mode': 'off'})['mode'], 'off')


class Detect(_Tree):
    def test_auto_on_a_pi(self):
        self.write('sys/firmware/devicetree/base/model', 'Raspberry Pi 4 Model B Rev 1.4\x00')
        self.assertEqual(sd.detect(self.data, self.root), (True, 'Raspberry Pi'))

    def test_auto_on_an_sd_card_partition(self):
        self.block('mmcblk0', 'mmcblk0p2')
        self.assertEqual(sd.detect(self.data, self.root), (True, 'mmcblk0'))

    def test_auto_on_a_usb_stick(self):
        self.block('sdb', 'sdb1', rotational='0', removable='1')
        self.assertEqual(sd.detect(self.data, self.root), (True, 'removable sdb'))

    def test_not_on_a_disk_or_ssd(self):
        self.block('sda', 'sda1', rotational='1')
        self.assertEqual(sd.detect(self.data, self.root), (False, 'sda'))

    def test_not_on_a_fixed_ssd(self):
        self.block('nvme0n1', 'nvme0n1p1', rotational='0', removable='0')
        self.assertEqual(sd.detect(self.data, self.root)[0], False)

    def test_unknown_is_off(self):
        self.assertEqual(sd.detect(self.data, self.root), (False, 'unknown'))
        self.assertEqual(sd.detect(os.path.join(self.root, 'gone'), self.root), (False, 'unknown'))

    def test_never_raises(self):
        with mock.patch.object(sd, '_block_dir', side_effect=RuntimeError('x')):
            self.assertEqual(sd.detect(self.data, self.root), (False, 'unknown'))


class State(_Tree):
    def test_on_off_auto(self):
        self.assertEqual(sd.init({'mode': 'on'}, self.data, self.root), {'mode': 'on', 'active': True,
                                                                           'reason': 'on'})
        self.assertEqual(sd.init({'mode': 'off'}, self.data, self.root)['active'], False)
        self.block('mmcblk0', 'mmcblk0p2')
        self.assertEqual(sd.init({}, self.data, self.root), {'mode': 'auto', 'active': True,
                                                              'reason': 'auto: mmcblk0'})

    def test_effective_only_while_active(self):
        sd.init({'mode': 'off', 'stat_flush_s': 900, 'fwd_paths_days': 400}, self.data, self.root)
        self.assertEqual(sd.effective('stat_flush_s'), sd.NORMAL['stat_flush_s'])
        self.assertIsNone(sd.effective('autosave_min'))             # the GUI's param_autosave stays
        self.assertEqual(sd.effective('fwd_paths_days'), 400)       # always
        sd.init({'mode': 'on', 'stat_flush_s': 900}, self.data, self.root)
        self.assertEqual(sd.effective('stat_flush_s'), 900)
        self.assertEqual(sd.effective('autosave_min'), 240)
        with self.assertRaises(KeyError):
            sd.effective('mode')

    def test_normal_is_todays_behaviour(self):
        self.assertEqual(sd.NORMAL, {'checkpoint_idle_s': 30, 'stat_flush_s': 60, 'autosave_min': None,
                                     'notify_beat_s': 600})


class Wiring(unittest.TestCase):
    def test_in_the_main_config(self):
        from cfg.popt_config import POPT_CFG
        self.assertEqual(sd.normalize_sd_mode_cfg(POPT_CFG.get_CFG_by_key('sd_mode_cfg'))['mode'], 'auto')

    def test_schema_local_only(self):
        from cfg import cfg_schema
        from cfg.schema import LOCAL_ONLY_SECTIONS
        self.assertIn('sd_mode_cfg', LOCAL_ONLY_SECTIONS)
        for key in sd.DEFAULTS:
            with self.subTest(key=key):
                entry = cfg_schema.find('sd_mode_cfg.' + key)
                self.assertIsNotNone(entry)
                self.assertFalse(entry['remote'])
                if key in sd.LIMITS:
                    self.assertEqual(entry['range'], sd.LIMITS[key])

    def test_in_the_config_export(self):
        from cfg.cfg_transfer_const import SECTIONS
        self.assertIn('sd_mode_cfg', SECTIONS['general'])

    def test_status_query(self):
        from core.ui_port import areas
        from core.ui_port.queries import QUERIES
        areas.load()
        q = QUERIES['sd.status']
        self.assertEqual(q.role, 'admin')
        self.assertTrue(q.local_only)
        self.assertEqual(set(q.call(object(), 'local1', {})), {'mode', 'active', 'reason'})

    def test_the_core_start_never_stops_on_it(self):
        from cfg.logger_config import logger
        from core import popt_core
        with mock.patch.object(sd, 'init', side_effect=OSError('x')), self.assertLogs(logger, level='WARNING'):
            popt_core._sd_mode_start()


if __name__ == '__main__':
    unittest.main()
