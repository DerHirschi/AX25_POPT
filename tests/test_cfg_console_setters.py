import cli  # noqa: F401  (import order: avoids circular imports)
"""
Setters for console tools without GUI (CORE>CONFIG-22): add_station_call_to_port (H5, --add-station --port)
and set_web_listener (H1, --web sys|bbs on|off [--web-port N]). Both change nothing on bad input; the result
survives a save and a new load.
"""
import unittest

from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

PORT = 10093


class ConsoleSetters(TmpDataDirMixin, unittest.TestCase):

    def _cfg(self):
        cfg = Main_CFG()
        stat = getNew_station_cfg()
        stat['stat_parm_Call'] = 'MD1ABC'
        cfg.set_stat_CFG_fm_conf(stat)
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortTyp='AXIP', parm_PortParm=('', PORT), parm_StationCalls=['MD2XYZ'])
        cfg.set_port_CFG_fm_id(0, port)
        return cfg

    def _reload(self, cfg):
        cfg.save_MAIN_CFG_to_file()
        cfg.save_PORT_CFG_to_file()
        self.assertTrue(cfg.flush_saves(10))
        return Main_CFG()

    def test_add_station_call_to_port(self):
        cfg = self._cfg()
        self.assertTrue(cfg.add_station_call_to_port(0, 'MD1ABC'))
        self.assertTrue(cfg.add_station_call_to_port(0, 'MD1ABC'))            # already there: no duplicate
        self.assertEqual(cfg.get_stationCalls_fm_port(0), ['MD2XYZ', 'MD1ABC'])
        self.assertEqual(self._reload(cfg).get_stationCalls_fm_port(0), ['MD2XYZ', 'MD1ABC'])

    def test_add_station_call_refused(self):
        cfg = self._cfg()
        self.assertFalse(cfg.add_station_call_to_port(5, 'MD1ABC'))            # no such port
        self.assertFalse(cfg.add_station_call_to_port(0, 'MD9NOT'))            # no such station
        self.assertFalse(cfg.add_station_call_to_port('0', 'MD1ABC'))
        self.assertFalse(cfg.add_station_call_to_port(0, None))
        self.assertEqual(cfg.get_stationCalls_fm_port(0), ['MD2XYZ'])

    def test_set_web_listener(self):
        cfg = self._cfg()
        before = cfg.get_web_cfg()
        self.assertTrue(cfg.set_web_listener('sys', enabled=True, port=PORT + 1))
        self.assertTrue(cfg.set_web_listener('bbs', port=PORT + 2))
        web = self._reload(cfg).get_web_cfg()
        self.assertEqual((web['sys']['enabled'], web['sys']['port']), (True, PORT + 1))
        self.assertEqual((web['bbs']['enabled'], web['bbs']['port']), (before['bbs']['enabled'], PORT + 2))
        self.assertEqual(web['sys']['host'], before['sys']['host'])           # host/TLS untouched

    def test_set_web_listener_refused(self):
        cfg = self._cfg()
        before = cfg.get_web_cfg()
        for kwargs in (dict(area='mail', enabled=True), dict(area='sys', enabled='on'), dict(area='sys', port=0),
                       dict(area='sys', port=70000), dict(area='sys', port=True), dict(area='sys', port='10094')):
            with self.subTest(kwargs=kwargs):
                self.assertFalse(cfg.set_web_listener(**kwargs))
        self.assertEqual(cfg.get_web_cfg(), before)


if __name__ == '__main__':
    unittest.main()
