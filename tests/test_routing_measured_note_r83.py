import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
User find R83 (routing window > Netz > Netzübersicht, schema): 'only routes over measured links' on or off, the
schema looked the same. The switch works (a new network on every change); on that live form every route ran over
a measured link, so nothing was hidden - and nothing said so. Now the count line says what the switch hid
(destinations, routes) or that every route already runs over measured links.
Counter-check: a form with measured and unmeasured links - the switch changes edges, destinations and the count
line. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
from gui.routing.topology import build_network, view_prune, measured_note
from tests.display_ok import display_ok
from fit_themes import each_theme  # noqa: E402


def tr(key):
    return STR_TABLE_GUI_R83[key][1]


def peer(call, typ, my_quality=0, last_rtt=0):
    return dict(call=call, port_id=1, typ=typ, enabled=True, link_state='up', quality=40, my_quality=my_quality,
                last_rtt=last_rtt)


def node(call, *routes, best=''):
    return dict(call=call, alias='', best_quality=80 if best else 0, best_peer=best, hops=1,
                routes=[dict(peer=p, quality=q, lt=1) for p, q in routes])


def mixed():
    """ MD2AAA measured (INP with L3RTT), MD3BBB a fixed-quality link (L), MD4CCC an INP without a measurement """
    return dict(status=dict(node_call='MD1OWN', alias='OWN'),
                peers=[peer('MD2AAA', 'I', my_quality=30), peer('MD3BBB', 'L'), peer('MD4CCC', 'N')],
                nodes=[node('MD5DST', ('MD2AAA', 80), ('MD3BBB', 90), best='MD2AAA'),       # one way hidden
                       node('MD6DST', ('MD3BBB', 90), best='MD3BBB'),                      # hidden
                       node('MD7DST', ('MD4CCC', 70), ('MD3BBB', 95), best='MD4CCC'),      # hidden, two ways
                       node('MD8DST', ('MD2AAA', 60), best='MD2AAA')])


def all_measured():
    s = mixed()
    s['peers'] = [peer('MD2AAA', 'I', my_quality=30), peer('MD3BBB', 'L+', last_rtt=12),
                  peer('MD4CCC', 'N+', my_quality=8)]
    return s


def dests(net):
    return sorted(c for c, n in net.nodes.items() if n.kind == 'dest')


def ways(net):
    return sorted((e.a, e.b) for e in net.edges if e.kind in ('best', 'alt', 'check'))


class TestCounts(unittest.TestCase):

    def test_mixed_form_switch_changes_ways_and_count(self):
        off = view_prune(build_network(mixed()), mixed())
        on = view_prune(build_network(mixed()), mixed(), measured_only=True)
        self.assertEqual(dests(off), ['MD5DST', 'MD6DST', 'MD7DST', 'MD8DST'])
        self.assertEqual(dests(on), ['MD5DST', 'MD8DST'])
        self.assertEqual(ways(on), [('MD2AAA', 'MD5DST'), ('MD2AAA', 'MD8DST')])
        self.assertEqual(len(ways(off)) - len(ways(on)), 4)
        self.assertEqual(on.hidden, {'dests': 2, 'routes': 4})
        self.assertEqual(off.hidden, {})                                    # switch off: no note
        self.assertEqual(measured_note(on.hidden, tr), ' · hidden as unmeasured: 2 destinations, 4 routes')

    def test_all_measured_says_so(self):
        on = view_prune(build_network(all_measured()), all_measured(), measured_only=True)
        off = view_prune(build_network(all_measured()), all_measured())
        self.assertEqual((dests(on), ways(on)), (dests(off), ways(off)))   # the live case: nothing to hide
        self.assertEqual(on.hidden, {'dests': 0, 'routes': 0})
        self.assertEqual(measured_note(on.hidden, tr), ' · all routes over measured links')

    def test_with_hide_no_route(self):
        s = mixed()
        s['nodes'].append(node('MD9NOR'))                                  # no route: hidden by the other switch
        on = view_prune(build_network(s), s, measured_only=True, hide_no_route=True)
        self.assertEqual(on.hidden['dests'], 2)                             # only the unmeasured ones count

    def test_texts_eleven_languages(self):
        for key in ('rt_net_measured_hidden', 'rt_net_measured_all'):
            texts = STR_TABLE_GUI_R83[key]
            self.assertEqual(len(texts), 11)
            self.assertEqual(len(set(texts)), 11, key)
        for text in STR_TABLE_GUI_R83['rt_net_measured_hidden']:
            self.assertEqual(text.format(dests=3, routes=5).count('3'), 1)
            self.assertIn('5', text.format(dests=3, routes=5))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTab(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.stored = {}
        self.patches = [
            mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key',
                       side_effect=lambda k: self.stored.get(k)),
            mock.patch('gui.routing.tab_network.gui_cfg_merge',
                       side_effect=lambda _owner, _area, values: self.stored.update(values))]
        for p in self.patches:
            p.start()
        from gui.routing.tab_network import NetworkTab
        win = SimpleNamespace(own_station_calls=lambda: ['MD1OWN'], popt=None)
        self.tab = NetworkTab(self.root, win)
        self.tab.pack(fill='both', expand=True)
        self.root.geometry('900x600')
        self.tab._views.select(1)
        self.root.update()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.root.destroy()

    def drawn(self):
        c = self.tab._canvas
        return sorted({t[2:] for i in c.find_withtag('node') for t in c.gettags(i) if t.startswith('n:')
                       and t[2:].endswith('DST')})

    def show(self, s, measured):
        self.tab._v_measured.set(measured)
        self.tab._view_option()
        self.tab.update_snapshot(s)
        self.root.update()
        lbl = self.tab._measured_lbl
        return self.drawn(), self.tab._count.cget('text'), (lbl.cget('text') if lbl.winfo_ismapped() else None)

    def test_switch_changes_schema_and_count_line(self):
        drawn_off, count_off, note_off = self.show(mixed(), False)
        drawn_on, count_on, note_on = self.show(mixed(), True)
        self.assertEqual(drawn_off, ['MD5DST', 'MD6DST', 'MD7DST', 'MD8DST'])
        self.assertEqual(drawn_on, ['MD5DST', 'MD8DST'])
        self.assertTrue(count_off.startswith('4 '), count_off)
        self.assertTrue(count_on.startswith('2 '), count_on)               # the count line changes with it
        self.assertIsNone(note_off)
        self.assertIn('2', note_on)
        self.assertIn('4', note_on)
        self.assertFalse(note_on.startswith(' '))
        _drawn, _count, note_all = self.show(all_measured(), True)
        self.assertEqual(note_all, measured_note({}, self.tab._getTabStr).lstrip(' ·'))
        self.assertNotIn('2', note_all)
        _drawn, _count, note = self.show(mixed(), False)
        self.assertIsNone(note)                                             # switched off: the line goes

    def test_list_view_without_note(self):
        self.tab._views.select(0)
        self.root.update()
        _drawn, _count, note = self.show(mixed(), True)
        self.assertIsNone(note)                                             # the list shows every destination


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme
class TestFit(unittest.TestCase):
    """ the count line with the longest note (four-digit numbers) in the row of the schema options, every language,
    1280x720 and 1536x810, also 10 % wider fonts (GUI fit rules) """
    SIZES = ((1280, 720), (1536, 810))

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def misfits(self):
        import tkinter as tk
        import tkinter.font as tkfont
        from tkinter import ttk
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        from gui.routing.tab_network import NetworkTab
        rows, rest = [], None
        for lang in range(len(LANG_IND)):
            with mock.patch('gui.routing.tab_network.POPT_CFG.get_guiCFG_language', return_value=lang):
                for width, height in self.SIZES:
                    top = tk.Toplevel(self.root)
                    top.geometry(f'{width}x{height}+0+0')
                    areas = ttk.Notebook(top)
                    areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                    sub = ttk.Notebook(areas)
                    areas.add(sub, text='Area')
                    win = mock.MagicMock()
                    win.own_station_calls = lambda: ['MD1OWN']
                    win.popt = None
                    tab = NetworkTab(sub, win)
                    sub.add(tab, text='Tab')
                    tab._count.configure(text=get_strTab('rt_net_count', lang).format(
                        dests=8888, total=8888, links=1888))
                    tab._show_measured_note(measured_note({'dests': 8888, 'routes': 8888},
                                                          lambda k: get_strTab(k, lang)))
                    for _ in range(3):
                        top.update()
                    rows += [(lang, width, r) for r in guiCL_fit.overflow(top)]
                    lbl = tab._measured_lbl
                    self.assertTrue(lbl.winfo_ismapped())
                    left = lbl.winfo_width() - tkfont.Font(font=lbl.cget('font') or 'TkDefaultFont').measure(
                        lbl.cget('text'))
                    rest = left if rest is None else min(rest, left)
                    top.destroy()
        print(f'[fit] measured note: smallest rest of its line {rest} px (one line, no wrap needed if >= 0)')
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
