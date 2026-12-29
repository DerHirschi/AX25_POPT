"""
KOORDINATION>GUI-2-138 (user 29.12.): the start choice is off from the factory and, switched on, comes always - also
without a stored connection. The help topic fern_gui (@sub START) says so in every language and names the buttons
of the choice with the texts of the GUI, "Start without GUI" too (before: "with a stored remote connection PoPT
asks", three buttons). Counter-check: the check finds the old paragraph.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest

from fnc.str_fnc import get_strTab

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
FACTORY_OFF = {'de': 'ab Werk aus', 'en': 'off from the factory', 'nl': 'standaard uit',
               'fr': 'désactivé par défaut', 'cz': 'z výroby vypnutý', 'pl': 'fabrycznie wyłączony',
               'pt': 'desligada de fábrica', 'it': 'disattivata di fabbrica', 'ru': 'по умолчанию выключен',
               'ua': 'за замовчуванням вимкнений', 'esp': 'desactivada de fábrica'}


def start_section(text: str) -> str:
    part = text.split('@sub START', 1)[1]
    return ' '.join(part.split('@sub', 1)[0].split())


def problems(lang: str, section: str) -> list:
    out = []
    if FACTORY_OFF[lang] not in section:
        out.append('factory off')
    if get_strTab('rcon_start_nogui', LANGS.index(lang)) not in section:
        out.append('start without GUI')
    return out


class TestHelpStartChoice(unittest.TestCase):
    def test_every_language(self):
        bad = {}
        for lang in LANGS:
            with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                found = problems(lang, start_section(f.read()))
            if found:
                bad[lang] = found
        self.assertEqual(bad, {})

    def test_counter_check_old_paragraph(self):
        old = ('Start: local or remote session. With a stored remote connection PoPT asks at a start with GUI: '
               '"Connect …" (stored), "New connection …" or "Start locally".')
        self.assertEqual(problems('en', old), ['factory off', 'start without GUI'])


if __name__ == '__main__':
    unittest.main()
