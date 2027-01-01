"""
R80 MUSS (KOORDINATION>TESTWACHE, SECURITY>PRP-103 MUSS 2, CORE>TESTWACHE-14): no admin setter reaches a remote
admin without a rule of core/ui_port/net_admin.py.

A command with role admin and local_only is open to a remote admin (N172 "alles steuern"). Each one of them (all
area modules loaded, core/ui_port/areas.load) is in exactly one of three cases:
  (a) ruled: CORE_ONLY, REMOTE_SYSTEM, ARG_RULES (FACADE_ITEMS and CFG_WRITERS are in it), STEP_UP,
      STEP_UP_ALWAYS or STEP_UP_IF (step-up when the call opens) - NOTICE_ALWAYS alone is no rule, SAFE_REMOTE neither (it only says "no file, no program",
      the guard r69 SOLL A - CORE>TESTWACHE-15);
  (b) net_admin.NOT_A_SETTER {name: reason}: writes no configuration area;
  (c) net_admin.SELF_CHECKED {name: reason}: writes, but checks itself (audit, warning, step-up as locally);
or it is a known gap: net_admin.KNOWN_GAPS {name: owner / finding} - a ratchet: never longer than KNOWN_GAPS_MAX
here, and empty for the R80 candidate (POPT_FUNK_R80_CANDIDATE=1).
A new admin command in none of them is red - the place to decide is net_admin.py (DEV-Core), the lists are Core's,
this test is the Testwache's. doc/specs/fern_gui_setter_inventar.md (made from the lists) names every listed
command. Tk-free, ~2 s (the area modules).
"""
import os
import unittest

import cli  # noqa: F401  import order of PoPT
from core.ui_port import areas, net_admin as na
from core.ui_port.commands import COMMANDS

# the ratchet: the number of KNOWN_GAPS may only go down - 23 on 42c1130ba (CORE>TESTWACHE-15), 1 on 21be96b67
# (CORE>TESTWACHE-17); lower it with Core
KNOWN_GAPS_MAX = 0
DOC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'doc', 'specs', 'fern_gui_setter_inventar.md')
CANDIDATE = bool(os.environ.get('POPT_FUNK_R80_CANDIDATE'))


def _ruled() -> dict:
    """ rule table -> names (a) """
    tables = {'CORE_ONLY': na.CORE_ONLY, 'REMOTE_SYSTEM': na.REMOTE_SYSTEM, 'ARG_RULES': na.ARG_RULES,
              'FACADE_ITEMS': getattr(na, 'FACADE_ITEMS', {}), 'CFG_WRITERS': getattr(na, 'CFG_WRITERS', ()),
              'STEP_UP': na.STEP_UP, 'STEP_UP_ALWAYS': getattr(na, 'STEP_UP_ALWAYS', ()),
              'STEP_UP_IF': getattr(na, 'STEP_UP_IF', {})}
    return {key: frozenset(value) for key, value in tables.items()}


def _lists() -> dict:
    return {key: dict(getattr(na, key, None) or {}) for key in ('NOT_A_SETTER', 'SELF_CHECKED', 'KNOWN_GAPS')}


class TestSetterInventory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        areas.load()
        cls.open_admin = sorted(name for name, cmd in COMMANDS.items()
                                if cmd.role == 'admin' and cmd.local_only)
        cls.ruled = _ruled()
        cls.lists = _lists()

    def _ruled_names(self) -> set:
        return set().union(*self.ruled.values())

    def test_lists_are_in_net_admin(self):
        missing = [key for key in self.lists if not hasattr(na, key)]
        self.assertEqual([], missing, 'net_admin.py: the inventory lists of CORE>TESTWACHE-14')

    def test_every_open_admin_command_is_decided(self):
        """ (a), (b), (c) or a known gap - else red: decide it in net_admin.py """
        decided = self._ruled_names() | set().union(*(set(v) for v in self.lists.values()))
        open_ = [name for name in self.open_admin if name not in decided]
        self.assertEqual([], open_, f'{len(open_)} admin commands open to a remote admin without a rule or an entry '
                                    f'in NOT_A_SETTER / SELF_CHECKED / KNOWN_GAPS (core/ui_port/net_admin.py)')

    def test_listed_names_exist_and_are_open_admin(self):
        known = set(self.open_admin)
        for key, entries in self.lists.items():
            with self.subTest(list=key):
                self.assertEqual([], sorted(set(entries) - known),
                                 f'{key}: no such command, or not admin + local_only (stale entry)')

    def test_every_entry_has_a_reason(self):
        for key, entries in self.lists.items():
            with self.subTest(list=key):
                self.assertEqual([], sorted(n for n, why in entries.items() if not str(why or '').strip()),
                                 f'{key}: an entry without a reason')

    def test_no_name_in_two_cases(self):
        seen = {}
        twice = []
        for key, entries in self.lists.items():
            for name in entries:
                if name in seen:
                    twice.append(f'{name}: {seen[name]} and {key}')
                seen[name] = key
        self.assertEqual([], twice)

    def test_no_listed_name_has_a_rule_already(self):
        """ (b) / (c) / a gap and a rule of (a) at once: the list is stale (the rule came, the entry stayed) """
        ruled = {name: key for key, names in self.ruled.items() for name in names}
        stale = sorted(f'{name} ({key}, ruled by {ruled[name]})' for key, entries in self.lists.items()
                       for name in entries if name in ruled)
        self.assertEqual([], stale)

    def test_notice_alone_is_no_rule(self):
        """ NOTICE_ALWAYS checks no argument: such a command needs (a), (b), (c) or a gap entry besides """
        others = self._ruled_names() | set().union(*(set(v) for v in self.lists.values()))
        alone = sorted(n for n in getattr(na, 'NOTICE_ALWAYS', {}) if n in self.open_admin and n not in others)
        self.assertEqual([], alone)

    def test_safe_remote_alone_is_no_rule(self):
        """ SAFE_REMOTE is 'no file, no program' only (CORE>TESTWACHE-15): an open admin command in it needs a case """
        others = self._ruled_names() | set().union(*(set(v) for v in self.lists.values()))
        alone = sorted(n for n in getattr(na, 'SAFE_REMOTE', {}) if n in self.open_admin and n not in others)
        self.assertEqual([], alone)

    def test_doc_names_every_listed_command(self):
        with open(DOC, encoding='utf-8') as f:
            doc = f.read()
        for key, entries in self.lists.items():
            with self.subTest(list=key):
                self.assertEqual([], sorted(n for n in entries if f'`{n}`' not in doc),
                                 f'{key}: not in doc/specs/fern_gui_setter_inventar.md (made from the lists)')

    def test_known_gaps_only_shrink(self):
        gaps = self.lists['KNOWN_GAPS']
        self.assertLessEqual(len(gaps), KNOWN_GAPS_MAX,
                             f'KNOWN_GAPS grew: {len(gaps)} > {KNOWN_GAPS_MAX} - a new setter needs a rule, not a gap')

    @unittest.skipUnless(CANDIDATE, 'only for the R80 candidate (POPT_FUNK_R80_CANDIDATE=1)')
    def test_no_gap_for_the_candidate(self):
        self.assertEqual({}, self.lists['KNOWN_GAPS'], 'R80 MUSS: every remote admin setter has its rule')


if __name__ == '__main__':
    unittest.main()
