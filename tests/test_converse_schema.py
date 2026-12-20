"""
Config schema of the converse (cfg/schema/converse.py) against cfg/converse_cfg.py, the one source
of defaults and limits.
"""
import unittest

from cfg import converse_cfg as cc
from cfg.schema import converse as sch


class ConverseSchemaTest(unittest.TestCase):
    def test_paths_exist_in_the_defaults(self):
        fresh = cc.getNew_converse_cfg()
        for entry in sch.ENTRIES:
            section, key = entry['path'].split('.', 1)
            self.assertEqual(section, 'converse')
            self.assertIn(key, fresh, entry['path'])
            self.assertIn(entry['group'], sch.GROUPS, entry['path'])

    def test_ranges_from_converse_cfg(self):
        for key, (low, high) in cc.LIMITS.items():
            entry = [e for e in sch.ENTRIES if e['path'] == 'converse.' + key]
            self.assertEqual(len(entry), 1, key)
            self.assertEqual(entry[0]['range'], (low, high), key)
            self.assertTrue(low <= cc.getNew_converse_cfg()[key] <= high, key)

    def test_hostname_length(self):
        self.assertEqual(cc.normalize_hostname('md1n.abcd'), 'md1n.abcd')     # 9 characters
        self.assertEqual(cc.normalize_hostname('md1n.abcde'), '')             # 10: refused
        entry = [e for e in sch.ENTRIES if e['path'] == 'converse.hostname'][0]
        self.assertEqual(entry['max_len'], 9)

    def test_only_the_rate_limit_is_remote(self):
        remote = sorted(e['path'] for e in sch.ENTRIES if e['remote'])
        self.assertEqual(remote, ['converse.rate_lines', 'converse.rate_window'])

    def test_texts(self):
        for entry in sch.ENTRIES:
            self.assertEqual(len(entry['label']), 2, entry['path'])
            self.assertTrue(all(entry['label']), entry['path'])
            self.assertTrue(entry['help'] == () or all(entry['help']), entry['path'])
            self.assertEqual(entry['owner'], 'DEV-Converse')


if __name__ == '__main__':
    unittest.main()
