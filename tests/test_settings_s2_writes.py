"""Fern-GUI S2 Auftrag 4 (KOORDINATION>CONFIG-72): every settings window writes the config through the
config transaction (gui/settings/cfg_write.cfg_tx -> cfg.set), never with a POPT_CFG writer.

Per window: no POPT_CFG writer call left (set_/save_/del_/add_/request_save ...), except the ones that still wait
for a core command (LEFT, CONFIG>KOORDINATION-140), and at least one cfg_tx block. The architecture guard
(tests/test_ui_port_arch_s2.py) counts the same writes for all of gui/; this test names the window that slipped.
"""
import cli  # noqa: F401  (test convention: import cli first)
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRITE_PREFIXES = ('set_', 'save_', 'del_', 'add_', 'merge_', 'reset_', 'clear_')

WINDOWS = (
    'gui/settings/guiSettingsMain.py',
    'gui/settings/guiDigiSettings.py',
    'gui/settings/guiFTextSettings.py',
    'gui/settings/guiPRPSettings.py',
    'gui/settings/guiPrinterSettings.py',
    'gui/settings/guiDBSettings.py',
    'gui/settings/guiFTSettings.py',
    'gui/settings/guiNotifySettings.py',
    'gui/settings/guiGeneralSettings.py',
    'gui/settings/gui1WireSettings.py',
    'gui/settings/guiRxEchoSettings.py',
    'gui/settings/guiNetInventorySettings.py',
    'gui/settings/guiMonColorSettings.py',
    'gui/settings/guiGPIO_PinSetup.py',
    'gui/settings/guiWebSettings.py',
    'gui/settings/guiDxModeSettings.py',
    'gui/settings/guiBeaconSettings.py',
    'gui/settings/guiConverseSettings.py',
    'gui/settings/guiMCastSettings.py',
    'gui/settings/guiStationSettings.py',
    'gui/settings/guiPortSettings.py',
    'gui/settings/port_settings/tab.py',
)
# writes that remove a record: cfg.set never does that, the core command is still missing (list no. 2 and 23)
LEFT = {
    'gui/settings/guiPortSettings.py': ['del_port_CFG_fm_id'],                  # port.delete
    'gui/settings/guiStationSettings.py': ['del_stat_CFG_fm_call'] * 2,         # stat.delete (rename, delete)
}


def _tree(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return ast.parse(f.read())


def cfg_writes(tree) -> list:
    """ names of POPT_CFG writer methods called in the module """
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            recv = node.func.value
            if isinstance(recv, ast.Name) and recv.id == 'POPT_CFG' and (
                    node.func.attr.startswith(WRITE_PREFIXES) or node.func.attr == 'request_save'):
                out.append(node.func.attr)
    return sorted(out)


def tx_blocks(tree) -> int:
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.With):
            for item in node.items:
                call = item.context_expr
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == 'cfg_tx':
                    n += 1
    return n


class SettingsWrites(unittest.TestCase):

    def test_windows_write_through_the_transaction(self):
        for rel in WINDOWS:
            with self.subTest(window=rel):
                tree = _tree(rel)
                self.assertEqual(cfg_writes(tree), sorted(LEFT.get(rel, [])))
                self.assertGreater(tx_blocks(tree), 0)

    def test_counter_check(self):
        """ the scan finds a direct write and a missing transaction """
        tree = ast.parse("from cfg.popt_config import POPT_CFG\n"
                         "def save(x):\n    POPT_CFG.set_digi_CFG(x)\n    POPT_CFG.request_save()\n"
                         "    POPT_CFG.get_digi_CFG()\n")
        self.assertEqual(cfg_writes(tree), ['request_save', 'set_digi_CFG'])
        self.assertEqual(tx_blocks(tree), 0)
        self.assertEqual(tx_blocks(ast.parse("with cfg_tx(self) as tx:\n    tx.set_digi_CFG({})\n")), 1)

    def test_every_settings_window_is_listed(self):
        """ a settings module with a POPT_CFG writer that is not in WINDOWS: add it (and convert it) """
        base = os.path.join(ROOT, 'gui', 'settings')
        missing = []
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                if not name.endswith('.py'):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, name), ROOT).replace(os.sep, '/')
                if rel in WINDOWS or rel.startswith('gui/settings/cfg_transfer/'):
                    continue            # config import/export: own core command (list no. 27)
                if cfg_writes(_tree(rel)):
                    missing.append(rel)
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()
