"""KOORDINATION>GUI-315 (user, v.100: the remote GUI's QSO window without the station colours, GUI-285 in): cfg.get
is admin only, so an operator's or viewer's remote GUI never had stat_cfgs and built no TX-/RX-<station> tag -
all lines in NOCALL (white). Measured over the real way (real core, listener, remote GUI): admin coloured,
operator / viewer get_stat_CFG_keys() == []. The window now takes the core's QSO colours (stat.qso_colors, every
role) where the mirror has no station, the mirror's stat_cfgs once they are there. Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import DEF_STAT_QSO_BG_COL, DEF_STAT_QSO_RX_COL, DEF_STAT_QSO_TX_COL
from gui.guiMain.frames import guiMain_QsoFrame as Q
from gui.guiMain.frames import qso_colours as qc
from tests.display_ok import display_ok

STATION = {'stat_parm_qso_col_text_tx': '#123456', 'stat_parm_qso_col_text_rx': '#654321',
           'stat_parm_qso_col_bg': '#0a0b0c'}
ANSWER = {'MD5ABC': {'tx': '#ff0000', 'rx': '#00ff00', 'bg': '#000080'},
          'MD6ABC-2': {'tx': 'yellow', 'rx': 'cyan', 'bg': '#404'}}


class TestModel(unittest.TestCase):
    def test_the_config_wins(self):
        asked = []
        got = qc.stations({'MD5ABC': STATION}, lambda: asked.append(1) or ANSWER)
        self.assertEqual(got, {'MD5ABC': ('#123456', '#654321', '#0a0b0c')})
        self.assertEqual(asked, [])                             # admin / local: the core is not asked

    def test_no_station_in_the_config_asks_the_core(self):
        self.assertEqual(qc.stations({}, lambda: ANSWER), {'MD5ABC': ('#ff0000', '#00ff00', '#000080'),
                                                          'MD6ABC-2': ('yellow', 'cyan', '#404')})
        self.assertEqual(qc.stations({}, lambda: None), {})     # no answer (old core, refused): no station tag

    def test_only_colours_and_calls_go_through(self):
        bad = {'MD5ABC': {'tx': 'red; destroy', 'rx': '#12345', 'bg': 7},
               'MD5ABC\n': {'tx': '#fff'}, 'x' * 20: {'tx': '#fff'}, 'MD7ABC': 'red'}
        self.assertEqual(qc.from_answer(bad), {'MD5ABC': (DEF_STAT_QSO_TX_COL, DEF_STAT_QSO_RX_COL,
                                                          DEF_STAT_QSO_BG_COL)})
        self.assertEqual(qc.from_answer(['MD5ABC']), {})
        self.assertEqual(qc.colour('#a1B2c3', 'x'), '#a1B2c3')
        self.assertEqual(qc.colour('dark green', 'x'), 'dark green')


class FakeMirror:
    def __init__(self):
        self.stations = {}

    def get_stat_CFGs(self):
        return dict(self.stations)

    def get_stat_CFG_keys(self):
        return list(self.stations)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestQsoWindow(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.mirror, self.answer, self.asked = FakeMirror(), dict(ANSWER), []
        for name, fn in (('mirror_of', lambda _owner: self.mirror),
                         ('core_query', lambda _owner, name, **_a: self.asked.append(name) or self.answer)):
            patcher = mock.patch.object(Q, name, fn)
            patcher.start()
            self.addCleanup(patcher.stop)
        frame = Q.QsoFrame.__new__(Q.QsoFrame)
        frame._gui_root = SimpleNamespace(text_size=10)
        frame._qso_txt = tk.Text(self.root)
        frame._all_tag_calls = []
        frame._ansi_fonts = {}
        frame._ansi_tags = set()
        self.frame = frame

    def opt(self, tag, what='foreground'):
        return str(self.frame._qso_txt.tag_cget(tag, what))

    def test_operator_gets_the_colours_of_the_core(self):
        self.frame.set_tags()
        self.assertEqual(self.asked, [qc.QUERY])
        self.assertEqual((self.opt('TX-MD5ABC'), self.opt('RX-MD5ABC'), self.opt('TX-MD5ABC', 'background')),
                         ('#ff0000', '#00ff00', '#000080'))
        call = self.frame._tag_call(SimpleNamespace(ch_index=1), SimpleNamespace(last_tag_name=''),
                                    'MD6ABC-2', 'MD6ABC')
        self.assertEqual(call, 'MD6ABC-2')
        self.assertEqual(self.opt('TX-MD6ABC-2'), 'yellow')

    def test_admin_takes_the_mirror(self):
        self.mirror.stations = {'MD5ABC': STATION}
        self.frame.set_tags()
        self.assertEqual(self.asked, [])
        self.assertEqual(self.opt('TX-MD5ABC'), '#123456')

    def test_an_unknown_call_asks_again_not_more_than_every_30_s(self):
        self.answer = {}
        self.frame.set_tags()
        ch, conn = SimpleNamespace(last_tag_name=''), SimpleNamespace(ch_index=1)
        for _ in range(5):
            self.assertEqual(self.frame._tag_call(conn, ch, 'MD5ABC', 'MD5ABC'), 'NOCALL')
        self.assertEqual(len(self.asked), 1)                    # not once per line
        self.answer = dict(ANSWER)                              # a station the core has now
        self.frame._colours_asked -= qc.ASK_AGAIN_S
        self.assertEqual(self.frame._tag_call(conn, ch, 'MD5ABC', 'MD5ABC'), 'MD5ABC')
        self.assertEqual(self.opt('TX-MD5ABC'), '#ff0000')


if __name__ == '__main__':
    unittest.main()
