"""R66 (GUI-2 bug hunt): the settings window's page '1-Wire' (gui/settings/settings_nav.py) had no string table
entry - every opening logged 'no entry for key 1-Wire'. Now an entry in every GUI language (a name, as 'GPIO')."""
import cli  # noqa: F401  (test convention: import cli first)
import logging
import unittest

from fnc.str_fnc import get_strTab
from log_assert import assert_no_logs


class OneWireKeyTest(unittest.TestCase):
    def test_every_language_without_warning(self):
        for lang in range(11):
            with assert_no_logs(self, level=logging.WARNING):
                self.assertEqual(get_strTab('1-Wire', lang), '1-Wire')


if __name__ == '__main__':
    unittest.main()
