"""
GCV-106 (B, Lücken-Audit L83-3 / Blackbox E18.35): neither '--setup --cli BOX' nor '--add-station CALL --cli BOX'
set the BBS call and the region (bbs_main.user / regio) - a box made only at the console answered "BBS not set up
yet". Now both set user = the station's call (if no BBS call is set yet) and the region of --regio (checked like
the BBS settings); without a region the closing line says it is missing and how to set it
(bbs/bbs_console_box.py). End to end in a fresh interpreter with its own data folder (test_console_station._Base).
Calls MD<n>xxx, ports from 10093.
"""
import unittest

from test_console_station import _Base
from test_core_console_access import BLOCKER, _run, _value


SHOW_BBS = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
b = POPT_CFG.get_BBS_cfg()
print('BBS', json.dumps([b.get('user', ''), b.get('regio', '')]))
print('STATIONS', json.dumps(sorted(POPT_CFG.get_stat_CFG_keys())))
'''
REGIO = '#HH.DEU.EU'
UNSET = ['NOCALL', '']           # bbs_main of a new config (getNew_BBS_cfg): no BBS call, no region
HINT = "--regio '#HH.DEU.EU'"


class _Box(_Base):
    def bbs(self):
        res = _run(SHOW_BBS, self.dir)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return _value(res.stdout, 'BBS'), _value(res.stdout, 'STATIONS')

    def node(self):
        self.run_popt('--setup', '--call', 'MD1NOD', '--lang', 'EN', '--cli', 'NODE',
                      '--add-port', 'AXIP,0.0.0.0,10093')


class TestAddStationBox(_Box):
    def test_box_with_regio_sets_call_and_region(self):
        self.node()
        out = self.run_popt('--add-station', 'MD1BOX', '--cli', 'BOX', '--port', '0', '--regio', '#hh.deu.eu')
        self.assertEqual(self.bbs()[0], ['MD1BOX', REGIO])                 # normalized like the BBS settings
        self.assertNotIn('Note:', out)

    def test_box_without_regio_says_how(self):
        self.node()
        out = self.run_popt('--add-station', 'MD1BOX', '--cli', 'BOX', '--port', '0')
        self.assertEqual(self.bbs()[0], ['MD1BOX', ''])                    # the call at least
        self.assertIn('region', out)
        self.assertIn(HINT, out)

    def test_later_region_over_setup(self):
        """ the way the hint names: --setup for the existing station sets the region """
        self.node()
        self.run_popt('--add-station', 'MD1BOX', '--cli', 'BOX', '--port', '0')
        self.run_popt('--setup', '--call', 'MD1BOX', '--cli', 'BOX', '--regio', REGIO,
                      '--add-port', 'AXIP,0.0.0.0,10094')
        self.assertEqual(self.bbs()[0], ['MD1BOX', REGIO])

    def test_bad_regio_refused_nothing_written(self):
        self.node()
        out = self.run_popt('--add-station', 'MD1BOX', '--cli', 'BOX', '--port', '0', '--regio', 'HH', rc=2)
        self.assertIn('--regio', out)
        bbs, stations = self.bbs()
        self.assertNotIn('MD1BOX', stations)                               # refused before anything is written
        self.assertEqual(bbs, UNSET)

    def test_regio_only_with_box(self):
        self.node()
        out = self.run_popt('--add-station', 'MD1ABC', '--cli', 'NODE', '--port', '0', '--regio', REGIO, rc=2)
        self.assertIn('--regio only goes with --cli BOX', out)
        self.assertNotIn('MD1ABC', self.bbs()[1])

    def test_node_station_leaves_the_bbs_alone(self):
        """ counter-check: --cli NODE as before, no BBS call """
        self.node()
        self.run_popt('--add-station', 'MD1ABC', '--cli', 'NODE', '--port', '0')
        self.assertEqual(self.bbs()[0], UNSET)

    def test_second_box_keeps_the_bbs_call(self):
        self.node()
        self.run_popt('--add-station', 'MD1BOX', '--cli', 'BOX', '--port', '0', '--regio', REGIO)
        out = self.run_popt('--add-station', 'MD2BOX', '--cli', 'BOX', '--port', '0')
        self.assertEqual(self.bbs()[0], ['MD1BOX', REGIO])
        self.assertIn('BBS call stays MD1BOX', out)


class TestSetupBox(_Box):
    def test_setup_box_with_regio(self):
        self.run_popt('--setup', '--call', 'MD1BOX', '--lang', 'EN', '--cli', 'BOX', '--regio', REGIO,
                      '--add-port', 'AXIP,0.0.0.0,10093')
        self.assertEqual(self.bbs()[0], ['MD1BOX', REGIO])

    def test_setup_box_without_regio_says_how(self):
        out = self.run_popt('--setup', '--call', 'MD1BOX', '--lang', 'EN', '--cli', 'BOX',
                            '--add-port', 'AXIP,0.0.0.0,10093')
        self.assertEqual(self.bbs()[0], ['MD1BOX', ''])
        self.assertIn(HINT, out)

    def test_setup_bad_regio_refused(self):
        self.run_popt('--setup', '--call', 'MD1BOX', '--lang', 'EN', '--cli', 'BOX', '--regio', '#HH.DEU.XX',
                      '--add-port', 'AXIP,0.0.0.0,10093', rc=2)
        self.assertEqual(self.bbs()[1], [])

    def test_setup_sysop_leaves_the_bbs_alone(self):
        self.run_popt('--setup', '--call', 'MD1ABC', '--lang', 'EN', '--add-port', 'AXIP,0.0.0.0,10093')
        self.assertEqual(self.bbs()[0], UNSET)


class TestBoxCfg(unittest.TestCase):
    def test_rules(self):
        from bbs import bbs_console_box as box
        self.assertEqual(box.box_cfg({}, 'md1box', REGIO), ({'user': 'MD1BOX', 'regio': REGIO}, []))
        new, notes = box.box_cfg({'user': 'MD1BOX', 'regio': REGIO}, 'MD2BOX')
        self.assertEqual(new, {'user': 'MD1BOX', 'regio': REGIO})
        self.assertEqual(len(notes), 1)
        new, notes = box.box_cfg({'user': 'NOCALL', 'regio': ''}, 'MD1BOX')
        self.assertEqual(new['user'], 'MD1BOX')
        self.assertIn(HINT, notes[-1])

    def test_check(self):
        from bbs import bbs_console_box as box
        self.assertEqual(box.check(''), ('', ''))
        self.assertEqual(box.check(' #hh.deu.eu '), (REGIO, ''))
        for bad in ('HH', '#HH.DEU.XX', '#H-H.DEU.EU'):
            with self.subTest(bad):
                self.assertTrue(box.check(bad)[1].startswith('--regio: '), box.check(bad))


if __name__ == '__main__':
    unittest.main()
