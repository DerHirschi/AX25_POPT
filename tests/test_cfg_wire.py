""" cfg_mirror wire form: the facade carries plain data only (core/ui_port/plain); the config has bytes (KISS
commands) and tuples (parm_PortParm: a socket address) that must come back as they were (DEV-Config, R53) """
import cli  # noqa: F401  (test convention: import cli first)
import unittest

from cfg_tmpdir import TmpDataDirMixin

from cfg import cfg_mirror as M
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG


class Wire(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True

    def _port(self, port_id=1):
        return dict(getNew_port_cfg(), parm_PortNr=port_id, parm_PortTyp='KISSTCP', parm_PortName='P1',
                    parm_PortParm=('192.0.2.1', 10093))

    def test_round_trip_keeps_bytes_and_tuples(self):
        from core.ui_port import wire
        from core.ui_port.plain import plain
        value = {1: self._port(), 'odd': {M.WIRE_BYTES: 'zz'}, 'odd2': {M.WIRE_TUPLE: 5}, 'empty': (), 'b': b''}
        with self.assertRaises(TypeError):
            plain(value)                                                # counter-check: not plain as it is
        sent = wire.loads(wire.dumps(plain(M.to_wire(value))))          # what a client gets over the network
        back = M.from_wire(sent)
        self.assertEqual(back, value)
        self.assertIs(type(back[1]['parm_PortParm']), tuple)
        self.assertIs(type(back[1]['parm_kiss_init_cmd'][0]), tuple)
        self.assertIs(type(back[1]['parm_kiss_init_cmd'][0][0]), bytes)
        self.assertEqual(M.from_wire(self._port()), self._port())       # a value without tags stays as it is

    def test_get_area_is_plain_and_set_area_takes_it_back(self):
        from core.ui_port.plain import plain
        self.cfg.set_port_CFG_fm_id(1, self._port())
        version, value = self.cfg.get_area('port_cfgs')
        plain(value)
        self.cfg.set_area('port_cfgs', value, version)
        port = self.cfg.get_port_CFGs()[1]
        self.assertEqual(port['parm_PortParm'], ('192.0.2.1', 10093))
        self.assertIs(type(port['parm_PortParm']), tuple)
        self.assertEqual(port['parm_kiss_init_cmd'], getNew_port_cfg()['parm_kiss_init_cmd'])
        ok, err, _v = M.apply_set('port_cfgs', {1: {M.WIRE_BYTES: 'no hex'}}, self.cfg.versions.get('port_cfgs'),
                                  cfg=self.cfg)
        self.assertEqual((ok, err), (False, M.ERR_INVALID))

    def test_mirror_set_sends_plain_data(self):
        from core.ui_port.plain import plain
        sent = []
        client = type('C', (), {'call': lambda _s, name, **args: sent.append(plain(args)) or 1})()
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        mirror.set('port_cfgs', {1: self._port()})
        self.assertEqual(M.from_wire(sent[0]['value'])[1]['parm_PortParm'], ('192.0.2.1', 10093))


if __name__ == '__main__':
    unittest.main()
