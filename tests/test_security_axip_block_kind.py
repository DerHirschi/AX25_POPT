""" R46 PRIO 44 SOLL-1 (SECURITY>AX25-41): the event kind 'axip_block' of DEV-AX25 is known everywhere:
rule kinds (recorded only, no rule), statistics group, CLI text and the GUI text in all languages. """
import unittest

from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security.cli_view import KIND_LABEL
from core.security.rules import EVENT_KINDS, RULE_DEFS
from core.security.stats import KIND_GROUP


class TestAxipBlockKind(unittest.TestCase):
    def test_known_recorded_only(self):
        self.assertIn('axip_block', EVENT_KINDS)
        for name, rule in RULE_DEFS.items():         # no rule bans or warns on it: only recorded
            self.assertNotIn('axip_block', rule.get('events', ()), name)

    def test_group_and_texts(self):
        self.assertEqual(KIND_GROUP.get('axip_block'), 'knock')
        self.assertEqual(KIND_LABEL.get('axip_block'), 'AXIP TX held back')
        texts = STR_TABLE_SECURITY['sec_kind_axip_block']
        self.assertEqual(len(texts), len(STR_TABLE_SECURITY['sec_kind_fwd_refused']))
        self.assertTrue(all(isinstance(t, str) and t.strip() for t in texts))


if __name__ == '__main__':
    unittest.main()
