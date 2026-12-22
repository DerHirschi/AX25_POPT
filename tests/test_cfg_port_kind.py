import cli  # noqa: F401  (import order: avoids circular imports)
"""
Port switch 'is radio' (PRIO 43, cfg/port_kind.py): port config key parm_port_kind 'auto' | 'radio' | 'ip'.
Default 'auto' derives the kind from the port type; a set value wins. Old port configs get 'auto' (behaviour
unchanged), the schema describes the key, export/import carry it.
"""
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg.port_kind import (KIND_IP, KIND_RADIO, PORT_KIND_KEY, PORT_KINDS, RADIO_PORT_TYPES, kind_of_type,
                           normalize_port_kind, port_kind)
from cfg_tmpdir import TmpDataDirMixin

IP_TYPES = ('AXIP', 'TELNET', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL', 'INTERN', '', None, 'UNKNOWN')


class PortKindTest(unittest.TestCase):
    def test_default_auto(self):
        self.assertEqual(getNew_port_cfg()[PORT_KIND_KEY], 'auto')
        self.assertEqual(PORT_KINDS, ('auto', 'radio', 'ip'))

    def test_normalize(self):
        for value in PORT_KINDS:
            self.assertEqual(normalize_port_kind(value), value)
        for value in (None, '', 'RADIO', 'funk', True, 1, ['ip'], {'ip': 1}):
            with self.subTest(value=value):
                self.assertEqual(normalize_port_kind(value), 'auto')

    def test_auto_by_type(self):
        for typ in ('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP', 'MESHTASTIC', 'MESHCORE', 'kisstcp'):
            with self.subTest(typ=typ):
                self.assertEqual(kind_of_type(typ), KIND_RADIO)
                self.assertEqual(port_kind({'parm_PortTyp': typ, PORT_KIND_KEY: 'auto'}), KIND_RADIO)
        for typ in IP_TYPES:
            with self.subTest(typ=typ):
                self.assertEqual(kind_of_type(typ), KIND_IP)
                self.assertEqual(port_kind({'parm_PortTyp': typ}), KIND_IP)

    def test_set_value_wins(self):
        self.assertEqual(port_kind({'parm_PortTyp': 'KISSTCP', PORT_KIND_KEY: 'ip'}), KIND_IP)
        self.assertEqual(port_kind({'parm_PortTyp': 'AXIP', PORT_KIND_KEY: 'radio'}), KIND_RADIO)
        self.assertEqual(port_kind({'parm_PortTyp': 'AXIP', PORT_KIND_KEY: 'bogus'}), KIND_IP)   # invalid = auto

    def test_no_cfg(self):
        self.assertEqual(port_kind(None), KIND_IP)          # unknown port: safe side
        self.assertEqual(port_kind({}), KIND_IP)

    def test_radio_types_unchanged(self):
        # the list DEV-Statistik used before PRIO 43 (core/statistics/port_provider.py), unchanged
        self.assertEqual(RADIO_PORT_TYPES, frozenset(('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP',
                                                      'MESHTASTIC', 'MESHCORE')))


class OldConfigTest(TmpDataDirMixin, unittest.TestCase):
    def test_old_port_cfg_gets_auto(self):
        cfg = Main_CFG()
        old = getNew_port_cfg()
        del old[PORT_KIND_KEY]
        old.update(parm_PortNr=3, parm_PortTyp='KISSTCP')
        cfg._config['port_cfgs'] = {3: old}
        cfg._update_old_PORT_CFGs()
        self.assertEqual(cfg.get_port_CFG_fm_id(3)[PORT_KIND_KEY], 'auto')
        self.assertEqual(port_kind(cfg.get_port_CFG_fm_id(3)), KIND_RADIO)

    def test_set_value_kept(self):
        cfg = Main_CFG()
        conf = dict(getNew_port_cfg(), parm_PortNr=4, parm_PortTyp='KISSTCP', **{PORT_KIND_KEY: 'ip'})
        cfg._config['port_cfgs'] = {4: conf}
        cfg._update_old_PORT_CFGs()
        self.assertEqual(port_kind(cfg.get_port_CFG_fm_id(4)), KIND_IP)


class SchemaTest(unittest.TestCase):
    def test_entry(self):
        entry = S.find('port_cfgs.3.' + PORT_KIND_KEY)
        self.assertIsNotNone(entry)
        self.assertEqual(entry['type'], 'choice')
        self.assertEqual(entry['group'], 'port.stat')
        self.assertEqual(entry['area'], 'port_stat')
        self.assertFalse(entry['remote'])
        self.assertEqual(tuple(value for value, _name in entry['choices']), PORT_KINDS)

    def test_validate(self):
        self.assertTrue(S.validate('port_cfgs.0.' + PORT_KIND_KEY, 'ip')[0])
        self.assertFalse(S.validate('port_cfgs.0.' + PORT_KIND_KEY, 'funk')[0])


class TransferTest(TmpDataDirMixin, unittest.TestCase):
    def test_exported(self):
        src = Main_CFG()
        src._config['port_cfgs'] = {2: dict(getNew_port_cfg(), parm_PortNr=2, parm_PortTyp='AX25KERNEL',
                                            **{PORT_KIND_KEY: 'ip'})}
        doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['ports'])))
        ports = doc['sections']['ports']['port_cfgs']
        conf = ports.get(2, ports.get('2'))
        self.assertEqual(conf[PORT_KIND_KEY], 'ip')


if __name__ == '__main__':
    unittest.main()
