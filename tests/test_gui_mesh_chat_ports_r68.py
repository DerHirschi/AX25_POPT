import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #13): the mesh chat window read meshchat.ports three times while it
opened (port box, state, destinations) and on every key of the text while no port was chosen - over a network a
round trip each. The model reuses an answer for PORTS_REUSE_S (bridges and links change seldom), then asks again.
Tk-free."""
import unittest

from gui.mesh import chat_model
from gui.mesh.chat_model import MeshChatModel


class Ui:
    def __init__(self):
        self.asked = 0
        self.rows = [[3, 'Mesh3', True, True]]

    def query(self, name, /, **args):
        self.asked += 1
        return self.rows


class TestPortsReused(unittest.TestCase):

    def setUp(self):
        self.t = [100.0]
        self.ui = Ui()
        self.model = MeshChatModel(self.ui, clock=lambda: self.t[0])

    def test_reads_in_one_go_ask_once(self):
        for _ in range(5):
            self.assertEqual(self.model.ports(), [(3, 'Mesh3', True, True)])
        self.assertEqual(self.ui.asked, 1)

    def test_asked_again_after_reuse_time(self):
        self.model.ports()
        self.ui.rows = [[3, 'Mesh3', False, True]]
        self.t[0] += chat_model.PORTS_REUSE_S
        self.assertEqual(self.model.ports(), [(3, 'Mesh3', False, True)])
        self.assertEqual(self.ui.asked, 2)

    def test_copy_given(self):
        self.model.ports().clear()
        self.assertEqual(len(self.model.ports()), 1)

    def test_clock_back_asks_again(self):
        self.model.ports()
        self.t[0] -= 5
        self.model.ports()
        self.assertEqual(self.ui.asked, 2)

    def test_without_client_empty(self):
        self.assertEqual(MeshChatModel(None).ports(), [])


if __name__ == '__main__':
    unittest.main()
