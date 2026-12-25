"""Fern-GUI S2 (KOORDINATION>GUI-181): the MH window reaches the MH list only over its facade (gui/guiMH/mh_facade,
mh.* names) - the last door to the core itself, get_port_handler for the old BE tracer tab, is gone (the tab goes
over DEV-APRS' facade since order 5)."""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _names(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    return {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | \
        {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


class TestMhWindowWithoutCore(unittest.TestCase):
    def test_no_handler_door(self):
        for rel in ('gui/guiMH/guiMH.py', 'gui/guiMH/guiAPRS_be_tracer.py'):
            names = _names(rel)
            for door in ('get_PH_mainGUI', 'get_port_handler', 'get_popt_handler', 'get_MH', 'get_aprs_ais'):
                self.assertNotIn(door, names, f'{rel}: {door}')

    def test_mh_from_the_facade(self):
        with open(os.path.join(ROOT, 'gui/guiMH/guiMH.py'), encoding='utf-8') as f:
            self.assertIn('self._mh = FacadeMH(', f.read())


if __name__ == '__main__':
    unittest.main()
