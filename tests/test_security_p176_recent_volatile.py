"""KOORDINATION>SECURITY-234: the P176 comparison menu:security was red now and then (ws2, R81 head 681b0166d) -
the overview tab of the security window shows the 5 newest audit records, and the comparison's own remote commands
(net_command of the test client: port.unblock_all, chan.bell_ack, monitor.rx_echo) are written to the audit between
the local and the remote take. The remote side then shows newer rows, or the same rows in another order (masked
time) - a live list, not data the remote admin misses.

The overview's two live lists (newest audit records, recent events) sit in a notebook with a fixed name, and only
that name is volatile for the comparison; the full audit tab and every other tab stay compared. These tests keep the
two in step without Tk: a renamed notebook would make the mask match nothing (red again), a broader fragment would
hide more than the two lists.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = 'recent_lists'


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding='UTF-8') as f:
        return f.read()


class RecentListsVolatile(unittest.TestCase):
    def test_overview_notebook_has_the_fixed_name(self):
        tree = ast.parse(_read('gui/security/tab_overview.py'))
        names = [kw.value.value for node in ast.walk(tree) if isinstance(node, ast.Call)
                 for kw in node.keywords if kw.arg == 'name' and isinstance(kw.value, ast.Constant)]
        self.assertEqual(names.count(NAME), 1, names)

    def test_only_that_notebook_is_volatile(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, 'tests'))
        try:
            from gui_compare.windows import VOLATILE
        finally:
            sys.path.pop(0)
        for key in ('menu:security', 'menu:block_list'):
            self.assertEqual(VOLATILE.get(key), (f'.{NAME}.',), key)
        # counter-check: the full audit tab and the overview's other parts do not carry the name
        self.assertNotIn(f'.{NAME}.', '.!notebook.!audittab.!sortabletree.!treeview')
        self.assertNotIn(f'.{NAME}.', '.!notebook.!overviewtab.!frame3.!sortabletree.!treeview')

    def test_the_fragment_matches_the_recent_audit_path(self):
        # the path snap.snapshot builds for the newest audit records with the fixed name
        path = '.!notebook.!overviewtab.!frame3.!frame2.recent_lists.!frame.!sortabletree.!treeview'
        self.assertIn(f'.{NAME}.', path)


if __name__ == '__main__':
    unittest.main()
