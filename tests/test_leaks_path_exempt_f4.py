"""
KOORDINATION (after F4, R82): the UI audit of a cfg.patch names its paths as dotted keys
('0.parm_axip_i_dupe_s', '0.parm_telnet.show_monitor'); leaks.redact took them as address keys and wrote '***'
although NOT_ADDR_KEYS frees exactly those names. leaks._KeyRule now counts an exact exception per part of a dotted
key: a path is a secret / address if a part that is no exception matches - the same answer as the pattern for every
path without an exception part. Inventions only.
"""
import cli  # noqa: F401  (import order)
import unittest

from core.ui_port import commands, leaks


class TestPathParts(unittest.TestCase):
    def test_exception_parts_are_plain(self):
        for key in ('0.parm_axip_i_dupe_s', '0.parm_telnet.show_monitor', '3.parm_telnet.max_per_ip',
                    '1.parm_dcd_gpio_pin', 'PARM_AXIP_WATCH.x'):
            with self.subTest(key=key):
                self.assertIsNone(leaks.ADDR_KEY.search(key))
                self.assertIsNone(leaks.SECRET_KEY.search(key))

    def test_secret_and_address_parts_still_count(self):
        """ counter-check: a part that is no exception still matches, also behind or before an exception """
        for rule, key in ((leaks.ADDR_KEY, '0.parm_telnet.host'), (leaks.ADDR_KEY, '0.parm_axip_add'),
                          (leaks.ADDR_KEY, 'parm_axip_i_dupe_s.ip'), (leaks.SECRET_KEY, '0.parm_telnet.pw'),
                          (leaks.SECRET_KEY, 'stat.MD1ABC.stat_parm_pw'), (leaks.SECRET_KEY, '1.parm_dcd_gpio_pin.pin'),
                          (leaks.ADDR_KEY, '0.parm_axip_i_dupe_s_x')):
            with self.subTest(key=key):
                self.assertIsNotNone(rule.search(key))

    def test_same_as_the_pattern_without_exception_parts(self):
        keys = ('a.b', 'x.host', 'host.x', 'a.pw.b', 'a.pin', 'pin_17.remote_max_s', 'axip.0', 'a.telnetx.b',
                'parm_axip_port', '.', 'a..ip', 'ip.', '')
        for rule in (leaks.ADDR_KEY, leaks.SECRET_KEY):
            for key in keys:
                with self.subTest(rule=rule.pattern[:20], key=key):
                    self.assertEqual(bool(rule.search(key)), bool(rule._re.search(key)))

    def test_audit_of_a_patch(self):
        kept = commands._audit_args('cfg.patch', {'area': 'port_cfgs', 'changes': {
            '0.parm_axip_i_dupe_s': 5, '0.parm_telnet.show_monitor': True, '0.parm_telnet.host': '192.0.2.7',
            '0.parm_telnet.pw': 'geheim'}})
        self.assertEqual(kept['changes'], {'0.parm_axip_i_dupe_s': 5, '0.parm_telnet.show_monitor': True,
                                           '0.parm_telnet.host': '***', '0.parm_telnet.pw': '***'})

    def test_not_a_str_and_pos_as_before(self):
        self.assertIsNone(leaks.SECRET_KEY.search('xx_pw', 5))       # pos: the pattern's own search
        self.assertIsNotNone(leaks.SECRET_KEY.search('xx_pw', 2))


if __name__ == '__main__':
    unittest.main()
