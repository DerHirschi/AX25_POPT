"""
B26 (R82 gap audit group B, P38): the older digi_cfg keys max_buff, max_n2, last_rx_fail_sec, digi_ssid_port and
digi_auto_port have a schema entry; ranges as in the digi tab (gui/settings/digi_model.LIMITS), never remote.
"""
import cli  # noqa: F401  (import order of the PoPT modules)
import unittest

from cfg.default_config import getNew_digi_cfg
from cfg.schema import digi

OLD_KEYS = ('max_buff', 'max_n2', 'last_rx_fail_sec', 'digi_ssid_port', 'digi_auto_port', 'digi_enabled',
            'managed_digi')


def entries() -> dict:
    return {e['path'].split('.')[-1]: e for e in digi.ENTRIES}


class TestOldDigiKeys(unittest.TestCase):
    def test_in_schema(self):
        ent = entries()
        for key in OLD_KEYS:
            self.assertIn(key, ent)
            self.assertFalse(ent[key]['remote'])
            self.assertEqual(ent[key]['owner'], 'DEV-AX25')

    def test_ranges_as_digi_tab(self):
        from gui.settings.digi_model import LIMITS
        ent = entries()
        for key in ('max_buff', 'max_n2', 'last_rx_fail_sec'):
            self.assertEqual(tuple(ent[key]['range']), tuple(LIMITS[key]), key)

    def test_defaults_valid(self):
        from cfg import cfg_schema as S
        defaults = getNew_digi_cfg()
        for key in OLD_KEYS:
            self.assertTrue(S.validate('digi_cfg.MD1ABC.' + key, defaults[key])[0], key)
        self.assertFalse(S.validate('digi_cfg.MD1ABC.max_n2', 16)[0])
        self.assertFalse(S.validate('digi_cfg.MD1ABC.last_rx_fail_sec', 5)[0])


    def test_every_default_key_has_entry(self):
        """ B26 follow-up: every key of getNew_digi_cfg is in the schema """
        self.assertEqual(set(getNew_digi_cfg()) - set(entries()), set())


if __name__ == '__main__':
    unittest.main()
