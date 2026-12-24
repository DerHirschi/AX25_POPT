import cli  # noqa: F401  (import order: avoids circular imports)
"""NETROM-119 (R50, user wish): tab Check, a filter of the list of ways (all / without ok / locked only, kept over
restarts) and a lock log of every automatic and manual start and end of a lock (route check, sysop, flap damping,
AXIP address lock) in memory, in data/routing/locks_YYYY-MM.jsonl and as ROUTING CHECK LOCKLOG [n].
Counter-checks: suspect / ok by ok_count is no lock event, the config locks at start are not logged, history off
writes no file, no address in an AXIP entry. Addresses: RFC 5737; calls are free inventions."""
import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing import lock_log
from core.routing.config import getNew_check_cfg
from core.routing.flap_damp import FlapDamp
from core.routing.history import RoutingHistory, month_key
from core.routing.routing_db import RoutingDB
from core.routing.route_check import _Fail
from tests import test_routing_sim as rsim
from tests.test_routing_sim import RoutingSimBase

KEY = ('CCC', 'BBB')


def entries(db, **match):
    return [e for e in reversed(db.lock_log.entries()) if all(e.get(k) == v for k, v in match.items())]


class TestRouteCheckEntries(RoutingSimBase):

    def setUp(self):
        super().setUp()
        self.cfg = getNew_check_cfg()
        self.cfg.update(on_demand=False, effect=True)
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk, self.db = self.a.check, self.a.db

    def _dead(self, num=3):
        for _ in range(num):
            self.chk.observe('CCC', 'BBB', False, 'nrr', 'loop', active=True)
        return self.chk.pairs[KEY]

    def test_dead_in_a_row_locked(self):
        self.assertEqual(self._dead().state, 'dead')
        (entry,) = entries(self.db, s='check')
        self.assertEqual((entry['d'], entry['l'], entry['o'], entry['n'], entry['w'], entry['a']),
                         ('CCC', 'BBB', 'suspect', 'locked', 'fails_row', {'n': 3}))
        self.assertIn('3 automatic checks failed in a row', lock_log.why_text(entry))

    def test_effect_off_shows_dead(self):
        self.cfg.update(effect=False)
        self.chk.configure(self.cfg)
        self._dead()
        self.assertEqual(entries(self.db, s='check')[-1]['n'], 'dead')

    def test_lock_over_and_probation(self):
        state = self._dead()
        state.since -= state.lock + 1
        with mock.patch.object(self.chk, 'has_alternative', return_value=True):
            self.chk.tick()
        self.assertEqual(state.state, 'probation')
        last = entries(self.db, s='check')[-1]
        self.assertEqual((last['o'], last['n'], last['w']), ('dead', 'probation', 'lock_over'))
        state.step_since -= 3600
        for _ in range(3):
            state.step_since -= 3600
            self.chk.tick()
        self.assertEqual(state.state, 'ok')
        self.assertEqual(entries(self.db, s='check')[-1]['w'], 'probation_passed')

    def test_suspicion_expired(self):
        self.chk.observe('CCC', 'BBB', False, 'l4')
        state = self.chk.pairs[KEY]
        state.since -= 31 * 60
        state.fails = type(state.fails)(_Fail(f[0] - 31 * 60, f[1]) for f in state.fails)
        self.chk.tick()
        last = entries(self.db, s='check')[-1]
        self.assertEqual((last['o'], last['n'], last['w'], last['a']), ('suspect', 'ok', 'expired', {'w': 30}))

    def test_counter_check_suspect_and_ok_count_are_no_lock_events(self):
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.assertEqual(self.chk.pairs[KEY].state, 'suspect')
        self.chk.observe('CCC', 'BBB', True, 'nrr', active=True)
        self.chk.observe('CCC', 'BBB', True, 'l4')
        self.assertEqual(entries(self.db), [])

    def test_sysop_lock_and_release(self):
        self.chk.configure(dict(self.cfg, blocked=[['CCC', 'BBB']]))
        self.chk.configure(dict(self.cfg, blocked=[]))
        got = [(e['s'], e['o'], e['n'], e['w']) for e in entries(self.db)]
        self.assertEqual(got, [('manual', 'free', 'locked', 'sysop'), ('manual', 'locked', 'free', 'sysop')])

    def test_sysop_release_while_auto_lock_stays(self):
        """Testwache R50 note: the sysop frees a way the check also locked: the log says 'locked', not 'free'"""
        self.chk.configure(dict(self.cfg, blocked=[['CCC', 'BBB']]))
        self._dead()
        self.chk.configure(dict(self.cfg, blocked=[]))
        self.assertEqual(entries(self.db, s='manual')[-1]['n'], 'locked')

    def test_sysop_releases_sorted(self):
        ways = [['FFF', 'BBB'], ['DDD', 'BBB'], ['EEE', 'BBB']]
        self.chk.configure(dict(self.cfg, blocked=ways))
        self.chk.configure(dict(self.cfg, blocked=[]))
        freed = [e['d'] for e in entries(self.db, s='manual') if e['n'] == 'free']
        self.assertEqual(freed, ['DDD', 'EEE', 'FFF'])

    def test_counter_check_config_locks_at_start_not_logged(self):
        chk = type(self.chk)(self.a)
        chk.configure(dict(self.cfg, blocked=[['CCC', 'BBB']]))
        self.assertEqual(entries(self.db, s='manual'), [])

    def test_snapshot_newest_first(self):
        self._dead()
        self.chk.configure(dict(self.cfg, blocked=[['DDD', 'BBB']]))
        log = self.chk.snapshot()['locklog']
        self.assertEqual([e['s'] for e in log], ['manual', 'check'])

    def test_foreign_db_without_log_lock(self):
        lock_log.record(SimpleNamespace(), 'check', 'CCC', 'BBB', 'ok', 'dead', 'hard')    # no error


class TestFlapEntries(unittest.TestCase):

    def test_start_more_end(self):
        db = RoutingDB()
        flap = FlapDamp(SimpleNamespace(db=db))
        flap.configure(dict(on=True))
        peer = SimpleNamespace(call='MD2ABC', port_id=1, soll_typ=None, internal=False, cfg_quality=0)
        now = 1000.0
        for _ in range(4):
            flap.link_down(peer, now)
            flap.link_up(peer, now + 10)
            now += 60
        flap.configure(dict(on=False))
        got = [(e['s'], e['l'], e['p'], e['o'], e['n'], e['w']) for e in entries(db)]
        self.assertEqual(got, [('flap', 'MD2ABC', '1', 'ok', 'x4', 'flaps'),
                               ('flap', 'MD2ABC', '1', 'x4', 'x8', 'flap_more'),
                               ('flap', 'MD2ABC', '1', 'x8', 'ok', 'flap_off')])
        self.assertEqual(entries(db)[0]['a'], {'n': 3, 'w': 30})


class TestAxipEntries(unittest.TestCase):
    ADDR = ('192.0.2.10', 10093)

    def test_lock_and_sysop_release_without_address(self):
        eng = rsim.make_engine('MD1NOD', 'NODEA', [('MD2AAA', rsim.INP), ('MD3BBB', rsim.INP)])
        for peer in eng.db.peers:
            peer.auto = True                    # the lock acts on auto links
        share = eng.axip_share
        share.configure(dict(lock=True))
        t0 = time.time()
        share.broadcast('MD2AAA', 0, self.ADDR, t0)
        share.broadcast('MD3BBB', 0, self.ADDR, t0 + 1)
        for i in range(3):
            share.anomaly('MD2AAA' if i % 2 else 'MD3BBB', 0, 'foreign_l3' if i == 2 else 'l3rtt_timeout', t0 + 10 + i)
        share.unlock('MD2AAA', by='MD1XYZ')
        got = [(e['s'], e['l'], e['p'], e['o'], e['n'], e['w']) for e in entries(eng.db)]
        self.assertEqual(got, [('axip', 'MD2AAA, MD3BBB', '0', 'free', 'locked', 'axip_lock'),
                               ('axip', 'MD2AAA, MD3BBB', '0', 'locked', 'free', 'sysop')])
        self.assertNotIn('192.0.2.10', json.dumps(eng.db.lock_log.entries()))


class TestFile(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'routing')

    def _hist(self, enabled=True):
        hist = RoutingHistory(self.path, enabled=enabled)
        hist.start()
        return hist

    def test_written_and_loaded_after_restart(self):
        now = time.time()
        hist = self._hist()
        for i in range(5):
            hist.on_lock(lock_log.make_entry('check', 'CCC', 'BBB', 'suspect', 'dead', 'hard', now=now + i))
        hist.stop()
        name = os.path.join(self.path, f'locks_{month_key(now)}.jsonl')
        with open(name, encoding='utf-8') as file:
            self.assertEqual(len(file.read().splitlines()), 5)
        loaded = RoutingHistory(self.path).load_locks(3)
        self.assertEqual([e['t'] for e in loaded], [round(now + i, 1) for i in (2, 3, 4)])

    def test_last_month_loaded(self):
        now = time.time()
        last = now - time.localtime(now).tm_mday * 86400
        os.makedirs(self.path)
        with open(os.path.join(self.path, f'locks_{month_key(last)}.jsonl'), 'w', encoding='utf-8') as file:
            file.write(json.dumps(lock_log.make_entry('axip', '', 'MD2AAA', 'free', 'locked', 'axip_lock',
                                                      now=last)) + '\nbroken line\n')
        loaded = RoutingHistory(self.path).load_locks(500, now=now)
        self.assertEqual([e['s'] for e in loaded], ['axip'])

    def test_month_limit(self):
        hist = RoutingHistory(self.path)
        with mock.patch('core.routing.history.LOCK_MONTH_MAX', 3), mock.patch.object(hist, '_put') as put:
            for _ in range(5):
                hist.on_lock(lock_log.make_entry('check', 'CCC', 'BBB', 'ok', 'dead', 'hard'))
        self.assertEqual(put.call_count, 3)
        self.assertEqual(hist.locks_over, 2)

    def test_counter_check_history_off_writes_nothing(self):
        hist = RoutingHistory(self.path, enabled=False)
        with mock.patch.object(hist, '_put') as put:
            hist.on_lock(lock_log.make_entry('check', 'CCC', 'BBB', 'ok', 'dead', 'hard'))
        put.assert_not_called()

    def test_ring_bounded(self):
        db = RoutingDB()
        for i in range(lock_log.RING + 20):
            db.log_lock(lock_log.make_entry('check', f'D{i}', 'BBB', 'ok', 'dead', 'hard'))
        self.assertEqual(len(db.lock_log.entries()), lock_log.RING)
        self.assertEqual(db.lock_log.entries(1)[0]['d'], f'D{lock_log.RING + 19}')


class TestCli(RoutingSimBase):

    def test_show_lock_log(self):
        from core.routing.cli_view import show_lock_log
        self.assertIn('no entries', show_lock_log([]))
        entry = lock_log.make_entry('check', 'CCC', 'BBB', 'suspect', 'locked', 'fails_row', 'x', n=3)
        text = show_lock_log([entry])
        self.assertIn('CCC', text)
        self.assertIn('suspect->locked', text)
        self.assertIn('3 automatic checks failed in a row', text)

    def test_command(self):
        from cli.cli_commands.cli_cmd_routing import CliCmdRouting
        self.a.db.log_lock(lock_log.make_entry('flap', '', 'MD2ABC', 'ok', 'x4', 'flaps', port=1, n=3, w=30))
        cmd = CliCmdRouting.__new__(CliCmdRouting)
        cmd._is_sysop = lambda: False
        text = cmd._check(self.a, 'CHECK', ['locklog', '5'])
        self.assertIn('MD2ABC p1', text)
        self.assertIn('3 flaps within 30 min', text)
        self.assertIn('Syntax', cmd._check(self.a, 'CHECK', ['locklog', '0']))
        self.assertIn('Syntax', cmd._check(self.a, 'CHECK', ['locklog', 'x']))

    def test_help(self):
        for lang in ('de', 'en'):
            with open(os.path.join('data', 'help', lang, 'routing.txt'), encoding='utf-8') as file:
                self.assertIn('ROUTING CHECK LOCKLOG', file.read())


class TestGuiModel(unittest.TestCase):

    def test_filter(self):
        from gui.routing.check_model import pair_shown, norm_filter
        rows = [dict(state='ok'), dict(state='suspect'), dict(state='dead', blocked=True),
                dict(state='probation'), dict(state='ok', manual=True), dict(state='dead', blocked=False)]
        self.assertEqual([pair_shown(r, 'all') for r in rows], [True] * 6)
        self.assertEqual([pair_shown(r, 'no_ok') for r in rows], [False, True, True, True, True, True])
        self.assertEqual([pair_shown(r, 'locked') for r in rows], [False, False, True, True, True, True])
        self.assertEqual((norm_filter(None), norm_filter('bad'), norm_filter('all')), ('no_ok', 'no_ok', 'all'))

    def test_default_in_gui_cfg(self):
        from cfg.default_config import getNew_maniGUI_parm
        self.assertEqual(getNew_maniGUI_parm()['gui_rt_check_filter'], 'no_ok')

    def test_strings_eleven_languages(self):
        from cfg.string_tab import STR_TABLE
        keys = ['rt_check_view_history', 'rt_check_filter_all', 'rt_check_filter_no_ok', 'rt_check_filter_locked', 'rt_check_view_locks',
                'rt_check_locklog_empty'] + [f'rt_lockwhy_{k}' for k in lock_log.WHY if k != 'other']
        for key in keys:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            needed = {p for p in ('{n}', '{w}') if p in texts[1]}
            for text in texts:
                self.assertTrue(text.strip(), key)
                self.assertEqual({p for p in ('{n}', '{w}') if p in text}, needed, (key, text))

    def test_lock_line_localised(self):
        from cfg.string_tab import STR_TABLE
        from gui.routing.check_model import lock_line
        entry = lock_log.make_entry('check', 'CCC', 'BBB', 'suspect', 'locked', 'fails_row', 'x', n=3)
        self.assertIn('3 automatische Prüfungen in Folge', lock_line(lambda k: STR_TABLE[k][0], entry))
        unknown = dict(entry, w='from_a_newer_core', x='new reason')
        self.assertIn('new reason', lock_line(lambda k: STR_TABLE.get(k, (k,))[0], unknown))


class TestGui(unittest.TestCase):
    """xvfb: filter, switch history / lock log, fit at 1280x720 and 1536x810 in 11 languages, +10 % fonts"""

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

    SNAP = dict(check=dict(cfg={}, sent={}, pairs=[
        dict(dest='CCC', nbr='BBB', state='ok', events=[], fails=0, since=0, last_check=0),
        dict(dest='DDD', nbr='BBB', state='dead', blocked=True, events=[], fails=3, since=0, last_check=0, lock=60),
        dict(dest='EEE', nbr='BBB', state='suspect', events=[], fails=1, since=0, last_check=0)],
        locklog=[lock_log.make_entry('check', 'DDD', 'BBB', 'suspect', 'locked', 'fails_row', 'x', n=3),
                 lock_log.make_entry('flap', '', 'MD2ABC', 'ok', 'x4', 'flaps', port=1, n=3, w=30)]))

    def _tab(self, width=1280, height=720, lang=0, filter_value=None):
        import tkinter as tk
        from tkinter import ttk
        from gui.routing.tab_check import CheckTab
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        areas = ttk.Notebook(top)
        areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        sub = ttk.Notebook(areas)
        areas.add(sub, text='Area')
        with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=lang), \
                mock.patch('gui.routing.tab_check.POPT_CFG.get_guiPARM_main_param_by_key', return_value=filter_value):
            tab = CheckTab(sub, mock.MagicMock())
        sub.add(tab, text='Tab')
        for _ in range(3):
            top.update()
        return top, tab

    def test_filter_and_memory(self):
        top, tab = self._tab()
        try:
            with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=1):
                tab.update_snapshot(self.SNAP)
                self.assertEqual(set(tab.pairs.tree.get_children()), {'DDD|BBB', 'EEE|BBB'})    # default without ok
                self.assertIn('2/3', tab._ways_label.cget('text'))
                with mock.patch('gui.routing.tab_check.gui_cfg_merge') as save:
                    tab._filter_box.current(2)
                    tab._filter_changed()
                save.assert_called_once_with(mock.ANY, 'gui_main_parm', {'gui_rt_check_filter': 'locked'})
                self.assertEqual(set(tab.pairs.tree.get_children()), {'DDD|BBB'})
                tab._filter_box.current(0)
                with mock.patch('gui.routing.tab_check.gui_cfg_merge'):
                    tab._filter_changed()
                self.assertEqual(len(tab.pairs.tree.get_children()), 3)
        finally:
            top.destroy()
        top, tab = self._tab(filter_value='all')
        try:
            self.assertEqual(tab._filter, 'all')
        finally:
            top.destroy()

    def test_lock_log_view(self):
        top, tab = self._tab()
        try:
            with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=0):
                tab.update_snapshot(self.SNAP)
                tab._view.set('locks')
                tab._show_detail(None)
                text = tab._detail.get('1.0', 'end')
                self.assertIn('3 automatische Prüfungen in Folge gescheitert', text)
                self.assertIn('3 Flaps in 30 min', text)
                tab._show_detail(('DDD', 'BBB'))
                text = tab._detail.get('1.0', 'end')
                self.assertNotIn('MD2ABC', text)
                tab._show_detail(('XXX', 'BBB'))
                self.assertIn('Noch keine Sperren', tab._detail.get('1.0', 'end'))
                tab._view.set('history')
                tab._show_detail(None)
                self.assertNotIn('Flaps', tab._detail.get('1.0', 'end'))
        finally:
            top.destroy()

    def _misfits(self):
        """every theme (GUI-2: classic / alt draw radio buttons in a frame title higher), language and size"""
        from tkinter import ttk
        from tests.settings_fit_base import THEMES
        style = ttk.Style(self.root)
        old = style.theme_use()
        out = []
        try:
            for theme in [t for t in THEMES + ('awdark', 'awlight') if t in style.theme_names()]:
                style.theme_use(theme)
                out += [(theme,) + row for row in self._misfits_theme()]
        finally:
            style.theme_use(old)
        return out

    def _misfits_theme(self):
        out = []
        for lang in range(11):
            for width, height in ((1280, 720), (1536, 810)):
                top, tab = self._tab(width, height, lang)
                try:
                    bar = tab._ways_label.master
                    if bar.winfo_reqwidth() > bar.winfo_width():
                        out.append((lang, width, 'ways bar', bar.winfo_reqwidth(), bar.winfo_width()))
                    for child in bar.winfo_children():          # label, filter, buttons: full width each
                        if child.winfo_width() < child.winfo_reqwidth():
                            out.append((lang, width, 'bar item', str(child), child.winfo_width()))
                    head = tab._detail.master.cget('labelwidget')
                    head = tab.nametowidget(head)
                    frame = tab._detail.master
                    if head.winfo_reqwidth() > frame.winfo_width():
                        out.append((lang, width, 'switch', head.winfo_reqwidth(), frame.winfo_width()))
                    for button in head.winfo_children():        # each radio button gets its full width
                        if button.winfo_width() < button.winfo_reqwidth():
                            out.append((lang, width, 'radio', button.cget('text'), button.winfo_width()))
                    if tab._ways_part.winfo_height() < tab.MIN_WAYS:
                        out.append((lang, width, 'ways height', tab._ways_part.winfo_height()))
                    band = tab.winfo_children()[0]
                    if band.winfo_reqwidth() > tab.winfo_width():
                        out.append((lang, width, 'band', band.winfo_reqwidth(), tab.winfo_width()))
                finally:
                    top.destroy()
        return out

    def test_fits(self):
        self.assertEqual(self._misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self._misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
