"""
PLAN_PROTOKOLL P3: EAX.25 port keys (ax25/ax25_l3/eax_config.py) - defaults equal to the port config
defaults, normalize never raises, modes as text (DEV-Config CONFIG>PLAN-PROTOKOLL-1).
"""
import unittest

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l3.eax_config import EAX_MODES, eax_mode_of, getNew_eax_cfg, normalize_eax_cfg
from cfg.default_config import getNew_port_cfg


class TestEaxConfig(unittest.TestCase):

    def test_port_defaults_match(self):
        port = getNew_port_cfg()
        for key, value in getNew_eax_cfg().items():
            self.assertEqual(port[key], value, key)
            self.assertIs(type(port[key]), type(value), key)

    def test_defaults(self):
        cfg = normalize_eax_cfg({})
        self.assertEqual(cfg, dict(parm_eax_mode='accept', parm_eax_maxframe=32, parm_eax_fallback_tries=2,
                                   parm_eax_burst_max_s=10.0, parm_eax_xid_answer_s=60, parm_eax_dm_fallback=True,
                                   parm_eax_xid=False))
        self.assertEqual(normalize_eax_cfg(None), cfg)
        self.assertEqual(normalize_eax_cfg('x'), cfg)

    def test_mode(self):
        for mode in EAX_MODES:
            self.assertEqual(eax_mode_of(mode), mode)
        self.assertEqual(eax_mode_of(' OFF '), 'off')
        self.assertEqual([eax_mode_of(i) for i in range(4)], list(EAX_MODES))
        self.assertEqual(eax_mode_of('2'), 'try')
        for bad in ('of', '', None, 7, -1, True, 1.0, ['off']):
            self.assertEqual(eax_mode_of(bad), 'accept', bad)

    def test_clamp(self):
        cfg = normalize_eax_cfg(dict(parm_eax_maxframe=200, parm_eax_fallback_tries=0, parm_eax_burst_max_s=-3,
                                     parm_eax_dm_fallback='yes'))
        self.assertEqual((cfg['parm_eax_maxframe'], cfg['parm_eax_fallback_tries'], cfg['parm_eax_burst_max_s'],
                          cfg['parm_eax_dm_fallback']), (63, 1, 0.5, True))
        cfg = normalize_eax_cfg(dict(parm_eax_maxframe='12', parm_eax_fallback_tries='x', parm_eax_burst_max_s=float('nan'),
                                     parm_eax_dm_fallback=False))
        self.assertEqual((cfg['parm_eax_maxframe'], cfg['parm_eax_fallback_tries'], cfg['parm_eax_burst_max_s'],
                          cfg['parm_eax_dm_fallback']), (12, 2, 10.0, False))
        self.assertEqual(normalize_eax_cfg(dict(parm_eax_maxframe=True))['parm_eax_maxframe'], 32)

    def test_old_port_cfg_gets_keys(self):
        """ _update_old_PORT_CFGs fills missing keys from getNew_port_cfg (no migration needed) """
        old = {k: v for k, v in getNew_port_cfg().items() if not k.startswith('parm_eax_')}
        self.assertEqual(normalize_eax_cfg(old), getNew_eax_cfg())


if __name__ == '__main__':
    unittest.main()
