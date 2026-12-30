import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R72 list check #14 (PRIO 101): the Lagebild keeps its filters and layers - view, mode, uncertain, NET/ROM, BBS,
time span, port, depth, legend - in the GUI config (gui_main_parm.gui_netmap_filters, over the mirror as every GUI
area); the next window starts with them. The surroundings of a call (a search) are not kept, the MH tab keeps
nothing, a broken value is the factory value. Read as the real client's mirror gives it (frozen)."""
import unittest
from unittest import mock

from cfg.default_config import getNew_maniGUI_parm
from core.ui_port.plain import freeze, plain
from gui.netmap import model
from log_assert import assert_no_logs
from netmap_examples import GRAPH, frozen
from test_gui_netmap_frames import Base


class TestNormalize(unittest.TestCase):
    def test_factory_and_broken_values(self):
        self.assertEqual(model.normalize_filters(None), model.FILTER_DEFAULT)
        self.assertEqual(model.normalize_filters({}), model.FILTER_DEFAULT)
        self.assertEqual(getNew_maniGUI_parm()[model.FILTER_CFG_KEY], {})
        broken = {'view': 'x', 'mode': 3, 'uncertain': 'yes', 'netrom': 1, 'span': 25, 'port': -5, 'depth': 2,
                  'legend': None, 'near': 'MD1ABC'}
        self.assertEqual(model.normalize_filters(broken), model.FILTER_DEFAULT)

    def test_valid_values_kept(self):
        kept = {'view': 'netrom', 'mode': 'list', 'uncertain': False, 'netrom': True, 'bbs': True, 'span': 720,
                'port': 3, 'depth': '3', 'legend': True, 'rep': True}       # rep: NETX 3.5.1 (R82)
        self.assertEqual(model.normalize_filters(freeze(plain(kept))), kept)     # read from the frozen mirror


class Mirror:
    """ the GUI config area as the real client's mirror gives it: frozen on reading, set_gui records """

    def __init__(self, area):
        self.area = dict(area)
        self.sets = []

    def get_CFG_by_key(self, key):
        return freeze(plain(self.area)) if key == 'gui_main_parm' else None

    def set_gui(self, key, value):
        self.sets.append((key, dict(value)))
        self.area = dict(value)


class FilterBase(Base):
    kept = None

    def setUp(self):
        super().setUp()
        area = {'gui_lang': 1, model.FILTER_CFG_KEY: {}}    # the part of gui_main_parm the frame reads
        if self.kept is not None:
            area[model.FILTER_CFG_KEY] = self.kept
        self.mirror = Mirror(area)
        p = mock.patch('gui.guiMain.ui_access.mirror_of', lambda owner: self.mirror)
        p.start()
        self.addCleanup(p.stop)

    def lagebild(self, **kw):
        from gui.netmap.frames import LagebildWinFrame
        f = self.frame(LagebildWinFrame, **kw)
        f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.root.update()
        return f

    def stored(self):
        return dict(self.mirror.area.get(model.FILTER_CFG_KEY) or {})


class TestKeptOnChange(FilterBase):
    def test_nothing_written_without_a_change(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.lagebild()
        self.assertEqual(self.mirror.sets, [])

    def test_changes_kept_and_asked_again(self):
        f = self.lagebild()
        f.span_var.set(168)
        f.filter_changed()
        name, args, _done = self.client.asked[-1]
        self.assertEqual((name, args['since_h']), ('net.graph', 168))
        f.view_var.set('ax25')
        f.redraw()
        f.netrom_var.set(True)
        f.redraw()
        f.mode_var.set('list')
        f._mode()
        f.legend_var.set(True)
        f.toggle_legend()
        self.assertEqual(self.stored(), dict(model.FILTER_DEFAULT, span=168, view='ax25', netrom=True, mode='list',
                                             legend=True))
        self.assertTrue(all(key == 'gui_main_parm' for key, _v in self.mirror.sets))
        self.assertIn('gui_lang', self.mirror.sets[-1][1])           # the rest of the area stays

    def test_search_of_a_call_not_kept(self):
        f = self.lagebild()
        f.show_near('MD3ABC')
        self.assertEqual(self.mirror.sets, [])
        self.assertNotIn('near', self.stored())

    def test_other_hosts_keep_nothing(self):
        from gui.netmap.frames import LagebildFrame
        from gui.netmap import open as nm_open
        self.assertIs(nm_open.frame_class(nm_open.NET_LAGEBILD).KEEP_FILTERS, True)     # the Netz window
        f = self.frame(LagebildFrame)
        f.view_var.set('netrom')
        f.redraw()
        self.assertEqual(self.mirror.sets, [])

    def test_mh_tab_keeps_nothing(self):
        f = self.lagebild(compact=True)
        f.view_var.set('netrom')
        f.redraw()
        self.assertEqual(self.mirror.sets, [])


class TestStartsWithKept(FilterBase):
    kept = {'view': 'netrom', 'mode': 'list', 'uncertain': False, 'netrom': True, 'bbs': False, 'span': 720,
            'port': 2, 'depth': '2', 'legend': True, 'rep': False}

    def test_next_window_starts_with_them(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            from gui.netmap.frames import LagebildWinFrame
            f = self.frame(LagebildWinFrame)
            f.start()
        name, args, _done = self.client.asked[0]
        self.assertEqual((name, args['since_h'], args['port_id']), ('net.graph', 720, 2))
        self.assertEqual(f.current_filters(), self.kept)
        self.assertEqual(f.view_var.get(), 'netrom')
        self.assertFalse(f.uncertain_var.get())
        self.assertTrue(f.list.winfo_manager())                         # the list mode is shown
        self.assertTrue(f.legend.winfo_ismapped() or f.legend_var.get())
        self.assertIn('2', f.port_box.cget('values'))
        self.assertEqual(self.mirror.sets, [])                          # reading writes nothing

    def test_mh_tab_ignores_them(self):
        f = self.lagebild(compact=True)
        self.assertEqual(f.view_var.get(), 'all')
        self.assertEqual(f.mode_var.get(), 'schema')


class TestBrokenKept(FilterBase):
    kept = 'not a dict'

    def test_factory_values(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            f = self.lagebild()
        self.assertEqual(f.current_filters(), model.FILTER_DEFAULT)


if __name__ == '__main__':
    unittest.main()
