import cli  # noqa: F401  (import order: avoids circular imports)
"""
Port timer keys parm_T1_min (R41 point 1, DEV-AX25 f05ef433, B-0465), parm_T1_jitter and parm_T1_max (R42,
B-0473/-0474/-0475): an existing port without the key gets the factory value on load and on import; a value set by
the sysop stays. Each key is checked once it is on this branch (getNew_port_cfg), skipped before.
"""
import unittest

from cfg import cfg_transfer as T
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

KEYS = ('parm_T1_min', 'parm_T1_jitter', 'parm_T1_max', 'parm_T1_hold_total')
PRESENT = tuple(k for k in KEYS if k in getNew_port_cfg())
HAS_KEY = bool(PRESENT)
# a value the sysop may have set, different from the factory value
SYSOP_VALUE = {'parm_T1_min': 1500, 'parm_T1_jitter': 0, 'parm_T1_max': 60000, 'parm_T1_hold_total': 900}


def _old_port(nr, **kw):
    conf = {k: v for k, v in getNew_port_cfg().items() if k not in KEYS}           # a port saved before R41
    conf.update(parm_PortNr=nr, parm_PortName=f'P{nr}', parm_PortTyp='AXIP',
                parm_PortParm=('203.0.113.7', 10093 + nr), **kw)
    return conf


@unittest.skipUnless(HAS_KEY, 'no port timer key of R41/R42 (DEV-AX25) on this branch')
class PortT1MinTakeoverTest(TmpDataDirMixin, unittest.TestCase):
    def test_load_fills_the_factory_value(self):
        cfg = Main_CFG()
        cfg._config['port_cfgs'] = {0: _old_port(0, parm_T2=700),
                                    1: dict(_old_port(1), **{k: SYSOP_VALUE[k] for k in PRESENT})}
        cfg._update_old_PORT_CFGs()
        ports = cfg._config['port_cfgs']
        for key in PRESENT:
            self.assertEqual(ports[0][key], getNew_port_cfg()[key], key)
            self.assertNotEqual(SYSOP_VALUE[key], getNew_port_cfg()[key], key)
            self.assertEqual(ports[1][key], SYSOP_VALUE[key], key)
        self.assertEqual(ports[0]['parm_T2'], 700)                          # other values of the sysop stay

    def test_import_of_an_old_file_fills_the_factory_value(self):
        src = Main_CFG()
        src._config['port_cfgs'] = {0: _old_port(0)}
        doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['ports'])))
        dst = Main_CFG()
        dst._config['port_cfgs'] = {}
        T.apply_import(dst, doc, sections=['ports'], backup=False)
        for key in PRESENT:
            self.assertNotIn(key, doc['sections']['ports']['port_cfgs'][0])
            self.assertEqual(dst.get_port_CFG_fm_id(0)[key], getNew_port_cfg()[key], key)


if __name__ == '__main__':
    unittest.main()
