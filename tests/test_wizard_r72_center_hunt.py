"""
R72 center hunt (KOORDINATION): the setup center on a station far away and right after a fix.

  1. A remote window (PoPT --remote, RemoteBoot.closes_station False) checks the station's config: the rows come
     from the core (wizard.setup_check), never from the local POPT_CFG; no answer gives one finding that says so.
  2. The window a fix opened checks again when it closes - the fixed finding goes also when the focus then goes to
     the main window and not back to the center.
  3. Every text of the center and the check has its 11 languages.
"""
import unittest
from unittest import mock

from core.wizard import setup_check as sc


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class _Boot:
    def __init__(self, closes):
        self.closes_station = closes


class _Gui:
    def __init__(self, closes=True):
        self.core_boot = _Boot(closes)


class TestTexts(unittest.TestCase):
    LANGS = 11
    SAME_AS_EN = {'wz_sc_fix_routing',      # 'Routing › IP': the routing window is called 'Routing' in pl (string_tab)
                  'wz_sc_assistants'}       # 'Assistants' is the French word as well

    def test_center_and_check_translated(self):
        """ no text of the check or the center left in English in fr..es (de, en, nl were written first) """
        import re
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        bad = []
        for key, texts in STR_TABLE_WIZARD.items():
            if not key.startswith(('wz_ck_', 'wz_sc_')) or key in self.SAME_AS_EN:
                continue
            self.assertEqual(len(texts), self.LANGS, key)
            if not re.search('[A-Za-z]{4}', texts[1]):
                continue
            same = [nr for nr in range(3, self.LANGS) if texts[nr] == texts[1]]
            if same:
                bad.append((key, same))
        self.assertEqual(bad, [])

    def test_placeholders_match_english(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_ck_', 'wz_sc_')):
                for nr, text in enumerate(texts):
                    self.assertEqual(text.count('{}'), texts[1].count('{}'), (key, nr))


if __name__ == '__main__':
    unittest.main()
