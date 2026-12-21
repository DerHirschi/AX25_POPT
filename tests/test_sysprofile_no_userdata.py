"""PRIO 62 (sketch §11.2): shipped system profiles and sample captures carry no user data.

Scans cfg/sysprofile/*.ini and tests/sysprofile_samples/ (both may still be empty: the loader and the first
profiles come with SP0/SP2). The checker itself is tested with built-up strings, so this file holds no
call-like word: 'Q' prefixes are not given to any station (ITU), the private IP is no one's address.
"""
import os
import unittest

import sysprofile_privacy as sp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _kinds(text, is_ini=False):
    return sorted({kind for _num, kind in sp.problems_in_text(text, is_ini)})


class CheckerTest(unittest.TestCase):
    def test_allowed_values_pass(self):
        text = '\n'.join((
            '[profile]', 'id = example-node', 'format = 1', 'versions = >=1.2, <2.0',
            '[detect]', 'banner = startswith "EXAMPLE-NODE"', 'version = after "Version "',
            '[login]', 'cmd = PASSWORD', 'ok_text = "Ok"',
            '[forward]', 'mode = w0rli',
            '# sample: MD1ABC-7 via MD2XY at 192.0.2.10 port 10093, <CALL>:<ALIAS>} 1 2 3 4 5',
        ))
        self.assertEqual(_kinds(text, True), [])

    def test_each_kind_is_found(self):
        call = 'Q' + 'Q9' + 'QQQ'
        cases = {
            'call': f'connected to {call}-2',
            'ip': 'host = ' + '.'.join(('10', '1', '2', '3')),
            'port': 'port = 8' + '080',
            'secret': 'sys_pw = ' + 'abc' + 'def',
            'locator': 'qth ' + 'AA' + '00' + 'AA',
            'mail': 'x' + '@' + 'example.org',
            'long': 'notes = ' + 'x' * (sp.VALUE_MAX + 1),
        }
        for kind, text in cases.items():
            with self.subTest(kind=kind):
                self.assertIn(kind, _kinds(text, True))

    def test_hit_is_not_quoted(self):
        call = 'Q' + 'Q9' + 'QQQ'
        for num, kind in sp.problems_in_text(f'a\nb {call}'):
            self.assertEqual((num, kind), (2, 'call'))


class ShippedFilesTest(unittest.TestCase):
    def test_no_user_data_in_profiles_and_samples(self):
        for path in sp.shipped_files(ROOT):
            with open(path, encoding='utf-8') as f:
                text = f.read()
            rel = os.path.relpath(path, ROOT)
            with self.subTest(file=rel):
                self.assertEqual(sp.problems_in_text(text, path.endswith('.ini')), [],
                                 f"{rel}: user data or overlong values (line, kind)")

    def test_profiles_live_in_cfg_not_data(self):
        # Koordination R37: shipped profiles are code area (cfg/sysprofile), data/ is the user's area
        self.assertFalse(os.path.isdir(os.path.join(ROOT, 'data', 'sysprofile')))


if __name__ == '__main__':
    unittest.main()
