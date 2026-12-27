"""R72 hunt in the remote GUI: why a login ended. The listener says 'max_age' (core/ui_port/net/api.ENDED_WHY,
tokens.py), the GUI only knew 'max'; 'replaced', 'listener_stop' and the client's own 'cert_changed' /
'unavailable' got the general text. Every reason of the listener and of NetClient._lost now has its text or is
named as general on purpose (connect_model.WHY_OTHER), so a new one turns this red. After cert_changed no password
is asked on this client (it would be refused - SECURITY-448 SOLL 1): the click opens a second window, and the
tooltip of the status line says why. Values invented (calls MD<n>xxx, addresses 192.0.2.x, ports 10093+n)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from unittest.mock import patch

from cfg.string_tab_remote import STR_TABLE_REMOTE
from core.ui_port.net.api import ENDED_WHY
from gui.remote_connect import connect_model as cm
from gui.remote_connect.remote_link import RemoteLink
from gui.remote_connect.session import RemoteSession
from test_gui_remote_connect_r71 import FakeBar, FakeClient, FakeWin, tr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def client_whys() -> set:
    """ the reasons NetClient._lost(gen, '<why>') gives, read from its source """
    path = os.path.join(ROOT, 'core', 'ui_port', 'net', 'client.py')
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == '_lost' \
                and len(node.args) > 1:
            arg = node.args[1]
            consts = [arg] if isinstance(arg, ast.Constant) else \
                [arg.body, arg.orelse] if isinstance(arg, ast.IfExp) else []
            out.update(c.value for c in consts if isinstance(c, ast.Constant) and isinstance(c.value, str))
    return out


class TestWhy(unittest.TestCase):
    def test_every_reason_has_its_text_or_is_general_on_purpose(self):
        whys = set(ENDED_WHY) | client_whys()
        self.assertIn('max_age', whys)
        self.assertIn('cert_changed', whys)                     # the parser still finds the client's
        for why in sorted(whys):
            with self.subTest(why=why):
                if why in cm.WHY_OTHER:
                    self.assertEqual(cm.why_key(why), 'rcon_why_other')
                else:
                    self.assertNotEqual(cm.why_key(why), 'rcon_why_other')
        for key in set(cm.WHY_KEYS.values()):
            self.assertEqual(len(STR_TABLE_REMOTE[key]), 11, key)
            self.assertTrue(all(STR_TABLE_REMOTE[key]), key)

    def test_no_password_after_a_changed_certificate(self):
        self.assertTrue(cm.asks_password('lost', 'max_age'))
        self.assertFalse(cm.asks_password('lost', 'cert_changed'))


class TestCertChangedClick(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.bar, self.win = FakeBar(), FakeWin()
        self.session = RemoteSession(self.client, {'host': '192.0.2.5', 'port': 10094, 'tls': True,
                                                   'call': 'MD2ABC'}, {'role': 'admin'})
        RemoteLink(self.win, self.bar, tr, store=None).attach(self.session)

    def test_click_opens_a_second_window_and_the_tooltip_says_why(self):
        self.client.emit(state='lost', why='cert_changed')
        self.assertIn(tr('rcon_why_cert'), self.session.status(tr)[1])
        with patch('gui.remote_connect.remote_link.connect_dialog.open_dialog') as opened, \
                patch('gui.remote_connect.remote_launch.launch', return_value=True) as launch:
            self.assertTrue(self.bar.click())
        opened.assert_not_called()                              # no password for a refusal on this client
        launch.assert_called_once_with()

    def test_lost_otherwise_asks_the_password_here(self):
        self.client.emit(state='lost', why='max_age')
        self.assertIn(tr('rcon_why_max'), self.session.status(tr)[1])
        with patch('gui.remote_connect.remote_link.connect_dialog.open_dialog') as opened:
            self.bar.click()
        self.assertIs(opened.call_args[1]['client'], self.client)


if __name__ == '__main__':
    unittest.main()
