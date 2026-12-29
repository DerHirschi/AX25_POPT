"""
P182 (KOORDINATION>DIREWOLF-60): the frame "GPIO status" - its Tk-free model (gui/guiMain/gpio_status_model) and the
view (gui/guiMain/gpio_status_view). A fake ask(); no core, no GPIO. The view part needs a display (xvfb-run).

  * texts: every key in all 11 languages, placeholders kept, English = the model's fallback
  * model: rows in signal order, port prefix with several ports, symbol word for every state, hint text for
    mismatch / fallback; no answer keeps the rows, grey and "stale" in the text (never "off"); head lines
  * view (GUI-2 rule 3): at most one ask on the way, nothing asked while not mapped or below admin, a refusal
    shows stale and the next tick asks again; compact = one port, three columns
  * fit (GUI-2 rule 1): no text cut in any language and theme at +10 %; the columns are as wide as their texts;
    the compact frame stays within COMPACT_MAX_W (a part of the Dire Wolf page at 1280x720)
Calls MD<n>xxx.
"""
import os
import re
import unittest

import cli  # noqa: F401  (import order)
from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
from gui.guiMain import gpio_status_model as gm

COMPACT_MAX_W = 560         # px: the compact frame next to the other Dire Wolf settings (1280x720, +10 %)


def _answer(n_ports=1, hint='', state='on'):
    ports = []
    for pid in range(n_ports):
        ports.append({'port': pid, 'instance': f'dw{pid}', 'channel': 0, 'running': True, 'gpio': True, 'rows': [
            dict(sig='popt_dcd', pin=5, dir='popt_in', state='off', since_s=600.0, changes=12, source='edge',
                 level=None, hint=''),
            dict(sig='ptt', pin=17, dir='dw_out', state=state, since_s=3.2, changes=4, source='dw', level=True,
                 hint=hint),
            dict(sig='txinh', pin='gpiochip0/22', dir='dw_in', state='?', since_s=None, changes=None,
                 source='pin', level=None, hint=''),
        ]})
    return {'ports': ports}


def _widest_answer():
    rows = [dict(sig=s, pin='gpiochip10/27', dir='dw_out', state='?', since_s=86000.0, changes=99999, source='dw',
                 level=None, hint=h)
            for s, h in zip(gm.SIG_ORDER, ('mismatch', 'fallback', 'no_lines', 'not_running', 'mismatch'))]
    return {'ports': [{'port': p, 'instance': 'dw', 'channel': 0, 'running': True, 'gpio': False, 'rows': rows}
                      for p in (10, 11)]}


class TestTexts(unittest.TestCase):
    def test_all_languages(self):
        for key, en in gm.TEXTS.items():
            with self.subTest(key=key):
                texts = STR_TABLE_DIREWOLF[key]
                self.assertEqual(len(texts), 11)
                self.assertEqual(texts[1], en)
                self.assertTrue(all(t.strip() for t in texts))
                self.assertEqual({len(re.findall(r'\{\}', t)) for t in texts}, {en.count('{}')})


class TestModel(unittest.TestCase):
    def test_rows(self):
        m = gm.GpioStatusModel()
        m.update(_answer(), 10.0)
        rows = m.rows(10.5)
        self.assertEqual([r['signal'] for r in rows], ['PTT (Dire Wolf)', 'TXINH (Dire Wolf)', 'DCD input (PoPT)'])
        ptt = rows[0]
        self.assertEqual((ptt['pin'], ptt['state'], ptt['state_key'], ptt['since'], ptt['changes'], ptt['stale']),
                         ('GPIO 17', 'on', gm.STATE_ON, '3 s', '4', False))
        self.assertEqual((rows[1]['pin'], rows[1]['state'], rows[1]['since'], rows[1]['changes']),
                         ('gpiochip0/22', 'unknown', '', ''))
        self.assertEqual(rows[2]['since'], '10 min')
        self.assertEqual(m.head(10.5), '')

    def test_hints_and_ports(self):
        m = gm.GpioStatusModel(text=lambda k: None)       # a table without the key: English
        m.update(_answer(2, hint='mismatch'), 0.0)
        rows = m.rows(0.0)
        self.assertEqual(len(rows), 6)
        self.assertTrue(rows[0]['signal'].startswith('Port 0: '))
        self.assertEqual((rows[0]['state_key'], rows[0]['hint']), (gm.STATE_HINT, gm.TEXTS['dw_gs_hint_mismatch']))
        one = m.rows(0.0, port=1, all_ports=False)
        self.assertEqual([r['port'] for r in one], [1, 1, 1])
        self.assertFalse(one[0]['signal'].startswith('Port'))
        self.assertEqual(m.port_ids(), [0, 1])

    def test_no_answer_keeps_rows_stale_never_off(self):
        m = gm.GpioStatusModel()
        self.assertEqual((m.rows(0.0), m.head(0.0)), ([], ''))
        m.update(_answer(state='off'), 0.0)
        m.failed('timeout', 1.0)
        rows = m.rows(1.0)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r['stale'] for r in rows))
        self.assertEqual(rows[0]['state'], 'off (stale - no answer)')
        self.assertEqual(rows[0]['since'], '')
        self.assertEqual(m.head(1.0), gm.TEXTS['dw_gs_stale'])
        m.update(_answer(), 2.0)
        self.assertFalse(m.rows(2.0)[0]['stale'])
        self.assertTrue(m.rows(2.0 + gm.STALE_S + 0.1)[0]['stale'], 'an old answer is stale too')
        m.update({'nope': 1}, 9.0)
        self.assertTrue(m.stale(9.0))

    def test_heads(self):
        m = gm.GpioStatusModel()
        m.update({'ports': []}, 0.0)
        self.assertEqual(m.head(0.0), gm.TEXTS['dw_gs_none'])
        m.update({'ports': [dict(_answer()['ports'][0], gpio=False)]}, 0.0)
        self.assertEqual(m.head(0.0), gm.TEXTS['dw_gs_no_levels'])
        m.update(_widest_answer(), 0.0)
        self.assertEqual(m.head(0.0), '', 'pins on a gpiod chip are never read: no hint')
        self.assertEqual(gm.since_text(None), '')
        self.assertEqual([gm.since_text(s) for s in (0, 119, 120, 7199, 7200)], ['0 s', '119 s', '2 min', '119 min',
                                                                                 '2 h'])


class _Asker:
    def __init__(self, answer=None):
        self.calls, self.pending, self.answer = [], [], answer

    def __call__(self, name, done, /, **args):
        self.calls.append((name, args))
        self.pending.append(done)
        return len(self.calls)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.geometry('900x400')

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def view(self, **kw):
        from gui.guiMain.gpio_status_view import GpioStatusFrame
        self.clock = [0.0]
        ask = kw.pop('ask', None) or _Asker()
        v = GpioStatusFrame(self.root, ask, clock=lambda: self.clock[0], poll_ms=10 ** 6, **kw)
        v.pack(fill='both', expand=True)
        self.root.update()
        self.addCleanup(v.destroy)
        return v, ask

    def test_one_ask_on_the_way(self):
        v, ask = self.view()
        v.poll()
        v.poll()
        self.assertEqual(ask.calls, [('ext.gpio_status', {'port': -1})])
        ask.pending[0](True, '', _answer(2))
        self.assertEqual(len(v.tree.get_children()), 6)
        self.assertEqual(list(v.choice.cget('values')), ['All Dire Wolf ports', 'Port 0', 'Port 1'])
        v.choice.current(2)
        v._on_choice()
        self.assertEqual(len(v.tree.get_children()), 3)
        v.poll()
        self.assertEqual(len(ask.calls), 2)
        ask.pending[1](False, 'timeout', None)
        items = v.tree.get_children()
        self.assertEqual(len(items), 3, 'rows kept')
        self.assertEqual(v.tree.item(items[0], 'tags'), ('stale',))
        self.assertIn('stale', v.tree.item(items[0], 'values')[2])
        v.poll()
        self.assertEqual(len(ask.calls), 3, 'asked again on the next tick')

    def test_not_mapped_and_not_admin(self):
        v, ask = self.view()
        v.pack_forget()
        self.root.update()
        v._tick()
        v.stop()
        self.assertEqual(ask.calls, [])
        v2, ask2 = self.view(is_admin=lambda: False)
        v2.poll()
        self.assertEqual(ask2.calls, [('ext.gpio_state', {'port': -1})], 'viewer / operator: without pins')
        self.assertEqual(tuple(v2.tree['columns']), ('signal', 'state', 'since'))
        viewer = {'ports': [{'port': 0, 'rows': [dict(sig='ptt', state='on', since_s=3, hint='')]}]}
        ask2.pending[0](True, '', viewer)
        values = v2.tree.item(v2.tree.get_children()[0], 'values')
        self.assertEqual(list(values), ['PTT (Dire Wolf)', '● on', '3 s'])

    def test_not_sent_is_stale(self):
        v, _ask = self.view(ask=lambda name, done, **a: 0)
        v.poll()
        self.assertTrue(v.model.stale(0.0))
        self.assertEqual(v._ticket, 0)

    def test_compact(self):
        opened = []
        v, ask = self.view(compact=True, get_port=lambda: 1, on_open=lambda: opened.append(1))
        self.assertEqual(tuple(v.tree['columns']), ('signal', 'pin', 'state'))
        v.poll()
        self.assertEqual(ask.calls, [('ext.gpio_status', {'port': 1})])
        ask.pending[0](True, '', _answer(2))
        self.assertEqual(len(v.tree.get_children()), 3)
        v.open_btn.invoke()
        self.assertEqual(opened, [1])
        v3, ask3 = self.view(compact=True, get_port=lambda: None)
        v3.poll()
        self.assertEqual(ask3.calls, [], 'no port chosen: nothing asked')

    def test_fit_every_language_and_theme(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        import fit_themes
        from gui.gui_classes import guiCL_fit
        from gui.guiMain.gpio_status_view import COL_PAD, GpioStatusFrame
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        themes = fit_themes.ready(style)
        old = style.theme_use()
        bad = []
        try:
            for theme in themes:
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, 1.1)
                style.theme_use(theme)
                for lang in range(11):
                    text = lambda k, lang=lang: STR_TABLE_DIREWOLF.get(k, (k,) * 11)[lang]       # noqa: E731
                    for compact in (False, True):
                        ask = _Asker()
                        v = GpioStatusFrame(self.root, ask, text=text, compact=compact, get_port=lambda: 10,
                                            on_open=(lambda: None) if compact else None, poll_ms=10 ** 6)
                        v.pack(fill='both', expand=True)
                        v.poll()
                        ask.pending[0](True, '', _widest_answer())
                        self.root.update_idletasks()
                        font = v._font()
                        for item in v.tree.get_children():
                            for col, val in zip(v.tree['columns'], v.tree.item(item, 'values')):
                                if font.measure(str(val)) + COL_PAD > int(v.tree.column(col, 'width')):
                                    bad.append((theme, lang, compact, col, val))
                        if compact and v.winfo_reqwidth() > COMPACT_MAX_W:
                            bad.append((theme, lang, 'compact width', v.winfo_reqwidth()))
                        if v.open_btn is not None and v.open_btn.winfo_reqwidth() < \
                                font.measure(str(v.open_btn.cget('text'))):
                            bad.append((theme, lang, 'button cut'))
                        v.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old)
        self.assertEqual(bad[:10], [])


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestSideFits(unittest.TestCase):
    """ GUI>DIREWOLF-9: the side tab (a page of the side frame, MAX_W x MAX_H at 1280x720) - every language and
        theme at +10 %, the widest answer (five signals with hints, two ports, admin and viewer); Gegenprobe: the
        full view does not fit, so the measure catches it """
    MAX_W, MAX_H = 425, 178                  # tests/test_gui_prp_side_fit (R48 measured)

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def measure(self, side: bool):
        import tkinter as tk
        import tkinter.font as tkfont
        from tkinter import ttk
        import fit_themes
        from gui.gui_classes import guiCL_fit
        from gui.guiMain.gpio_status_view import GpioStatusFrame
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        from settings_fit_base import all_langs
        themes = fit_themes.ready(style)
        self.themes = tuple(themes)
        old = style.theme_use()
        over = []
        self.rest = (10 ** 6, 10 ** 6, '')         # the tightest (dx, dy, where) left
        try:
            for theme in themes:
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, 1.1)
                style.theme_use(theme)
                for lang in all_langs():
                    text = lambda k, lang=lang: STR_TABLE_DIREWOLF.get(k, (k,) * 11)[lang]       # noqa: E731
                    for admin in (True, False):
                        holder = tk.Frame(self.root)
                        ask = _Asker()
                        v = GpioStatusFrame(holder, ask, text=text, side=side, is_admin=lambda a=admin: a,
                                            poll_ms=10 ** 6)
                        v.pack()
                        v.poll()
                        answer = _widest_answer()
                        if not admin:
                            for p in answer['ports']:
                                p['rows'] = [dict(sig=r['sig'], state=r['state'], since_s=86000, hint=r['hint'])
                                             for r in p['rows']]
                        ask.pending[0](True, '', answer)
                        v.model.failed('timeout', 0.0)        # stale too: the widest state line
                        v.refresh()
                        self.root.update_idletasks()
                        w, h = v.winfo_reqwidth(), v.winfo_reqheight()
                        if w > self.MAX_W or h > self.MAX_H:
                            over.append(f'{theme} lang {lang} admin {admin}: {w}x{h}')
                        where = f'{theme} lang {lang} admin {admin}'
                        self.rest = (min(self.rest[0], self.MAX_W - w), min(self.rest[1], self.MAX_H - h),
                                     where if min(self.MAX_W - w, self.MAX_H - h) < min(self.rest[:2])
                                     else self.rest[2])
                        if side:
                            holder.configure(width=self.MAX_W, height=self.MAX_H)
                            v.pack_forget()
                            v.place(x=0, y=0, width=self.MAX_W, height=self.MAX_H)
                            holder.pack()
                            self.root.update_idletasks()
                            over += [f'{where}: {r}' for r in guiCL_fit.overflow(holder)]
                            if v.head.cget('text').endswith('…'):
                                over.append(f'{where}: state line cut')
                        if side and len(v.tree.get_children()) > int(v.tree.cget('height')):
                            over.append(f'{theme} lang {lang}: rows hidden')
                        holder.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old)
        return over

    def test_side_fit(self):
        """ KOORDINATION>DIREWOLF-63: 11 languages x 6 themes, +10 %; 1280x720 is the smaller page (178 px high,
            1536x810: 223), so it decides. No overflow, no cut text; the tightest rest goes to the log """
        import sys
        import fit_themes
        over = self.measure(side=True)
        if not fit_themes.win_limited():         # the Windows fit runs 'default' only
            self.assertEqual(set(fit_themes.BUILT_IN + fit_themes.AWTHEMES) - set(self.themes), set(),
                             'all six themes (POPT_FUNK_AWTHEMES_DIR)')
        print(f'\nGPIO side tab: tightest rest {self.rest[0]} px wide, {self.rest[1]} px high ({self.rest[2]}), '
              f'{len(self.themes)} themes x 11 languages', file=sys.stderr)
        self.assertEqual(over[:10], [])

    def test_full_view_would_not_fit(self):
        self.assertTrue(self.measure(side=False), 'Gegenprobe: the measure must see the full view too wide')

    def test_side_tooltips_and_choice(self):
        from gui.guiMain.gpio_status_view import GpioStatusFrame
        ask = _Asker()
        v = GpioStatusFrame(self.root, ask, side=True, poll_ms=10 ** 6)
        self.addCleanup(v.destroy)
        v.poll()
        ask.pending[0](True, '', _answer(2, hint='mismatch'))
        self.assertEqual(list(v.choice.cget('values')), ['Port 0', 'Port 1'])
        self.assertEqual(len(v.tree.get_children()), 3, 'one port, no prefix')
        first = v.tree.get_children()[0]
        self.assertFalse(v.tree.item(first, 'values')[0].startswith('Port'))
        self.assertEqual(v._tips[first], 'GPIO 17 · Changes 4 · ' + gm.TEXTS['dw_gs_hint_mismatch'])
        self.assertIn(gm.TEXTS['dw_gs_hint_mismatch'], v._status)
        v.choice.current(1)
        v._on_choice()
        self.assertEqual({v.tree.item(i, 'values')[0] for i in v.tree.get_children()},
                         {'PTT (Dire Wolf)', 'TXINH (Dire Wolf)', 'DCD input (PoPT)'})
        v.model.failed('timeout', 0.0)
        v.refresh()
        self.assertTrue(v.head.cget('text').startswith(gm.TEXTS['dw_gs_stale'][:10]))
        self.assertNotIn('stale', v.tree.item(v.tree.get_children()[0], 'values')[1])


class TestComparePane(unittest.TestCase):
    def test_registered(self):
        from tests.gui_compare import iface_args, windows
        self.assertIn('pane:gpio_status', windows.PANES)
        self.assertEqual(iface_args.QUERY_ARGS['ext.gpio_status'], {})

    def test_ask_again_inventory(self):
        from tests.test_gui_ask_again_r73 import INVENTORY, TICK
        self.assertEqual(INVENTORY['gui/guiMain/gpio_status_view.py'][0], TICK)


if __name__ == '__main__':
    unittest.main()
