"""
KOORDINATION>GUI-2-139 (R81): the Spanish menu "Conecxiones" (typo, cfg/string_tab_SP.py and the help esp
fern_gui, which names the menu) - now "Conexiones"; 'Pipe en Conecxion' -> 'Pipe en conexión'. The help names the
menu as the GUI does. Counter-check: the typo is found where it was.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest

from fnc.str_fnc import get_strTab

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ES = 10


def has_typo(text: str) -> bool:
    return 'Conecxion' in text


class TestSpanishConexiones(unittest.TestCase):
    def test_gui_texts(self):
        self.assertEqual(get_strTab('connections', ES), 'Conexiones')
        self.assertFalse(has_typo(get_strTab('new_pipe_fm_connection', ES)))

    def test_help_names_the_menu_as_the_gui(self):
        with open(os.path.join(ROOT, 'data', 'help', 'esp', 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
            text = f.read()
        self.assertFalse(has_typo(text))
        self.assertIn(get_strTab('connections', ES) + ' ›', text)

    def test_counter_check(self):
        self.assertTrue(has_typo('menú Conecxiones › «Conectar a un PoPT remoto'))


if __name__ == '__main__':
    unittest.main()
