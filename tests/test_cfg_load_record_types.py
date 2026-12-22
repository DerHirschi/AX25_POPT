import cli  # noqa: F401  (import order: avoids circular imports)
"""
Old configs hunt (KOORDINATION>CONFIG-37), finding 3: station and port values of a wrong type were taken as they
were (a call list stored as text became the calls 'M', 'D', ... in get_stationCalls_fm_port). Now converted where
the meaning is plain (text -> one-entry list, number as text -> number), else the factory value, with one WARNING
per record. A file holding no record leaves the station/port out (ERROR), the file stays as it is.
"""
import os
import pickle
import unittest

from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG, _typed_value
from cfg_tmpdir import TmpDataDirMixin


def dump(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as file:
        pickle.dump(data, file, 2)


def port(**kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='AXIP', parm_PortParm=('', 10093),
               parm_StationCalls=['MD1ABC'])
    cfg.update(kw)
    return cfg


class TypedValue(unittest.TestCase):

    def test_rules(self):
        self.assertEqual(_typed_value(3, '7'), (True, 7))
        self.assertEqual(_typed_value(3, 'x'), (False, None))
        self.assertEqual(_typed_value(1.5, 2), (True, 2))
        self.assertEqual(_typed_value(True, 0), (True, 0))
        self.assertEqual(_typed_value(True, 'yes'), (False, None))
        self.assertEqual(_typed_value([], 'MD1ABC'), (True, ['MD1ABC']))
        self.assertEqual(_typed_value([], ' '), (True, []))
        self.assertEqual(_typed_value(('', 0), ['192.0.2.1', 10093]), (True, ['192.0.2.1', 10093]))
        self.assertEqual(_typed_value(('', 0), None), (False, None))
        self.assertEqual(_typed_value({}, []), (False, None))
        self.assertEqual(_typed_value('', 5), (False, None))
        self.assertEqual(_typed_value(None, object), (True, object))
        # older versions: KISS commands as bytes (converted by ax25Kiss), kept as they are
        self.assertEqual(_typed_value([(b'\x1b@K', True)], b'\x1b@K\r'), (True, b'\x1b@K\r'))
        self.assertEqual(_typed_value('', b'text'), (True, b'text'))


class Records(TmpDataDirMixin, unittest.TestCase):

    def test_port_values(self):
        dump('data/port0.popt', port(parm_StationCalls='MD1ABC', parm_PortParm=None, parm_MaxFrame='4'))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            cfg = Main_CFG()
        got = cfg.get_port_CFGs()[0]
        self.assertEqual(cfg.get_stationCalls_fm_port(0), ['MD1ABC'])
        self.assertEqual((got['parm_PortParm'], got['parm_MaxFrame']), (getNew_port_cfg()['parm_PortParm'], 4))
        self.assertIn('Port CFG 0: values of a wrong type', '\n'.join(logs.output))

    def test_station_values(self):
        st = dict(getNew_station_cfg(), stat_parm_Call=None, stat_parm_cli=3)
        dump('data/userdata/MD1ABC/statMD1ABC.popt', st)
        with self.assertLogs('PoPT', level='WARNING'):
            cfg = Main_CFG()
        got = cfg.get_stat_CFGs()['MD1ABC']
        self.assertEqual(got['stat_parm_Call'], 'MD1ABC')                 # the folder name is the call
        self.assertEqual(got['stat_parm_cli'], getNew_station_cfg()['stat_parm_cli'])

    def test_no_record(self):
        dump('data/port0.popt', ['x'])
        dump('data/userdata/MD1ABC/statMD1ABC.popt', 'garbage')
        with self.assertLogs('PoPT', level='ERROR'):
            cfg = Main_CFG()
        self.assertEqual((cfg.get_port_CFGs(), cfg.get_stat_CFGs()), ({}, {}))
        with open('data/port0.popt', 'rb') as file:
            self.assertEqual(pickle.load(file), ['x'])                     # the file stays

    def test_good_values_silent(self):
        dump('data/port0.popt', port(parm_PortParm=['192.0.2.1', 10093]))
        dump('data/userdata/MD1ABC/statMD1ABC.popt', dict(getNew_station_cfg(), stat_parm_Call='MD1ABC'))
        with self.assertLogs('PoPT', level='INFO') as logs:          # other lines (file modes, no main file) may come
            cfg = Main_CFG()
        self.assertNotIn('wrong type', '\n'.join(logs.output))
        self.assertEqual(list(cfg.get_port_CFGs()[0]['parm_PortParm']), ['192.0.2.1', 10093])


if __name__ == '__main__':
    unittest.main()
