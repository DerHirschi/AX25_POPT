"""logscan r42 (smoke): 'String table: no entry for key 'Ok'' at every start of the link holder settings - a
typo for 'OK'. Guard: every literal key the code asks the string table for (get_strTab('x'), _getTabStr('x'),
self._get('x') in gui/) exists, so no window logs that WARNING in normal operation. Keys built at run time
(f'bbs_tip_{key}', 'cv_mode_' + x) are not literal and not checked here."""
import os
import re
import unittest

from cfg.string_tab import STR_TABLE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# a quoted key that is the whole first argument (followed by ',' or ')')
CALL = re.compile(r"""\b(_getTabStr|get_strTab|self\._get)\(\s*(['"])([A-Za-z0-9_]+)\2\s*[,)]""")
SKIP_DIRS = {'tests', '.git', 'data', '__pycache__', 'venv', '.venv'}


def literal_keys():
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel_root = os.path.relpath(root, ROOT)
        for name in files:
            if not name.endswith('.py'):
                continue
            path = os.path.join(root, name)
            with open(path, encoding='utf-8', errors='replace') as file:
                for number, line in enumerate(file, 1):
                    for match in CALL.finditer(line):
                        func, key = match.group(1), match.group(3)
                        # self._get is the string lookup only in the GUI tabs (web/ has its own _get)
                        if func == 'self._get' and not rel_root.split(os.sep)[0] == 'gui':
                            continue
                        yield key, f'{os.path.join(rel_root, name)}:{number}'


class LiteralKeysTest(unittest.TestCase):
    def test_every_literal_key_exists(self):
        missing = sorted(f'{key} ({where})' for key, where in literal_keys() if key not in STR_TABLE)
        self.assertEqual(missing, [])

    def test_the_scan_finds_keys(self):
        keys = {key for key, _where in literal_keys()}
        self.assertIn('OK', keys)
        self.assertGreater(len(keys), 500)


if __name__ == '__main__':
    unittest.main()
