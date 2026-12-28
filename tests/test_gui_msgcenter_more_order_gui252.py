"""KOORDINATION>GUI-252 (user 28.12., screenshot of R77): 'more ...' stood in the middle of the bulletins (after
INFO), below it only two rubrics, the others missing - R77 put new rubrics at the end and moved nothing. Since PRIO
130: 'more ...' is always the last entry below the bulletins, it unfolds into ALL remaining rubrics in name order,
and that stays so when rubrics come (between the others, many at once) or one is selected. The window over the fake
facade of test_gui_msgcenter_window; invented rubric names."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm
from test_gui_msgcenter_more_rubrics_p130 import ManyRubrics, win_folders
from test_gui_msgcenter_window import _Base

FIRST = ['ALL', 'AMSAT', 'APRS', 'ARDF', 'BBS', 'CONTEST', 'DX', 'EMCOMM', 'FUNK', 'HAM', 'HELP', 'INFO',
         'KEPS', 'KUESTE', 'LINUX', 'LOKAL', 'MAIL', 'NEWS', 'PACKET', 'POPT', 'QSL', 'RADIO', 'SAT', 'TEST', 'WX']
LATER = FIRST + ['IOTA', 'ISS', 'JOTA', 'KURZ', 'ANTENNE', 'BAKE', 'CW', 'DIGI', 'DMR', 'ECHO', 'FT8', 'GPS',
                 'HF', 'IRLP', 'KW', 'LORA', 'MESH', 'MOBIL', 'NODE', 'OSCAR', 'PSK', 'QRP', 'RTTY', 'SDR', 'SSTV',
                 'TNC', 'UKW', 'VHF', 'WINLINK', 'YOTA', 'ZEIT', 'AREDN', 'BAYCOM', 'CB', 'DSTAR', 'EME', 'FM']


def ids(names):
    return [f'{fm.RUBRIC_PREFIX}{n}' for n in names]


class TestMoreOrder(_Base):
    def setUp(self):
        super().setUp()
        ManyRubrics.names = list(FIRST)
        self.read_cls = ManyRubrics

    def update(self, win, names):
        ManyRubrics.names = list(names)
        win.show_tree(dm.tree_from({'folders': win_folders(), 'rubrics': ManyRubrics(None).rubrics()}, True))

    def check(self, win, names):
        tree = win._tree
        shown = sorted(names, key=str.upper)
        top, rest = shown[:fm.MAX_RUBRICS], shown[fm.MAX_RUBRICS:]
        self.assertEqual(list(tree.get_children('pms_bl')), ids(top) + ([fm.MORE_RUBRICS] if rest else []))
        if rest:
            self.assertEqual(list(tree.get_children(fm.MORE_RUBRICS)), ids(rest))     # ALL of them
        # the bulletins come before the drafts/templates, nothing of them lands elsewhere
        self.assertEqual([i for i in win._all_tree_ids() if i.startswith(fm.RUBRIC_PREFIX)],
                         [i for i in win._all_tree_ids() if tree.parent(i) in ('pms_bl', fm.MORE_RUBRICS)])

    def test_rubrics_come_in_between_and_more_stays_last(self):
        win = self.open()
        self.check(win, FIRST)
        self.assertFalse(win._tree.exists(fm.MORE_RUBRICS))
        for n in (27, 31, 40, len(LATER)):                  # rubrics come in rounds, between the others
            with self.subTest(n=n):
                self.update(win, LATER[:n])
                self.check(win, LATER[:n])

    def test_selected_rubric_and_a_new_one(self):
        win = self.open()
        self.update(win, LATER)
        rest = sorted(LATER, key=str.upper)[fm.MAX_RUBRICS:]
        win.show(f'{fm.RUBRIC_PREFIX}{rest[3]}')
        self.pump(win)
        self.update(win, LATER + ['AAA'])                   # a new one sorts first: one more moves under 'more'
        self.check(win, LATER + ['AAA'])
        self.assertEqual(win._tree.selection(), (f'{fm.RUBRIC_PREFIX}{rest[3]}',))
        self.update(win, [n for n in LATER if n != 'ALL'])  # one goes
        self.check(win, [n for n in LATER if n != 'ALL'])


if __name__ == '__main__':
    unittest.main()
