"""GUI-2-69 (user: "a unicode font everywhere, also in the message center, else the ASCII art breaks"): packet
text goes through gui/fonts.py. The architecture check over gui/ (AST, no Tk):

1. no window imports cfg.constant.FONT (a name read at import time: the choice of gui/fonts.py comes later),
2. no font= names a fixed family of its own (Courier, Courier New) or FONT - fonts.mono()/mono_font() instead,
3. no text widget (tk.Text, ScrolledText) takes a proportional font (TkTextFont, TkDefaultFont),
4. the packet modules (message center, BBS, converse, QSO/monitor frames, APRS messages, mesh chat, PRP) never
   use TkTextFont (the cause of the shifted ASCII art in the message center).
Exceptions are named in ALLOWED (non-packet text: colour samples, help texts), each with its reason.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, 'gui')
OWN = {'gui/fonts.py', 'gui/guiMain/frames/text_font.py'}          # the choice itself
FIXED_FAMILIES = {'courier', 'courier new'}
PROPORTIONAL = {'tktextfont', 'tkdefaultfont'}
TEXT_WIDGETS = {'Text', 'ScrolledText'}
PACKET_DIRS = ('gui/msgcenter/', 'gui/bbs_gui/', 'gui/converse_win/', 'gui/guiMain/frames/', 'gui/aprs/guiAPRS_SMS/',
               'gui/mesh/', 'gui/prp/', 'gui/boxmail/', 'gui/tnc_term/')
# (file, source text of the font value) -> why it is no packet text
ALLOWED = {
    ('gui/settings/guiStationSettings.py', "('Courier', 11)"): 'colour sample of the QSO window (placed at fixed px)',
    ('gui/settings/guiMonColorSettings.py', "('Courier', 10)"): 'colour sample label of a monitor category',
    ('gui/settings/guiGeneralSettings.py', "('Courier New', 11, 'bold')"): 'colour sample of the input line',
    ('gui/security/widgets.py', "'TkDefaultFont'"): 'detail lines of the security window (own texts)',
    ('gui/wizard/tk_wizard.py', "'TkDefaultFont'"): 'help text of the wizard (own texts)',
}


def _files():
    for base, _dirs, names in os.walk(GUI):
        for name in names:
            if name.endswith('.py'):
                path = os.path.join(base, name)
                yield os.path.relpath(path, ROOT).replace(os.sep, '/'), path


def _first_str(node):
    """ 'Courier' of 'Courier' / ('Courier', 12) / ("TkTextFont", 9); None otherwise """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, (ast.Tuple, ast.List)) and node.elts:
        return _first_str(node.elts[0])
    return None


def _first_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, (ast.Tuple, ast.List)) and node.elts:
        return _first_name(node.elts[0])
    return None


def _callee(call) -> str:
    fnc = call.func
    return fnc.attr if isinstance(fnc, ast.Attribute) else (fnc.id if isinstance(fnc, ast.Name) else '')


def findings(rel: str, source: str) -> list:
    out = []
    tree = ast.parse(source, rel)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == 'cfg.constant':
            if any(a.name == 'FONT' for a in node.names):
                out.append((rel, node.lineno, 'imports cfg.constant.FONT'))
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if kw.arg != 'font':
                continue
            text = ast.get_source_segment(source, kw.value) or ''
            if (rel, text) in ALLOWED:
                continue
            family = (_first_str(kw.value) or '').lower()
            if family in FIXED_FAMILIES or _first_name(kw.value) == 'FONT':
                out.append((rel, node.lineno, f'own fixed family {text}'))
            elif family in PROPORTIONAL and _callee(node) in TEXT_WIDGETS:
                out.append((rel, node.lineno, f'text widget in a proportional font {text}'))
        if rel.startswith(PACKET_DIRS) and any(isinstance(a, ast.Constant) and a.value == 'TkTextFont'
                                               for a in list(node.args) + [k.value for k in node.keywords]):
            out.append((rel, node.lineno, 'TkTextFont in a packet module'))
    return out


class TestMonoFontArchitecture(unittest.TestCase):
    def test_packet_text_goes_through_gui_fonts(self):
        bad = []
        for rel, path in _files():
            if rel in OWN:
                continue
            with open(path, encoding='utf-8') as file:
                bad += findings(rel, file.read())
        self.assertEqual(bad, [], '\n'.join(f'{r}:{n}: {t}' for r, n, t in bad))

    def test_the_check_finds_the_old_ways(self):
        """ counter check: the old message center line and the old station text line are found """
        old = ("import tkinter as tk\nimport tkinter.font as tkfont\nfrom cfg.constant import FONT\n"
               "f = tkfont.Font(None, font=tkfont.nametofont('TkTextFont'))\n"
               "t = tk.Text(None, font=('Courier', 12))\nu = tk.Text(None, font=(FONT, 12))\n"
               "v = tk.Text(None, font='TkTextFont')\n")
        kinds = [t for _r, _n, t in findings('gui/msgcenter/x.py', old)]
        self.assertEqual(len(kinds), 6, kinds)            # the last line: proportional + TkTextFont

    def test_allowed_entries_still_exist(self):
        """ an exception whose line is gone must leave the list """
        for (rel, text), _why in ALLOWED.items():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as file:
                self.assertIn(text, file.read(), rel)


if __name__ == '__main__':
    unittest.main()
