"""
PRIO 32 M5: the new window 'APRS messages' (gui/aprs/guiAPRS_SMS/guiAPRS_msg_win.py) with a fake core.
Sending goes through the same core call as before (send_aprs_text_msg); the map is not built unless switched on.
Fern-GUI S2 order 5: the window reaches the fake core only over the facade (tests/aprs_ui_client.py).
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui


# APRS-95 (R82): realistic times - Windows raises OSError 22 on .timestamp() of a datetime of 1970
T0 = 1767225600                         # 2026-01-01 00:00 UTC, in the past (read marks use now); T0 + seconds


def _m(frm, to, text, ts, **kw):
    return dict({'from': frm, 'addresse': to, 'message_text': text, 'rx_time': datetime.fromtimestamp(T0 + ts),
                 'format': 'message'}, **kw)


class FakeAIS:
    def __init__(self):
        self.sent = []
        self.pool = {'message': [
            _m('MD1AAA', 'MD9OWN', 'hallo', 1000, port_id='1', path=['MD2DIG*', 'WIDE1*'],
               copies=[{'path': ['MD2DIG*', 'qAR', 'MD3IG'], 'via': 'MD3IG', 'port_id': 'I-NET'}]),
            _m('MD9OWN', 'MD1AAA', 'antwort', 1010, port_id='1', path=['WIDE1-1'], msgNo='4',
               ack_state='timeout', tries=6)],
            'bulletin': [{'from': 'MD2WXC', 'bln_id': 'BLN1', 'message_text': 'Sturm', 'rx_time': datetime.now(),
                          'port_id': '1'},
                         {'from': 'MD4WX', 'bln_id': 'BLN3WX', 'message_text': 'Glätte', 'rx_time': datetime.now(),
                          'port_id': '1'}]}
        self.resent = []

    def get_aprs_msg_pool(self):
        return self.pool

    def get_spooler_buffer(self):
        return {'4': {'address_str': 'MD9OWN:MD1AAA', 'port_id': '1', 'msgNo': '4', 'N': 2, 'send_timer': 0}}

    def send_aprs_text_msg(self, pack, msg, with_ack):
        self.sent.append((dict(pack), msg, with_ack))
        return True

    def resend_aprs_msg(self, own, dest, no):
        self.resent.append((own, dest, no))
        return True

    def del_spooler(self):
        self.resent.append('del')

    def reset_spooler(self):
        self.resent.append('reset')

    @staticmethod
    def node_position(call):
        return {'MD1AAA': (50.0, 8.0), 'MD2DIG': (50.2, 8.2)}.get(call)


class TestMessageWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.geometry('1280x720')
        self.ais = FakeAIS()
        self.client = AprsUiClient(aprs_core(self.ais))
        self.win_root = aprs_gui(self.client, main_win=self.root, style=None, style_name='default')
        self.mgr = self.win_root.toplevel_manager
        p = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_stat_CFG_keys',
                       return_value=['MD9OWN', 'MD9DIG'])
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()

    def test_conversation_thread_route_send(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        win = APRSMessageWindow(self.win_root)
        self.root.update()
        self.assertIs(self.mgr.aprs_pn_msg_win, win)
        self.assertEqual(win._conv_tree.get_children(), ('MD9OWN|MD1AAA',))
        win._conv_tree.selection_set('MD9OWN|MD1AAA')
        self.root.update()
        text = win._text.get('1.0', 'end')
        self.assertIn('hallo', text)
        self.assertIn('2 ', text)                                     # two ways of the first message
        self.assertTrue(win._schema.find_withtag('n:MD9OWN'))       # last message: own planned route
        win._select_bubble(0)                                        # chosen: received, with copy via IS
        self.assertTrue(win._schema.find_withtag('n:APRS-IS'))
        self.assertEqual(str(win._resend_btn.cget('state')), 'disabled')
        win._select_bubble(1)                                        # own, given up: may be sent again
        self.assertEqual(str(win._resend_btn.cget('state')), 'normal')
        win._resend()
        self.assertEqual(self.ais.resent, [('MD9OWN', 'MD1AAA', '4')])
        self.assertIn(('aprs.msg_resend', {'own': 'MD9OWN', 'dest': 'MD1AAA', 'msg_no': '4'}), self.client.calls)
        win._path_var.set('WIDE1-1,WIDE2-1')
        win._out_var.set('neu')
        win._send()
        self.assertEqual(self.ais.sent, [({'from': 'MD9OWN', 'addresse': 'MD1AAA', 'path': ['WIDE1-1', 'WIDE2-1'],
                                           'port_id': '1'}, 'neu', True)])
        self.assertEqual(win._out_var.get(), 'neu')                  # cleared when the core has sent it
        self.client.deliver(self.win_root)
        self.assertEqual(win._out_var.get(), '')
        self.assertIn(('alarm.reset', {'name': 'aprs_mail'}), self.client.calls)
        self.assertIsNone(win._map)                                  # no tiles before the map is switched on
        self.assertEqual(len(win._out_tree.get_children()), 1)
        self.assertEqual(len(win._bln_tree.get_children()), 2)
        rows = [win._bln_tree.item(i, 'values')[:3] for i in win._bln_tree.get_children()]
        self.assertEqual(sorted(rows), [('MD2WXC', '1', ''), ('MD4WX', '3', 'WX')])     # not 'B' / 'LN3WX'
        self.assertEqual(list(win._group_box.cget('values')), ['', 'WX'])
        win._group_var.set('WX')
        win._fill_bulletins()
        self.assertEqual(len(win._bln_tree.get_children()), 1)
        win._destroy_win()
        self.assertIsNone(self.mgr.aprs_pn_msg_win)

    def test_map_tiles_and_threads_on_close(self):
        """ GUI>APRS-22: the map is served by the tasker; on close its tile threads go to the thread GC and the
            window is destroyed only once they are gone (no Tk objects freed in a worker) """
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow

        class Thread:
            def __init__(self):
                self.alive = True

            def is_alive(self):
                return self.alive

        class Map:
            def __init__(self):
                self.ticks, self.running = 0, True
                self.threads = [Thread(), Thread()]
                self.image_load_queue_tasks, self.image_load_queue_results = ['t'], ['r']

            def tasker(self):
                self.ticks += 1
                return True

            def get_threads(self):
                return self.threads
        gc_threads, gc_wins = [], []
        self.win_root.add_thread_gc = gc_threads.append
        self.win_root.add_win_gc = gc_wins.append
        win = APRSMessageWindow(self.win_root)
        self.assertFalse(win.tasker())                          # no map: nothing to do
        win._map = fake = Map()
        self.assertTrue(win.tasker())
        self.assertEqual(fake.ticks, 1)
        win._destroy_win()
        self.assertIsNone(self.mgr.aprs_pn_msg_win)
        self.assertEqual((fake.running, fake.image_load_queue_tasks, fake.image_load_queue_results), (False, [], []))
        self.assertEqual(gc_threads, fake.threads)
        self.assertEqual(gc_wins, [win])
        self.assertTrue(win.winfo_exists())                     # waits for its tile threads
        win.tasker()
        self.assertFalse(win.is_destroyed)
        for t in fake.threads:
            t.alive = False
        win.tasker()
        self.assertTrue(win.is_destroyed)
        self.assertTrue(win.all_dead())
        win._destroy_win()                                      # a second close does nothing

    def test_real_map_tiles_arrive(self):
        """ Nutzerbefund 22.12.: the map of the window must show tiles. Real MapView, tiles from a fake disk
            cache (no network): the first tiles are on the canvas, and after a zoom the new tiles arrive only
            through the window's tasker (the toplevel manager calls it), not by themselves. """
        import io
        import time
        from PIL import Image
        buf = io.BytesIO()
        Image.new('RGB', (256, 256), (200, 30, 30)).save(buf, 'PNG')
        png, asked = buf.getvalue(), []

        class Cache:
            @staticmethod
            def get(server, zoom, x, y, agent):
                asked.append((zoom, x, y))
                return png
        threads = []
        self.win_root.add_thread_gc = threads.append
        self.win_root.add_win_gc = lambda w: None
        with mock.patch('gui.MapView.tkMapView_override.shared_cache', return_value=Cache()), \
                mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_CFG_aprs_ais',
                           return_value={'ais_lat': 50.0, 'ais_lon': 8.0}):
            win = self._win()
            win._map_var.set(True)
            win._toggle_map()
            self.root.update()
            m = win._map
            try:
                def shown():
                    canvas = m.canvas
                    return [i for i in canvas.find_all() if canvas.type(i) == 'image'
                            and canvas.itemcget(i, 'image') not in ('', str(m.empty_tile_image))]
                end = time.time() + 8.0
                while time.time() < end and not shown():
                    win.tasker()
                    self.root.update()
                    time.sleep(0.02)
                self.assertTrue(asked, 'no tile was requested')
                self.assertGreaterEqual(len(shown()), 1, 'no tile on the canvas')
                self.assertEqual(m.get_position(), (50.0, 8.0))
                before = len(asked)
                m.set_zoom(10)
                end = time.time() + 1.0
                while time.time() < end:            # without the tasker: tiles may load, none reaches the canvas
                    self.root.update()
                    time.sleep(0.02)
                self.assertTrue(m.image_load_queue_tasks or m.image_load_queue_results)
                end = time.time() + 8.0
                while time.time() < end and (m.image_load_queue_tasks or m.image_load_queue_results):
                    win.tasker()
                    self.root.update()
                    time.sleep(0.02)
                self.assertGreater(len(asked), before)
                self.assertEqual((m.image_load_queue_tasks, m.image_load_queue_results), ([], []))
                zoomed = [t for row in m.canvas_tile_array for t in row]
                self.assertTrue(zoomed and all(t.image is not m.empty_tile_image for t in zoomed))
            finally:
                win._destroy_win()
                end = time.time() + 5.0
                while time.time() < end and not win.all_dead():
                    time.sleep(0.05)
                self.assertTrue(win.all_dead())
                win.tasker()
                self.assertTrue(win.is_destroyed)
                self.assertTrue(threads)

    def test_toplevel_manager_runs_the_window_tasker(self):
        """ the GUI main loop reaches the window's tasker (tasker_prio of the toplevel manager) """
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager

        class Stub:
            def __getattr__(self, name):
                return None
        ticks = []
        stub = Stub()
        stub.aprs_pn_msg_win = SimpleNamespace(tasker=lambda: ticks.append(1) or True)
        self.assertTrue(ToplevelManager.tasker_prio(stub))
        self.assertEqual(ticks, [1])

    def test_map_home_falls_back_to_locator(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        mirror = mock.Mock()                    # R58 (APRS-56 b): the window reads the config mirror
        with mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.aprs_ui.cfg', return_value=mirror):
            mirror.get_CFG_aprs_ais.return_value = {'ais_lat': 50.5, 'ais_lon': 8.5}
            self.assertEqual(APRSMessageWindow.map_home(None), (50.5, 8.5))
            mirror.get_CFG_aprs_ais.return_value = {'ais_lat': 0.0, 'ais_lon': 0.0}
            mirror.get_guiCFG_locator.return_value = 'JO40HB'
            lat, lon = APRSMessageWindow.map_home(None)
            self.assertAlmostEqual(lat, 50.06, places=1)
            self.assertAlmostEqual(lon, 8.62, places=1)
            mirror.get_CFG_aprs_ais.return_value = {}
            mirror.get_guiCFG_locator.return_value = ''
            self.assertEqual(APRSMessageWindow.map_home(None), (0.0, 0.0))

    def _win(self):
        from cfg.cfg_mirror import CfgMirror
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        self.win_root.cfg_mirror = CfgMirror(client=self.client)     # read the (patched) config afresh
        win = APRSMessageWindow(self.win_root)
        self.root.update()
        return win

    def test_fits_all_languages(self):
        """ GUI>APRS-16 item 5: no cut at 1280x720 and 1536x810, normal and +10 % fonts, every language """
        from cfg.constant import LANG_IND
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts
        bad = []
        for factor in (1.0, 1.1):
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for lang in sorted(LANG_IND.values()):
                with mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_guiCFG_language',
                                return_value=lang):
                    win = self._win()
                    for width, height in ((1280, 720), (1536, 810)):
                        win.geometry(f'{width - 40}x{height - 80}+0+0')
                        for tab in win._nb.tabs():
                            win._nb.select(tab)
                            self.root.update()
                            cut = overflow(win)
                            if cut:
                                bad.append((factor, lang, width, win._nb.tab(tab, 'text'), cut[:2]))
                    win._destroy_win()
        self.assertEqual(bad, [])

    def test_theme_count_and_tips(self):
        win = self._win()
        from gui.aprs.guiAPRS_SMS import guiAPRS_msg_win as mod
        self.assertEqual(win._text.tag_cget('sel_bubble', 'background'), mod.COLORS['sel'][0])
        with mock.patch.object(mod, 'is_dark', return_value=True):
            win._apply_theme()
        self.assertEqual(win._text.tag_cget('sel_bubble', 'background'), mod.COLORS['sel'][1])
        self.assertEqual(win._text.tag_cget('meta', 'foreground'), mod.COLORS['meta'][1])
        win._conv_tree.selection_set('MD9OWN|MD1AAA')
        self.root.update()
        win._out_var.set('x' * 68)
        self.assertEqual(str(win._send_btn.cget('state')), 'disabled')
        self.assertTrue(str(win._count_lbl.cget('foreground')))
        win._send()
        self.assertEqual(self.ais.sent, [])                          # over 67 characters: nothing sent
        win._out_var.set('ok')
        self.assertEqual(str(win._send_btn.cget('state')), 'normal')
        tip = win.bubble_info(1)                                    # own message, given up after 6 tries
        self.assertIn('6', tip)
        self.assertIn('WIDE1-1', tip)
        self.assertIn('2', win.bubble_info(0))                       # two ways
        self.assertEqual(win.bubble_info(None), '')
        self.assertEqual(win._conv_tree.heading('new', 'text'), '✉')
        win._destroy_win()

    def test_map_folded_and_layout_kept(self):
        saved = {}
        self.client.on_cfg_set = lambda area, cfg: saved.update(cfg) if area == 'aprs_ais' else None
        with mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_CFG_aprs_ais',
                        side_effect=lambda: dict(saved)), \
                mock.patch('cfg.popt_config.POPT_CFG.set_CFG_aprs_ais', side_effect=AssertionError('direct write')):
            win = self._win()
            self.assertEqual(len(win._side_pw.panes()), 1)           # map folded: schema has all the room
            width = win._pw.winfo_width()
            win._pw.sashpos(0, int(width * 0.3))
            win._pw.sashpos(1, int(width * 0.6))
            self.root.update()
            win._destroy_win()
            layout = saved['aprs_msgwin_layout']
            self.assertFalse(layout['map'])
            self.assertAlmostEqual(layout['main'][0], 0.3, delta=0.03)
            win = self._win()
            self.assertAlmostEqual(win._pw.sashpos(0) / win._pw.winfo_width(), 0.3, delta=0.03)
            win._destroy_win()
            saved['aprs_msgwin_layout'] = {'main': [5, 'x'], 'side': None}   # unreadable: Tk's division
            win = self._win()
            win._destroy_win()

    def test_r83_layout_waits_for_the_panes_size(self):
        """ R83 (TESTWACHE Win desktop): Windows maps the window after the restore - panes without width then
        put every sash to 0; the division waits for the first real size """
        saved = {'aprs_msgwin_layout': {'map': False, 'main': [0.3, 0.6]}}
        with mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_CFG_aprs_ais',
                        side_effect=lambda: dict(saved)):
            win = self._win()
            width = win._pw.winfo_width()
            win._pw.sashpos(0, int(width * 0.5))
            win._pw.sashpos(1, int(width * 0.7))
            self.root.update()
            with mock.patch.object(win._pw, 'winfo_width', return_value=1):
                win._restore_layout()                   # as on Windows: no width yet
            self.assertAlmostEqual(win._pw.sashpos(0) / width, 0.5, delta=0.03)     # nothing placed at width 1
            win._pw.event_generate('<Configure>')       # the first real size
            self.root.update()
            self.assertAlmostEqual(win._pw.sashpos(0) / win._pw.winfo_width(), 0.3, delta=0.03)
            self.assertAlmostEqual(win._pw.sashpos(1) / win._pw.winfo_width(), 0.6, delta=0.03)
            win._pw.sashpos(0, int(width * 0.4))
            win._pw.event_generate('<Configure>')       # later sizes: the user's division stays
            self.root.update()
            self.assertAlmostEqual(win._pw.sashpos(0) / win._pw.winfo_width(), 0.4, delta=0.03)
            win._destroy_win()


if __name__ == '__main__':
    unittest.main()


class TestLayoutIsLocal(unittest.TestCase):
    def test_layout_is_runtime_sub_key(self):
        """ CONFIG>APRS-9: window state of this machine - not exported, never overwritten by import or remote """
        from cfg.cfg_schema import is_runtime_path
        self.assertTrue(is_runtime_path('aprs_ais.aprs_msgwin_layout'))
        self.assertTrue(is_runtime_path('aprs_ais.aprs_msgwin_layout.main'))
        self.assertFalse(is_runtime_path('aprs_ais.be_tracer_runs_max'))      # a real setting, exported


class TestRouteSchemaWidget(unittest.TestCase):
    """ GUI>APRS-18: the schema as a widget on its own """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.geometry('600x300')
        self.addCleanup(self.root.destroy)

    def _schema(self, **kw):
        from gui.aprs.guiAPRS_SMS.route_schema import RouteSchema
        schema = RouteSchema(self.root, **kw)
        schema.pack(fill='both', expand=True)
        self.root.update()
        return schema

    def test_empty_route_and_hint(self):
        schema = self._schema(empty_text='Noch keine Route')
        schema.set_routes([[]])                                  # a) no 'max() of empty' on every <Configure>
        schema.event_generate('<Configure>')
        self.root.update()
        texts = [schema.itemcget(i, 'text') for i in schema.find_withtag('empty')]
        self.assertEqual(texts, ['Noch keine Route'])           # d)
        schema.set_routes([])
        self.assertEqual(len(schema.find_withtag('empty')), 1)

    def test_theme_background(self):
        """ b) the canvas takes the background of the active theme, again after <<ThemeChanged>> (W-T3: the expected
        colour comes from the theme, not a Linux colour); in a dark theme the canvas is dark too """
        from tkinter import ttk
        import fit_themes
        from gui.routing import common
        style = ttk.Style(self.root)
        start = style.theme_use()
        self.addCleanup(style.theme_use, start)
        schema = self._schema()
        for theme in fit_themes.ready(style):
            with self.subTest(theme=theme):
                style.theme_use(theme)
                if schema.winfo_viewable():
                    schema.event_generate('<<ThemeChanged>>')
                    self.root.update()
                else:
                    # W-T3: the Windows test VM runs in a service session without a desktop - no window is mapped
                    # and Tk delivers no event to it at all; the mapping theme -> canvas colour is checked directly
                    schema._theme()
                expected = common.theme_background(schema)
                self.assertTrue(expected)
                self.assertEqual(self.root.winfo_rgb(schema.cget('background')), self.root.winfo_rgb(expected))
                self.assertEqual(common.is_dark(schema), self._dark(schema.cget('background')))
                if theme == 'awdark':
                    self.assertTrue(self._dark(schema.cget('background')), schema.cget('background'))
        self.assertTrue(callable(common.palette))

    def _dark(self, colour) -> bool:
        red, green, blue = self.root.winfo_rgb(colour)
        return (0.299 * red + 0.587 * green + 0.114 * blue) / 65535 < 0.5

    def test_labels_do_not_overlap(self):
        """ c) 12 hops and 8 copies with long names: no two names of one row overlap, none out at the left """
        from ax25aprs.aprs_msg_route import message_route
        routes = []
        for r in range(8):
            path = [f'MD{d}DIGI-{10 + r}*' for d in range(1, 9)]
            routes.append(message_route({'from': f'MD{r}SEND-15', 'path': path, 'port_id': '1'}, 'MD9OWN-15'))
        schema = self._schema()
        schema.set_routes(routes)
        self.root.update()
        boxes = [schema.bbox(i) for i in schema.find_all() if schema.type(i) == 'text']
        self.assertTrue(boxes)
        self.assertGreaterEqual(min(b[0] for b in boxes), 0)
        by_row = {}
        for box in boxes:
            by_row.setdefault(box[1], []).append(box)
        for row in by_row.values():
            row.sort()
            for left, right in zip(row, row[1:]):
                self.assertLessEqual(left[2], right[0] + 1, (left, right))


class TestTranslations(unittest.TestCase):
    def test_message_window_in_all_languages(self):
        """ GUI>APRS-20: aprs_mw_* in all 11 languages, placeholders as in EN """
        import re
        from cfg.string_tab_aprs import STR_TABLE_APRS
        keys = [k for k in STR_TABLE_APRS if k.startswith('aprs_mw_')]
        self.assertGreaterEqual(len(keys), 40)
        for key in keys:
            texts = STR_TABLE_APRS[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            marks = set(re.findall(r'\{\d\}', texts[1]))
            self.assertTrue(all(set(re.findall(r'\{\d\}', t)) == marks for t in texts), key)
        self.assertEqual(STR_TABLE_APRS['aprs_mw_send'][3], 'Envoyer')       # FR, not the EN fallback
