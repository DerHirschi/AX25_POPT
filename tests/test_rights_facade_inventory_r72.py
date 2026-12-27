"""
R72 Fehlersuche Rechte 1 (KOORDINATION): every command and query of the S2 facade has a reviewed class for network
clients. N172 opens local_only to a remote admin, so a new admin name is reachable from the net the moment it is
registered - unless someone decided otherwise (CORE_ONLY, REMOTE_SYSTEM, ARG_RULES). This ratchet makes a new name,
a removed one or a changed role / way red until the snapshot tests/rights_facade_inventory.py is regenerated after
the review with DEV-Rechte and DEV-Security (see tests/rights_facade_inventory_lib.py).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from types import SimpleNamespace

from core.ui_port import net_admin as na
from rights_facade_inventory import INVENTORY
from rights_facade_inventory_lib import classify, current, load_all, render

HOW = (' - do NOT regenerate the snapshot to make this green: ask DEV-Security / DEV-Rechte for the class; only after'
       ' their post (its id in the commit message) regenerate tests/rights_facade_inventory.py')


def setUpModule():
    load_all()


class FacadeInventoryTest(unittest.TestCase):
    def test_no_new_name_without_a_class(self):
        new = sorted(set(current()) - set(INVENTORY))
        self.assertEqual(new, [], 'new facade names' + HOW)

    def test_no_name_gone_unnoticed(self):
        gone = sorted(set(INVENTORY) - set(current()))
        self.assertEqual(gone, [], 'facade names gone' + HOW)

    def test_role_and_way_unchanged(self):
        now = current()
        changed = sorted(f'{n}: {INVENTORY[n]} -> {now[n]}' for n in set(now) & set(INVENTORY)
                         if now[n] != INVENTORY[n])
        self.assertEqual(changed, [], 'changed class' + HOW)

    def test_snapshot_is_what_the_generator_writes(self):
        """ the file is generated, not edited by hand (sorted, one line per name) """
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rights_facade_inventory.py')
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), render(INVENTORY))

    def test_classify_follows_refusal(self):
        """ the class names what refusal() answers a network client (switch off, no arguments as a probe) """
        def entry(name, role='admin', local_only=True):
            return SimpleNamespace(name=name, role=role, local_only=local_only)
        cases = {'net': entry('x.open', 'operator', False), 'local': entry('x.op', 'operator'),
                 'core_only': entry(sorted(na.CORE_ONLY)[0]), 'admin': entry('x.never_listed')}
        old = na.remote_system_on
        na.remote_system_on = lambda: False
        try:
            for way, e in cases.items():
                with self.subTest(way=way):
                    self.assertEqual(classify(e).split(':', 1)[1].split('+')[0], way)
                    refused = na.refusal(e, 'net', 'admin' if way != 'local' else 'operator', probe=True)
                    self.assertEqual(bool(refused), way in ('local', 'core_only'))
            rs = entry(sorted(na.REMOTE_SYSTEM)[0])
            self.assertTrue(classify(rs).startswith('admin:remote_system'))
            self.assertTrue(na.refusal(rs, 'net', 'admin', probe=True))
        finally:
            na.remote_system_on = old

    def test_every_core_only_and_remote_system_name_exists(self):
        """ a name in the net_admin tables that is not registered protects nothing (spelling, a renamed command) """
        now = current()
        for table in ('CORE_ONLY', 'REMOTE_SYSTEM', 'STEP_UP'):
            with self.subTest(table=table):
                self.assertEqual(sorted(n for n in getattr(na, table) if n not in now), [])


if __name__ == '__main__':
    unittest.main()
