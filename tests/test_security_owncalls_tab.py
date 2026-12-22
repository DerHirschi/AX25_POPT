"""
Security Center C7: tab 'Own calls' (gui/security/tab_owncalls.py, model own_call_*, snapshot 'own_call'
with areas / area_errors / known). Calls MD<n>xxx only. The GUI part needs a display (xvfb-run).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from core.security.own_calls import OwnCallGuard
from tests.test_security_core import Clock
from tests.test_security_own_calls import frame, OWN, T0
from tests import test_security_gui as base
from gui.security import model

DAY = 86400


def S(key):
    return key                  # model texts as keys: the tests do not depend on the GUI language


class TestSnapshot(unittest.TestCase):
    def test_areas_and_failed_area(self):
        g = OwnCallGuard(Clock(T0))
        g.register('stations', lambda: ['md2saw-7', 'MD2SAW', 'bad call'])
        g.register('node', lambda: ['MD4NOD'])

        def broken():
            raise OSError('config not readable')
        g.register('bbs', broken)
        with mock.patch('core.security.own_calls._log_err') as log:
            g.apply_cfg({'measure': True})
        self.assertEqual(log.call_count, 1)                  # not silent (B-0318)
        snap = g.snapshot()
        self.assertEqual(snap['areas'], {'stations': ['MD2SAW', 'MD2SAW-7'], 'node': ['MD4NOD']})
        self.assertEqual(snap['area_errors'], ['bbs'])
        self.assertEqual(snap['calls'], 3)
        self.assertEqual(snap['known'], [])

    def test_split_call_takes_only_ax25_calls(self):
        from core.security.own_calls import split_call
        self.assertEqual(split_call(' md2saw-7 '), ('MD2SAW', 7))
        for bad in ('NOT A CALL', 'MD2SAWX', 'MD2/SAW', '-7', 'MD2SAW-16', ''):
            self.assertIsNone(split_call(bad), bad)

    def test_known_in_snapshot(self):
        g = OwnCallGuard(Clock(T0), {'measure': True, 'known': [{'call': 'md2saw-7', 'path': 'p3|direct',
                                                                  'until': 0, 'note': 'second digi'}]})
        self.assertEqual(g.snapshot()['known'], [{'call': 'MD2SAW-7', 'path': 'p3|direct', 'until': 0.0,
                                                   'note': 'second digi'}])
        g.snapshot()['known'][0]['note'] = 'changed'          # a copy: the GUI cannot change the guard
        self.assertEqual(g.cfg['known'][0]['note'], 'second digi')


class TestModel(unittest.TestCase):
    def test_sentence(self):
        now = T0
        self.assertEqual(model.own_call_sentence({'on': False}, s=S, now=now), ('sec_oc_off', 'knock'))
        text, tag = model.own_call_sentence({'on': True, 'since': now - 60, 'seen': []}, s=S, now=now)
        self.assertEqual((text, tag), ('sec_oc_measure', 'ok'))
        text, tag = model.own_call_sentence({'on': True, 'warn': True, 'since': now, 'seen': []}, 2, s=S, now=now)
        self.assertEqual(tag, 'flood')                        # open notices
        text, tag = model.own_call_sentence({'on': True, 'area_errors': ['bbs']}, s=S, now=now)
        self.assertEqual(tag, 'login')
        self.assertIn('sec_oc_area_error', text)

    def test_sentence_never_ok_without_data(self):
        for oc in (None, {}, 'x', {'seen': []}):              # missing or broken part: never 'off' or 'all good'
            self.assertEqual(model.own_call_sentence(oc, s=S), ('sec_oc_unreadable', 'login'))

    def test_area_rows(self):
        oc = {'areas': {'pipe': ['MD7PIP'], 'stations': ['MD2SAW', 'MD2SAW-7'], 'extra': ['MD9XYZ']},
              'area_errors': ['bbs']}
        rows = model.own_call_area_rows(oc, s=S)
        self.assertEqual([r[0] for r in rows],
                         ['stations|MD2SAW', 'stations|MD2SAW-7', 'bbs|!', 'pipe|MD7PIP', 'extra|MD9XYZ'])
        self.assertEqual(rows[2][1][1], 'sec_oc_not_readable')
        self.assertEqual(rows[2][2], ('login',))
        self.assertEqual(rows[4][1][0], 'extra')              # unknown area: its own name
        self.assertEqual(model.own_call_area_rows(None), [])

    def test_seen_rows_last_7_days(self):
        now = T0
        oc = {'seen': [
            {'call': 'MD2SAW-7', 'path': 'p3|direct', 'port_id': 3, 'kind': 'direct', 'level': 'strong', 'n': 4,
             'last': now - 60, 'over': True},
            {'call': 'MD2SAW-9', 'path': 'p1|MD1DIG', 'port_id': 1, 'kind': 'digi', 'level': 'medium', 'n': 1,
             'last': now - 2 * DAY, 'check': True},
            {'call': 'MD2SAW-1', 'path': '', 'port_id': -1, 'kind': 'connect', 'level': 'weak', 'n': 1,
             'last': now - 8 * DAY}]}
        rows = model.own_call_seen_rows(oc, now=now, s=S)
        self.assertEqual([r[0] for r in rows], ['MD2SAW-7|p3|direct', 'MD2SAW-9|p1|MD1DIG'])   # 8 days: gone
        first, second = rows
        self.assertEqual(first[1][:5], ('MD2SAW-7', 'p3|direct', '3', 'sec_oc_kind_direct', '! sec_oc_level_strong'))
        self.assertEqual(first[2], ('login',))
        self.assertEqual((second[1][4], second[2]), ('sec_oc_level_check', ('calls',)))
        self.assertEqual(model.split_seen_key(first[0]), ('MD2SAW-7', 'p3|direct'))

    def test_known_rows(self):
        now = T0
        rows = model.own_call_known_rows([
            {'call': 'MD2SAW-7', 'path': 'p3|direct', 'until': 0, 'note': 'digi'},
            {'call': 'MD2SAW-9', 'path': '', 'until': now + 3600, 'note': ''},
            {'call': 'MD2SAW-1', 'path': '', 'until': now - 1, 'note': ''}], now=now, s=S)
        self.assertEqual(rows[0], ('MD2SAW-7|p3|direct', ('MD2SAW-7', 'p3|direct', 'sec_permanent', 'digi'), ('ok',)))
        self.assertEqual(rows[1][1][1], 'sec_oc_every_path')
        self.assertEqual((rows[2][1][2], rows[2][2]), ('sec_oc_expired', ('knock',)))

    def test_notice_jumps_to_the_observation(self):
        self.assertEqual(model.notice_target('owncall:MD2SAW-7|p3|direct'),
                         ('owncalls', {'select': 'MD2SAW-7|p3|direct'}))

    def test_texts_complete(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY as T
        keys = [k for k in T if k.startswith('sec_oc_')] + ['sec_tab_owncalls']
        self.assertGreater(len(keys), 40)
        for key in keys:
            self.assertEqual(len(T[key]), 11, key)
        for key in ('sec_oc_measure', 'sec_oc_warn', 'sec_oc_seen', 'sec_oc_this_path', 'sec_oc_area_error'):
            for text in T[key]:
                text.format('x', 'y', 'z')
        for text in T['sec_oc_remove_confirm']:
            text.format(call='MD2SAW-7', path='p3')
        for h in model.KNOWN_HOURS:
            self.assertIn(f'sec_oc_hours_{h}', T)
        self.assertNotIn('Regeln > System', T['sec_own_call_known_confirm'][0])   # the list is on the new tab


class TestOwnCallsWindow(base.TestWindow):
    def _guard(self):
        self.sec.admin.set_cfg(dict(self.sec.admin.get_cfg(), own_call_guard={'measure': True, 'warn': True}),
                               who='test')
        self.assertTrue(self.wait(lambda: self.eng.own_calls.warn))
        oc = self.eng.own_calls
        oc.register('stations', lambda: list(OWN))
        oc.refresh()
        oc._started -= 200
        return oc

    def _tab(self):
        self.win.show('owncalls')
        return self.win.tabs['owncalls']

    def test_tab_after_calls(self):
        from gui.security.security_window import TAB_ORDER
        self.assertEqual(TAB_ORDER.index('owncalls'), TAB_ORDER.index('calls') + 1)
        tab = self._tab()
        self.assertTrue(self.wait(lambda: tab._sentence.cget('text') == model.tr('sec_oc_off')))

    def test_observation_known_device_and_remove(self):
        oc = self._guard()
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        tab = self._tab()
        key = 'MD2SAW-7|p3|direct'
        self.assertTrue(self.wait(lambda: tab._tree.tree.exists(key)))
        self.assertTrue(tab._areas.tree.exists('stations|MD2SAW-7'))
        self.assertTrue(self.wait(lambda: '1' in tab._sentence.cget('text')))     # one open notice
        # the notice jumps here and selects the observation
        ntc = self.eng.notices.list(states=('open',))[0]
        from gui.security.tab_lists import open_notice_cause
        self.win.show('overview')
        self.assertTrue(open_notice_cause(self.win, ntc))
        self.assertTrue(self.wait(lambda: tab._tree.tree.selection() == (key,)))
        self.assertEqual((tab._call.get(), tab._path), ('MD2SAW-7', 'p3|direct'))
        tab._hours.current(2)                                  # 7 days
        tab._note.set('second digi')
        tab._add()
        self.assertTrue(self.wait(lambda: self.eng.cfg['own_call_guard']['known']))
        ent = self.eng.cfg['own_call_guard']['known'][0]
        self.assertEqual((ent['call'], ent['path'], ent['note']), ('MD2SAW-7', 'p3|direct', 'second digi'))
        self.assertAlmostEqual(ent['until'] - self.clock(), 7 * DAY, delta=120)
        self.assertTrue(self.wait(lambda: self.eng.notices.list(states=('open',)) == []))
        self.assertTrue(self.wait(lambda: any(r.get('action') == 'sec_own_call_known' and r.get('service') == 'gui'
                                              for r in (self.sec.snapshot() or {}).get('audit', []))))   # audited
        self.assertTrue(self.wait(lambda: tab._known_tree.tree.exists(key)))
        tab._known_tree.tree.selection_set(key)
        self.root.update()
        with mock.patch('gui.security.tab_owncalls.messagebox.askyesno', return_value=False):
            tab._remove()                                       # cancelled: stays
        self.assertEqual(len(self.eng.cfg['own_call_guard']['known']), 1)
        with mock.patch('gui.security.tab_owncalls.messagebox.askyesno', return_value=True):
            tab._remove()
        self.assertTrue(self.wait(lambda: self.eng.cfg['own_call_guard']['known'] == []))

    def test_every_path_and_typed_call(self):
        self._guard()
        tab = self._tab()
        tab._add()                                              # no call: status only
        self.assertEqual(self.win._status_var.get(), model.tr('sec_oc_err_no_call'))
        tab._call.set('md2saw-9')
        tab._add()
        self.assertTrue(self.wait(lambda: self.eng.cfg['own_call_guard']['known']))
        ent = self.eng.cfg['own_call_guard']['known'][0]
        self.assertEqual((ent['call'], ent['path'], ent['until']), ('MD2SAW-9', '', 0.0))

    def test_bad_call_shows_the_error(self):
        self._guard()
        tab = self._tab()
        tab._call.set('not a call')                             # no AX.25 call: refused by the admin
        tab._add()
        self.assertTrue(self.wait(lambda: self.win._status_var.get().startswith(
            model.tr('sec_err_cfg').split('{')[0])))
        self.assertEqual(self.eng.cfg['own_call_guard']['known'], [])

    def test_tab_does_not_scroll(self):
        """ 1280x720 and 1536x810, German and English, normal and 10 % wider fonts (DejaVu on Debian/Pi) """
        try:
            from gui.gui_classes import guiCL_fit as fit
        except ImportError:
            self.skipTest('guiCL_fit not in this base yet (feature/gui)')
        import tkinter.font as tkfont
        from gui.security.security_window import SecurityWindow
        oc = self._guard()
        for i in range(30):                                     # full lists
            oc.rx(frame(f'MD2SAW-{i % 16}', via=[f'MD{i % 9}DIG'], hbits=1), 3, 'KISSTCP')
        self.sec.admin.own_call_known('MD2SAW-1', 'p3|MD1DIG', 168, 'second digi', who='test')
        sizes = {}
        for name in fit.NAMED_FONTS:                            # put the font sizes back after the test
            try:
                font = tkfont.Font(root=self.root, name=name, exists=True)
            except self.tk.TclError:
                continue
            sizes[name] = font.cget('size')
        main = self.win
        try:
            self._fit_all(fit, tkfont, sizes, SecurityWindow)
        finally:
            for name, size in sizes.items():                    # the next tests see the normal fonts
                tkfont.Font(root=self.root, name=name, exists=True).configure(size=size)
            self.win = main
            self.groot.toplevel_manager.security_win = main

    def _fit_all(self, fit, tkfont, sizes, SecurityWindow):
        for lang in (0, 1):
            for factor in (1.0, 1.1):
                for name, size in sizes.items():
                    tkfont.Font(root=self.root, name=name, exists=True).configure(size=size)
                fit.scale_fonts(self.root, factor)
                with mock.patch('gui.security.model.POPT_CFG.get_guiCFG_language', return_value=lang):
                    win = self.win = SecurityWindow(self.groot, security=self.sec)     # wait() drives self.win
                    try:
                        win.show('owncalls')
                        tab = win.tabs['owncalls']
                        self.assertTrue(self.wait(lambda: len(tab._tree.tree.get_children('')) > 5))
                        top = win._window
                        for size in ('1280x720', '1536x810'):
                            top.geometry(size)
                            top.update()
                            self.assertEqual(fit.overflow(top), [], (lang, factor, size))
                    finally:
                        win.close()
                        self.wait(lambda: win.is_destroyed)


for _name in [n for n in dir(base.TestWindow) if n.startswith('test_')]:
    setattr(TestOwnCallsWindow, _name, None)


if __name__ == '__main__':
    unittest.main()
