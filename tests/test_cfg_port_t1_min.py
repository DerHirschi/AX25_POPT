import cli  # noqa: F401  (import order: avoids circular imports)
"""
Port key parm_T1_min (R41 point 1, DEV-AX25 f05ef433, B-0465): an existing port without the key gets the
factory value on load and on import; a value set by the sysop stays. Skipped while the key is not on this branch.
"""
import unittest

from cfg import cfg_transfer as T
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

HAS_KEY = 'parm_T1_min' in getNew_port_cfg()


def _old_port(nr, **kw):
    conf = {k: v for k, v in getNew_port_cfg().items() if k != 'parm_T1_min'}      # a port saved before R41
    conf.update(parm_PortNr=nr, parm_PortName=f'P{nr}', parm_PortTyp='AXIP',
                parm_PortParm=('203.0.113.7', 10093 + nr), **kw)
    return conf


@unittest.skipUnless(HAS_KEY, 'parm_T1_min (DEV-AX25 f05ef433) not on this branch')
class PortT1MinTakeoverTest(TmpDataDirMixin, unittest.TestCase):
    def test_load_fills_the_factory_value(self):
        cfg = Main_CFG()
        cfg._config['port_cfgs'] = {0: _old_port(0, parm_T2=700),
                                    1: dict(_old_port(1), parm_T1_min=1500)}
        cfg._update_old_PORT_CFGs()
        ports = cfg._config['port_cfgs']
        self.assertEqual(ports[0]['parm_T1_min'], getNew_port_cfg()['parm_T1_min'])
        self.assertEqual(ports[0]['parm_T2'], 700)                          # other values of the sysop stay
        self.assertEqual(ports[1]['parm_T1_min'], 1500)

    def test_import_of_an_old_file_fills_the_factory_value(self):
        src = Main_CFG()
        src._config['port_cfgs'] = {0: _old_port(0)}
        doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['ports'])))
        self.assertNotIn('parm_T1_min', doc['sections']['ports']['port_cfgs'][0])
        dst = Main_CFG()
        dst._config['port_cfgs'] = {}
        T.apply_import(dst, doc, sections=['ports'], backup=False)
        self.assertEqual(dst.get_port_CFG_fm_id(0)['parm_T1_min'], getNew_port_cfg()['parm_T1_min'])


if __name__ == '__main__':
    unittest.main()
