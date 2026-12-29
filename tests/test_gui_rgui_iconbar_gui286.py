import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-286 / GUI-287 (user 29.12.): the remote GUI in the icon bar of the main window.
GUI-287: the icon ⌨ grey = access off, green = listener on, orange = at least one remote GUI logged in; the tooltip
gives the number and, for an admin, who (call, role, since) - from rgui.status of DEV-Core (the core filters by the
asking client's role), locally with web.status for port and TLS. Shown in the remote GUI too (asks rgui.status
only, no monitor line there). Never an address.
GUI-286: the remote GUI's login entry '⇄ MD2ABC admin' left the QSO status bar for the right of the icon bar:
the same text, tooltip and click, red while disconnected; too narrow, it takes a second row instead of being cut.
Calls MD<n>xxx, addresses RFC 5737."""
import sys
import tkinter as tk
import unittest
from types import ModuleType, SimpleNamespace as NS
from unittest import mock

from gui.guiMain import service_states as ss
from fit_themes import each_theme
from test_gui_service_icons import TestIconFrame


def tr(key):
    return {'svc_icon_rgui_clients': 'n={}', 'svc_icon_rgui_port': 'port={} tls={}', 'svc_icon_rgui_since': 'since {}',
            'rcon_role_admin': 'Admin', 'rcon_role_viewer': 'Viewer'}.get(key, key)


def rstat(n, on=True, logins=None):
    out = {'listener': 'on' if on else 'off', 'count': n}
    if logins is not None:
        out['logins'] = logins
    return out


def web(n, running=True):
    return {'gui': {'running': running, 'address': ['192.0.2.5', 10093], 'sessions': n, 'tls': True}}


class TestModel(unittest.TestCase):
    def test_three_levels(self):
        self.assertEqual(ss.rgui_level(ss.rgui_of(None, rstat(0, on=False))), 'off')
        self.assertEqual(ss.rgui_level(ss.rgui_of(None, rstat(0))), 'on')
        self.assertEqual(ss.rgui_level(ss.rgui_of(None, rstat(2))), 'busy')
        self.assertEqual(ss.rgui_level(ss.rgui_of(None, None)), 'off')                 # no answer
        self.assertEqual(ss.rgui_level(ss.rgui_of(web(1), None)), 'busy')              # a core without rgui.status
        self.assertEqual(ss.rgui_level(ss.rgui_of(web(1), rstat(0, on=False))), 'off')  # rgui.status decides

    def test_counter_check_off_counts_nobody(self):
        rg = ss.rgui_of(None, rstat(3, on=False, logins=[{'call': 'MD2ABC', 'role': 'admin', 'since': 0}]))
        self.assertEqual((rg['n'], rg['logins']), (0, None))

    def test_tip_admin_sees_who(self):
        since = 1767000000 // 60 * 60
        rg = ss.rgui_of(web(2), rstat(2, logins=[{'call': 'MD2ABC', 'role': 'admin', 'since': since},
                                                  {'call': 'MD3DEF', 'role': 'viewer', 'since': None}]))
        lines = ss.rgui_tip(rg, tr).split('\n')
        self.assertEqual(lines[1], 'n=2')
        self.assertTrue(lines[2].startswith('  MD2ABC Admin · since '), lines)
        self.assertEqual(lines[3], '  MD3DEF Viewer')
        self.assertEqual(lines[4], 'port=10093 tls=svc_icon_rgui_yes')
        self.assertNotIn('192.0.2.5', '\n'.join(lines))

    def test_tip_others_see_the_number_only(self):
        lines = ss.rgui_tip(ss.rgui_of(None, rstat(2)), tr).split('\n')
        self.assertEqual(lines, ['svc_icon_rgui', 'n=2'])

    def test_tip_many_short(self):
        rows = [{'call': f'MD2A{i:02d}', 'role': 'viewer', 'since': None} for i in range(12)]
        lines = ss.rgui_tip(ss.rgui_of(None, rstat(12, logins=rows)), tr).split('\n')
        self.assertEqual(len(lines), 2 + ss.RGUI_TIP_LOGINS + 1)
        self.assertEqual(lines[-1], f'  +{12 - ss.RGUI_TIP_LOGINS}')

    def test_odd_answers(self):
        rg = ss.rgui_of(None, {'listener': 'on', 'count': 'x', 'logins': [None, {'call': 5, 'role': 'root'}]})
        self.assertEqual((rg['n'], rg['logins']), (0, [('5', '', None)]))
        self.assertEqual(ss.rgui_tip(rg, tr).split('\n')[2], '  5 -')

    def test_strings_in_all_languages(self):
        from cfg.string_tab_mon import STR_TABLE_MON
        for key in ('svc_icon_rgui', 'svc_icon_rgui_since'):
            texts = STR_TABLE_MON[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all('{}' in s for s in texts) or key == 'svc_icon_rgui', key)
        self.assertNotIn('rot', STR_TABLE_MON['svc_icon_rgui'][0])                    # no longer red


class TestIcon(unittest.TestCase):
    setUp = TestIconFrame.setUp
    tearDown = TestIconFrame.tearDown

    def icon(self):
        return self.frame._status_frame.icon_tab['rgui']

    def look(self):
        icon = self.icon()
        return icon.icon_state, icon.icon.cget('foreground')

    def test_grey_green_orange_and_back(self):
        said = []
        self.frame._main_gui.sysMsg_to_monitor = said.append
        self.assertEqual(self.look()[0], False)                                     # grey before any answer
        seen = []
        for answer in (rstat(0, on=False), rstat(0), rstat(1), rstat(2), rstat(0), rstat(0, on=False)):
            self.frame.show_rgui(ss.rgui_of(None, answer))
            seen.append(self.look())
        self.assertEqual(seen, [(False, '#18e002'), (True, '#18e002'), (True, 'orange'), (True, 'orange'),
                                (True, '#18e002'), (False, '#18e002')])
        self.assertEqual(len(said), 3)                                              # 0->1, 1->2, 2->0 locally

    def test_counter_check_same_state_no_tk_call(self):
        self.frame.show_rgui(ss.rgui_of(None, rstat(1)))
        with mock.patch.object(self.frame._status_frame, 'set_icon_state') as setter:
            self.frame.show_rgui(ss.rgui_of(None, rstat(1)))
            self.assertEqual(setter.call_count, 0)

    def _web_service(self, logins, running=True):
        login = [NS(call=c, role=r, created=0.0, ended='') for c, r in logins]
        listener = NS(_api=NS(store=NS(logins=lambda: list(login))))
        svc = NS(status=lambda: web(len(login), running), listeners={'gui': listener} if running else {})
        mod = ModuleType('web.service')
        mod.get_web_service, mod.GUI_AREA = (lambda: svc), 'gui'
        return mod

    def _round(self, now):
        self.frame.rgui_tasker(now=now)
        for _ in range(30):
            self.pump()
            self.frame._main_gui.ui_client.poll()
            if not self.frame._rgui_ticket:
                break

    def test_over_rgui_status_async_with_who(self):
        import core.ui_port.settings_port  # noqa: F401  (registers web.status, rgui.status)
        asked = []
        real = self.frame._main_gui.ui_client.query_async

        def query_async(name, *a, **k):
            asked.append(name)
            return real(name, *a, **k)
        self.frame._main_gui.ui_client.query_async = query_async
        with mock.patch.dict(sys.modules, {'web.service': self._web_service([('MD2ABC', 'admin')])}), \
                mock.patch('gui.guiMain.ui_access.core_query', side_effect=AssertionError('waits')):
            self._round(100.0)
            self.assertEqual(self.look(), (True, 'orange'))
            tip = self.frame._tips['rgui']._text
            self.assertIn('MD2ABC', tip)
            self.assertIn('10093', tip)                                             # local: web.status too
            self.frame.rgui_tasker(now=101.0)                                       # within RGUI_POLL_S
        self.assertEqual(sorted(asked), ['rgui.status', 'web.status'])

    def test_listener_off_grey(self):
        import core.ui_port.settings_port  # noqa: F401
        with mock.patch.dict(sys.modules, {'web.service': self._web_service([], running=False)}):
            self._round(100.0)
        self.assertEqual(self.look()[0], False)
        self.assertEqual(self.frame._tips['rgui']._text.split('\n')[1:], [self.frame._tr('svc_icon_rgui_off')])

    def test_remote_gui_shows_it_asks_rgui_status_only(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        gui = self.frame._main_gui
        gui.ui_client.origin = 'net'
        try:
            frame = AlarmIconFrame(self.root, gui)
        finally:
            gui.ui_client.origin = 'local'
        self.root.update()
        self.assertEqual(frame._status_frame.icon_tab['rgui'].icon.winfo_manager(), 'pack')
        self.assertEqual(frame._rgui_queries(), ('rgui.status',))
        said = []
        gui.sysMsg_to_monitor = said.append
        frame.show_rgui(ss.rgui_of(None, rstat(1)))
        self.assertEqual(frame._status_frame.icon_tab['rgui'].icon.cget('foreground'), 'orange')
        self.assertEqual(said, [])                                                  # no monitor line there

    def test_nothing_readable_keeps_the_icon(self):
        self.frame.show_rgui(ss.rgui_of(None, rstat(1)))
        self.frame._rgui_wait = {'rgui.status'}
        self.frame._rgui_answers = {}
        with mock.patch.object(self.frame, '_rgui_queries', return_value=('rgui.status',)):
            self.frame._rgui_came(False, 'refused', None, 'rgui.status')
        self.assertEqual(self.look(), (True, 'orange'))

    def test_no_client_no_wait_left(self):
        with mock.patch('gui.guiMain.ui_access.core_query_async', return_value=0):
            self.frame.rgui_tasker(now=500.0)
        self.assertEqual((self.frame._rgui_ticket, self.frame._rgui_wait), (0, set()))
        self.frame.rgui_tasker(now=503.0)                                           # asks again later


class TestRemoteEntry(unittest.TestCase):
    """ GUI-286: the entry in the icon bar (AlarmIconFrame.show_remote), no longer in the QSO status bar """
    setUp = TestIconFrame.setUp
    tearDown = TestIconFrame.tearDown

    def test_hidden_until_shown_then_rightmost_and_clickable(self):
        frame = self.frame
        label = frame.remote_label
        self.assertEqual(label.winfo_manager(), '')                                 # local GUI: nothing there
        self.root.geometry('900x80')
        self.root.update()
        clicks = []
        frame.show_remote('⇄ MD2ABC admin', 'tip', on_click=lambda: clicks.append(1))
        self.root.update()
        self.assertIs(frame._remote_row.pack_slaves()[0], label)                    # first packed right: rightmost
        self.assertEqual(label.cget('text'), '⇄ MD2ABC admin')
        normal_bg = label.cget('bg')
        label.event_generate('<Button-1>')
        self.assertEqual(clicks, [1])
        frame.show_remote('⚠ disconnected - read only', 'tip', alarm=True)
        self.assertEqual((label.cget('bg'), label.cget('fg')), ('firebrick', 'white'))
        self.assertNotEqual(normal_bg, 'firebrick')
        self.assertEqual(frame._remote_full, 'tip')
        frame.show_remote('')
        self.assertEqual(label.winfo_manager(), '')
        label.event_generate('<Button-1>')                                          # no handler left
        self.assertEqual(clicks, [1])

    def test_status_bar_free(self):
        from gui.guiMain.frames import guiMain_ConnStatusFrame as M
        self.assertFalse(hasattr(M.ConnStatusBar, 'show_remote'))

    def test_narrow_takes_the_second_row_not_cut(self):
        frame = self.frame
        self.root.deiconify()
        self.root.geometry('600x80')
        self.root.update()
        frame.show_remote('⇄ MD2ABC admin', 'tip')
        self.root.update()
        self.assertFalse(frame.remote_wrapped)
        need = frame._row_need(frame._remote_row)
        self.root.geometry(f'{max(120, need - 60)}x80')                             # icons alone just fit, not more
        self.root.update()
        frame._fit_remote()
        self.root.update()
        self.assertTrue(frame.remote_wrapped)
        label = frame.remote_label
        self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth())        # not cut
        self.assertLessEqual(label.winfo_rootx() + label.winfo_width(), frame.winfo_rootx() + frame.winfo_width() + 1)
        frame.show_remote('⚠ disconnected - read only (MD2ABC)', 'tip', alarm=True)
        self.root.update()
        self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth())
        self.root.geometry('900x80')
        self.root.update()
        frame._fit_remote()
        self.root.update()
        self.assertFalse(frame.remote_wrapped)                                      # back into the one row
        self.assertEqual(frame._remote_row2.winfo_manager(), '')

    def test_link_window_uses_the_icon_bar(self):
        from gui.remote_connect import remote_link
        session = NS(status=lambda _tr: ('⇄ MD2ABC admin', 'tip'), read_only=False, role='admin',
                     profile={'call': 'MD2ABC'}, server='192.0.2.5:10094', state='connected', asks_password=False,
                     on_change=None)
        gui = NS(core_boot=NS(session=session, factory=None), Alarm_Frame=self.frame, main_win=self.root)
        with mock.patch.object(remote_link.RemoteLink, 'attach', lambda link, s: link):
            link = remote_link.link_window(gui)
        self.assertIs(link._bar, self.frame)
        self.assertIsNone(remote_link.link_window(NS(core_boot=NS(session=session))))   # no icon bar: nothing



@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestRemoteEntryFit(unittest.TestCase):
    """ GUI-286: wide, just wide enough for the icons alone, and the longer red text - nothing of the bar cut """
    setUp = TestIconFrame.setUp
    tearDown = TestIconFrame.tearDown

    def _not_cut(self, why):
        frame = self.frame
        for widget in list(frame._remote_row.pack_slaves()) + [frame.remote_label]:
            if widget.winfo_manager() == 'pack':
                self.assertGreaterEqual(widget.winfo_width(), widget.winfo_reqwidth(), f'{why}: {widget}')
        label = frame.remote_label
        self.assertLessEqual(label.winfo_rootx() + label.winfo_width(), frame.winfo_rootx() + frame.winfo_width() + 1,
                             why)

    def test_fit_nothing_cut(self):
        frame = self.frame
        self.root.deiconify()
        icons_only = frame._row_need(frame._remote_row) + 4
        lost = '⚠ ' + frame._tr('rcon_st_lost') + ' (MD2ABC)'
        for width in (1400, icons_only):
            for text, alarm in (('⇄ MD2ABC admin', False), (lost, True)):
                self.root.geometry(f'{width}x90')
                frame.show_remote(text, 'tip', alarm=alarm)
                for _ in range(3):
                    self.root.update()
                    frame._fit_remote()
                self._not_cut(f'{width} {text}')
        frame.show_remote('')
        self.root.update()
        self.assertEqual(frame._remote_row2.winfo_manager(), '')


    def test_fit_all_languages_rooms_scales(self):
        """ KOORDINATION>GUI-290: every language x theme (each_theme) x 100/+10 % x 1280 / 1536 px wide and just
            wide enough for the icons - every short text status_text gives (all states, longest role) not cut;
            the tightest rest in px goes to stderr for the report """
        import tkinter.font as tkfont
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        from gui.remote_connect import connect_model as cm
        frame = self.frame
        self.root.deiconify()
        fonts = {n: tkfont.Font(root=self.root, name=n, exists=True) for n in guiCL_fit.NAMED_FONTS}
        sizes = {n: f.cget('size') for n, f in fonts.items()}
        try:
            rests = self._fit_rests(frame, fonts, sizes, cm, tr_of=lambda lang: lambda k: get_strTab(k, lang),
                                    langs=sorted(set(LANG_IND.values())), lang_patch=lambda lang: mock.patch.object(
                                        POPT_CFG, 'get_guiCFG_language', return_value=lang))
        finally:
            for name, size in sizes.items():
                fonts[name].configure(size=size)
        frame.show_remote('')
        self.assertTrue(rests)
        low = min(rests)
        sys.stderr.write(f'\nFIT GUI-286 remote entry: {len(rests)} cases, tightest rest {low[0]} px ({low[1]})\n')

    def _fit_rests(self, frame, fonts, sizes, cm, tr_of, langs, lang_patch) -> list:
        from gui.gui_classes import guiCL_fit
        rests = []
        for scale in (1.0, 1.1):
            for name, size in sizes.items():
                fonts[name].configure(size=size)
            guiCL_fit.scale_fonts(self.root, scale)
            for lang in langs:
                texts = {cm.status_text(tr_of(lang), state, 'MD2ABC-15', 'operator')[0] for state in cm.STATES}
                with lang_patch(lang):
                    for text in sorted(texts, key=len):
                        alarm = text.startswith('⚠')
                        self.root.geometry('1280x90')
                        frame.show_remote(text, 'tip', alarm=alarm)
                        self.root.update()
                        icons_only = frame._row_need(frame._remote_row) + 4
                        for width in (1280, 1536, icons_only):
                            self.root.geometry(f'{width}x90')
                            for _ in range(3):
                                self.root.update()
                                frame._fit_remote()
                            why = f'x{scale} lang {lang} {width} {text!r}'
                            self._not_cut(why)
                            label = frame.remote_label
                            rests.append((frame.winfo_rootx() + frame.winfo_width()
                                          - label.winfo_rootx() - label.winfo_width(), why))
        return rests


if __name__ == '__main__':
    unittest.main()
