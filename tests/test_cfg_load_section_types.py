import cli  # noqa: F401  (import order: avoids circular imports)
"""
Old configs hunt (KOORDINATION>CONFIG-37), finding 1: a main config section of the wrong type (broken file, foreign
tool) survived load and save, because merge_defaults keeps a value when the factory value is empty ({} / []); code
using the section failed later. Now: factory value with a WARNING; a right type stays untouched.
"""
import os
import pickle
import unittest

from cfg.constant import CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = os.path.join('data', CFG_MAIN_data_file)
WRONG = {'beacon_tasks': {}, 'digi_cfg': [], 'dualPort_cfg': None, 'pipe_cfgs': [], 'conn_history': {},
         'netplan': None, 'gui_channel_vars': [], 'bbs_fwd_statistics': None, 'bbs_main': [], 'mh_cfg': 'x',
         'routing': [], 'security': None, 'ext_process': {}}


class SectionTypes(TmpDataDirMixin, unittest.TestCase):

    def test_wrong_types_get_the_factory_value(self):
        with open(MAIN_FILE, 'wb') as file:
            pickle.dump(dict(WRONG, beacon_tasks={'x': 1}), file, 2)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            cfg = Main_CFG()
        for key in WRONG:
            default = cfg.get_default_CFG_by_key(key)
            self.assertIsInstance(cfg._config[key], type(default), key)
            self.assertTrue(any('section {} has the wrong type'.format(key) in line for line in logs.output), key)

    def test_right_types_stay(self):
        beacons = [{'own_call': 'MD1ABC', 'text': 'b'}]
        with open(MAIN_FILE, 'wb') as file:
            pickle.dump({'beacon_tasks': beacons, 'netplan': {'MD1ABC': {'x': 1}},
                         'conn_history': ('kept', 'as tuple')}, file, 2)
        cfg = Main_CFG()
        self.assertEqual(cfg._config['beacon_tasks'][0]['text'], 'b')
        self.assertIn('MD1ABC', cfg._config['netplan'])
        self.assertEqual(list(cfg._config['conn_history']), ['kept', 'as tuple'])


if __name__ == '__main__':
    unittest.main()
