"""
B25 (R82, KOORDINATION>AX25-99): channel access values per port type for NEW ports only (PORT_TYPE_DEFAULTS):
KISS TCP 30/63/10/10, KISS serial and 6PACK 50/63/10/15, kernel and AGWPE none. Old configs and the type free
getNew_port_cfg keep the values they had (migration 0).
"""
import cli  # noqa: F401  (import order of the PoPT modules)
import unittest

from cfg.default_config import PORT_TYPE_DEFAULTS, getNew_port_cfg, port_type_defaults

ACCESS = ('parm_kiss_TXD', 'parm_kiss_Pers', 'parm_kiss_Slot', 'parm_kiss_Tail')


def access(typ):
    values = port_type_defaults(typ)
    return tuple(values.get(k) for k in ACCESS)


class TestTable(unittest.TestCase):
    def test_values(self):
        self.assertEqual(access('KISSTCP'), (30, 63, 10, 10))
        self.assertEqual(access('KISSSER'), (50, 63, 10, 15))
        self.assertEqual(access('6PACK'), (50, 63, 10, 15))
        for typ in ('AX25KERNEL', 'AGWPE-TCP', 'AXIP', 'TELNET'):
            self.assertEqual(access(typ), (None,) * 4, typ)

    def test_type_free_defaults_unchanged(self):
        """ migration 0: missing keys of old configs are filled with the values of before """
        cfg = getNew_port_cfg()
        self.assertEqual(tuple(cfg[k] for k in ACCESS), (30, 80, 40, 15))

    def test_ranges(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        for typ, values in PORT_TYPE_DEFAULTS.items():
            for key in ACCESS:
                if key in values and key in PORT_LIMITS:
                    low, high = PORT_LIMITS[key]
                    self.assertTrue(low <= values[key] <= high, (typ, key))


if __name__ == '__main__':
    unittest.main()
