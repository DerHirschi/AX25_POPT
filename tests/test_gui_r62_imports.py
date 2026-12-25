"""GUI-194 (R62, Fern-GUI S2): core imports of gui/ taken out - the old names stay (identity), the GUI files do
not import the core runtime for them any more. Tk free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _imports(rel: str) -> list:
    """ [(module, names)] of every absolute import in a file, at any depth """
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level:
            out.append((node.module, [a.name for a in node.names]))
        elif isinstance(node, ast.Import):
            out += [(a.name, []) for a in node.names]
    return out


class TestDamaModel(unittest.TestCase):
    PURE = ('MARK_OUR_MASTER', 'MARK_OUR_USER', 'SLAVE_REASONS', 'USER_STATES', '_text', 'diag_ports',
            'event_rows', 'master_head', 'master_rows', 'mh_dama_label', 'mh_masters_by_port', 'norm_call',
            'own_dama', 'port_label', 'port_summary', 'reason_text', 'secs', 'slave_head', 'slave_rows',
            'state_text')

    def test_old_names_are_the_same_objects(self):
        from ax25.ax25_ports import dama_diag
        from gui.dama import model
        for name in self.PURE:
            with self.subTest(name):
                self.assertIs(getattr(model, name), getattr(dama_diag, name))

    def test_no_star_import_and_no_live_port_helper(self):
        """ only listed names: port_snapshots asks live port objects, the window reads dama.ports """
        got = [names for module, names in _imports('gui/dama/model.py') if module == 'ax25.ax25_ports.dama_diag']
        self.assertEqual(len(got), 1)
        self.assertEqual(sorted(got[0]), sorted(self.PURE))


class TestStationMonitorModel(unittest.TestCase):
    def test_no_core_import(self):
        self.assertEqual([m for m, _n in _imports('gui/station_monitor/model.py') if m.startswith('core.diag')], [])

    def test_without_a_snapshot_function_an_error(self):
        """ no hidden way into the core: the poller counts an error, the dump names it """
        from gui.station_monitor import model as M
        poller = M.SnapshotPoller(object(), 'MD1XYZ')
        poller._run()
        self.assertEqual((poller.latest, poller.errors, poller.busy), (None, 1, False))
        got = []
        M.save_station_dump(object(), 'MD1XYZ', done=lambda p, e: got.append((p, e))).join(5)
        self.assertEqual(got, [('', 'LookupError: ' + M.NO_SOURCE)])


class TestPureNames(unittest.TestCase):
    def test_only_the_pure_dama_names_are_free(self):
        from tests import test_ui_port_arch_s2 as S2
        self.assertEqual(S2.IMPORT_PURE_NAMES['ax25.ax25_ports.dama_diag'], frozenset(TestDamaModel.PURE))
        self.assertEqual(S2.scan_source('from ax25.ax25_ports.dama_diag import own_dama, secs\n', 'gui/x.py'), {})
        for src in ('from ax25.ax25_ports.dama_diag import *\n',
                    'from ax25.ax25_ports.dama_diag import port_snapshots\n',
                    'from ax25.ax25_ports.dama_diag import secs, _snapshot_failed\n',
                    'import ax25.ax25_ports.dama_diag\n'):
            with self.subTest(src):
                self.assertEqual(S2.scan_source(src, 'gui/x.py'), {'runtime_import': 1})


if __name__ == '__main__':
    unittest.main()
