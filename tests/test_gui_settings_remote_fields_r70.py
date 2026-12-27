"""PRIO 98 (KOORDINATION order R70 a): settings pages over the network never open the file dialog of the GUI's computer
for a path of the core's computer, and list no serial ports of the GUI's computer as the core's - they say why
(gui/settings/remote_fields.py). Locally nothing changes. Ratchets: every file dialog in gui/settings asks
refuse_picker first (the config transfer excepted: its files are the user's on this computer on purpose), no
comports() outside remote_fields. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from gui.settings import core_link, remote_fields

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui', 'settings')
GUI_LOCAL = {os.path.join('cfg_transfer', 'tab.py')}      # export / import: a file of the user, here on purpose


class Client(UiClient):
    def __init__(self, origin):
        self.origin = origin


def win(origin='net'):
    return SimpleNamespace(ui_client=Client(origin))


class TestHelper(unittest.TestCase):
    def test_remote(self):
        self.assertTrue(core_link.remote(win('net')))
        self.assertFalse(core_link.remote(win('local')))
        self.assertFalse(core_link.remote(SimpleNamespace()))
        self.assertTrue(core_link.remote(SimpleNamespace(_root_win=win('net'))))      # a tab of the main window

    def test_picker_refused_over_the_net_only(self):
        with mock.patch('tkinter.messagebox.showinfo') as box:
            self.assertTrue(remote_fields.refuse_picker(win('net')))
            self.assertFalse(remote_fields.refuse_picker(win('local')))
        self.assertEqual(box.call_count, 1)
        self.assertEqual(box.call_args[1]['message'], remote_fields.text(remote_fields.PICKER_KEY))

    def test_serial_ports(self):
        ports = [SimpleNamespace(device='/dev/ttyUSB7')]
        with mock.patch('serial.tools.list_ports.comports', return_value=ports) as comports:
            self.assertEqual(remote_fields.serial_ports(win('net')), (list(remote_fields.DEFAULT_PORTS), True))
            comports.assert_not_called()
            self.assertEqual(remote_fields.serial_ports(win('local')), (['/dev/ttyUSB7'], False))
        with mock.patch('serial.tools.list_ports.comports', return_value=[]):
            self.assertEqual(remote_fields.serial_ports(win('local')), (list(remote_fields.DEFAULT_PORTS), False))

    def test_a_page_over_the_net(self):
        from gui.settings.guiDBSettings import DBSettings
        page = win('net')
        with mock.patch('tkinter.messagebox.showinfo'), \
                mock.patch('gui.settings.guiDBSettings.filedialog.askdirectory') as ask:
            DBSettings._browse(page, 'path')
        ask.assert_not_called()


def _dialog_calls(fn) -> list:
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr.startswith('ask') \
                and isinstance(node.func.value, ast.Name) and node.func.value.id in ('filedialog', 'fd'):
            out.append(node.lineno)
    return out


def _asks_first(fn) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'refuse_picker'
               for n in ast.walk(fn))


class TestRatchet(unittest.TestCase):
    def files(self):
        for base, _dirs, names in os.walk(ROOT):
            for name in names:
                if name.endswith('.py'):
                    path = os.path.join(base, name)
                    yield os.path.relpath(path, ROOT), path

    def test_every_file_dialog_asks_first(self):
        missing, found = [], 0
        for rel, path in self.files():
            if rel in GUI_LOCAL:
                continue
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read())
            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and _dialog_calls(fn):
                    found += 1
                    if not _asks_first(fn):
                        missing.append(f'{rel}:{fn.lineno} {fn.name}')
        self.assertEqual(missing, [])
        self.assertGreaterEqual(found, 8)           # DB, FT, printer, remote GUI, web, Direwolf, station, pipe tool

    def test_no_comports_outside_the_helper(self):
        bad = []
        for rel, path in self.files():
            with open(path, encoding='utf-8') as f:
                if 'comports(' in f.read() and rel != 'remote_fields.py':
                    bad.append(rel)
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
