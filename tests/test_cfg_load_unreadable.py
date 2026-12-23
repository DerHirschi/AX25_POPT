import cli  # noqa: F401  (import order: avoids circular imports)
"""
Old configs hunt (KOORDINATION>CONFIG-37), finding 2: an unreadable main, port or station file (truncated, text,
another pickle) stopped the start with a traceback, a truncated station or port file vanished without a word. Now:
ERROR in the log, a copy <file>.bad-<time> (owner only, one per content), PoPT goes on without it; an empty file
gets a WARNING without a copy (CLEANUP>CONFIG-15); no main file at all is the first start (INFO, LOGS>CONFIG-11).
"""
import glob
import os
import pickle
import stat
import unittest
from unittest import mock

from cfg import cfg_fnc
from cfg.constant import CFG_MAIN_data_file
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = os.path.join('data', CFG_MAIN_data_file)


def dump(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as file:
        pickle.dump(data, file, 2)


def station_file(call):
    return os.path.join('data', 'userdata', call, 'stat{}.popt'.format(call))


class Unreadable(TmpDataDirMixin, unittest.TestCase):

    def _good_files(self):
        dump(MAIN_FILE, {'gui_main_parm': {'gui_cfg_locator': 'JO53AA'}})
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='AXIP', parm_PortParm=('', 10093))
        dump(os.path.join('data', 'port0.popt'), port)
        for call in ('MD1ABC', 'MD1ABC-8'):
            dump(station_file(call), dict(getNew_station_cfg(), stat_parm_Call=call))

    def test_damaged_main_file(self):
        for raw in (b'not a pickle\n', pickle.dumps({'a': 1})[:12]):
            with self.subTest(raw=raw):
                for old in glob.glob(MAIN_FILE + '*'):
                    os.remove(old)
                with open(MAIN_FILE, 'wb') as file:
                    file.write(raw)
                with self.assertLogs('PoPT', level='ERROR') as logs:
                    cfg = Main_CFG()
                self.assertIn('cannot be read', '\n'.join(logs.output))
                bad = glob.glob(MAIN_FILE + '.bad-*')
                self.assertEqual(len(bad), 1)
                with open(bad[0], 'rb') as file:
                    self.assertEqual(file.read(), raw)                    # nothing lost
                if os.name == 'posix':
                    self.assertEqual(stat.S_IMODE(os.stat(bad[0]).st_mode), 0o600)
                self.assertIsInstance(cfg.get_BBS_cfg(), dict)            # factory values

    def test_main_file_of_another_kind(self):
        dump(MAIN_FILE, [1, 2, 3])
        with self.assertLogs('PoPT', level='ERROR') as logs:
            Main_CFG()
        self.assertIn('holds no config', '\n'.join(logs.output))
        self.assertEqual(len(glob.glob(MAIN_FILE + '.bad-*')), 1)

    def test_damaged_port_and_station_once_copied(self):
        self._good_files()
        with open(os.path.join('data', 'port0.popt'), 'wb') as file:
            file.write(b'\x80\x02}q\x00')                           # truncated pickle
        with open(station_file('MD1ABC-8'), 'wb') as file:
            file.write(b'\x80\x04')
        for _run in range(2):                                         # the files stay: copied once
            with self.assertLogs('PoPT', level='ERROR') as logs:
                cfg = Main_CFG()
            text = '\n'.join(logs.output)
            self.assertIn('Port CFG: data/port0.popt cannot be read', text)
            self.assertIn('statMD1ABC-8.popt cannot be read', text)
            self.assertNotIn(0, cfg.get_port_CFGs())
            self.assertEqual(sorted(cfg.get_stat_CFGs()), ['MD1ABC'])
        self.assertEqual(len(glob.glob('data/port0.popt.bad-*')), 1)
        self.assertEqual(len(glob.glob(station_file('MD1ABC-8') + '.bad-*')), 1)

    def test_empty_file_warns_without_copy(self):
        # CLEANUP>CONFIG-15: an empty file is not silently gone; nothing to rescue, so no copy
        self._good_files()
        open(os.path.join('data', 'port0.popt'), 'wb').close()
        open(MAIN_FILE, 'wb').close()
        with self.assertLogs('PoPT', level='WARNING') as logs:
            cfg = Main_CFG()
        text = '\n'.join(logs.output)
        self.assertIn('Port CFG: data/port0.popt is empty', text)
        self.assertIn('Main CFG: data/popt_cfg.popt holds no config, factory values used', text)
        self.assertEqual(glob.glob('data/*.bad-*'), [])
        self.assertNotIn(0, cfg.get_port_CFGs())

    def test_first_start_is_info(self):
        # LOGS>CONFIG-11: no main file is the expected first start, no WARNING
        with self.assertLogs('PoPT', level='INFO') as logs:
            Main_CFG()
        line = [r for r in logs.records if 'first start' in r.getMessage()]
        self.assertEqual([r.levelname for r in line], ['INFO'])
        self.assertFalse([r for r in logs.records if 'holds no config' in r.getMessage()])


@unittest.skipUnless(os.name == 'posix', 'file modes and links')
class BadCopyMode(TmpDataDirMixin, unittest.TestCase):
    # SECURITY>CONFIG-17 NIT: the copy is owner only from its creation on (an old installation before B-0481 has
    # 0644 files; copy2 + chmod left the copy readable for a moment) and never written through a link at its name

    def _source(self):
        path = os.path.join('data', 'port0.popt')
        with open(path, 'wb') as file:
            file.write(b'not a pickle')
        os.chmod(path, 0o644)
        return path

    def test_created_owner_only(self):
        path = self._source()
        with mock.patch('os.chmod', side_effect=AssertionError('no chmod after the fact')):
            copy = cfg_fnc.keep_bad_copy(path)
        self.assertEqual(stat.S_IMODE(os.stat(copy).st_mode), 0o600)
        with open(copy, 'rb') as file:
            self.assertEqual(file.read(), b'not a pickle')

    def test_link_at_the_name_not_followed(self):
        path = self._source()
        victim = os.path.abspath('victim')
        open(victim, 'wb').close()
        with mock.patch('time.strftime', return_value='20261222-000000'):
            os.symlink(victim, path + '.bad-20261222-000000')
            reason = cfg_fnc.keep_bad_copy(path)
        self.assertTrue(reason.startswith('not possible'), reason)
        self.assertEqual(os.path.getsize(victim), 0)


if __name__ == '__main__':
    unittest.main()
