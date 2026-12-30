import cli  # noqa: F401  (import order: avoids circular imports)
""" Side frame (user 22.12., KOORDINATION>GUI-96/-99): one flat row of tabs with short texts and the full name as
tooltip, only 'Post' with inner tabs (BBS, box mail), right click = pages shown; Global with quick switches in three groups (FWD on, DX mode, block / station /
sound and display). Tk part: xvfb-run -a. """
import os
import sys
import inspect
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace
from unittest import mock
from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused

from gui.guiMain.frames import side_global as sg
from gui.guiMain.frames import side_pages as sp


class TestPages(unittest.TestCase):
    def test_flat_row_every_page_a_short_text(self):
        self.assertEqual(set(sp.SHORT), set(sp.PAGES))
        self.assertEqual(sp.PAGES[0], 'kanal')
        self.assertEqual(sp.GROUPS, {'settings': ('kanal', 'global'), 'post': ('bbs', 'boxmail', 'aprs')})
        self.assertEqual(sp.main_row(), ['settings', 'connects', 'mh', 'tracer', 'routing', 'schema', 'monitor',
                                         'post', 'prp', 'plot', 'gpio'])
        self.assertEqual(sp.group_of('boxmail'), 'post')
        self.assertIsNone(sp.group_of('mh'))
        self.assertTrue(all(0 < len(t) <= 4 for t in sp.SHORT.values()), sp.SHORT)

    def test_codes_round_trip(self):
        for page in sp.PAGES:
            self.assertEqual(sp.page_of(sp.code_of(page)), page)

    def test_old_flat_index_is_read(self):
        self.assertEqual(sp.page_of(0), 'kanal')
        self.assertEqual(sp.page_of(3), 'monitor')
        self.assertEqual(sp.page_of(9), 'bbs')
        self.assertEqual(sp.page_of(11), 'boxmail')
        self.assertIsNone(sp.page_of(12))
        self.assertIsNone(sp.page_of(None))
        self.assertIsNone(sp.page_of(sp.CODE_BASE + 99))

    def test_hidden_pages_cleaned(self):
        self.assertEqual(sp.hidden_pages(['prp', 'kanal', 'nix', 'mh', 'prp']), ['mh', 'prp'])
        self.assertEqual(sp.hidden_pages(None), [])
        self.assertEqual(sp.hidden_pages(5), [])

    def test_shown_page_falls_back_to_kanal(self):
        self.assertEqual(sp.shown_page('bbs', ['prp']), 'bbs')
        self.assertEqual(sp.shown_page('prp', ['prp']), 'kanal')
        self.assertEqual(sp.shown_page(None, []), 'kanal')


def _themes(root) -> list:
    """ every theme of the fit rule this host has: the built-in ones and awdark/awlight from the awthemes folder of
    POPT_FUNK_AWTHEMES_DIR (fit_themes.ready; KOORDINATION>TESTWACHE-174: data/awthemes is not on the test hosts) """
    from tkinter import ttk
    return list(__import__('fit_themes').ready(ttk.Style(root)))


def side_row_in(root, width: int = 425):
    """ KOORDINATION>GUI-304: the side tab row as the side frame builds it (ScrollNotebook, all tabs on, factory)
        in a frame of width px -> (notebook, cuts of guiCL_fit.tab_cuts, tabs not reachable by paging) """
    from tkinter import ttk
    from gui.gui_classes import guiCL_fit as fit
    from gui.gui_classes.guiCL_scroll_notebook import ScrollNotebook
    ttk.Style(root).configure(sp.TAB_STYLE + '.Tab', padding=sp.TAB_PAD)
    holder = ttk.Frame(root, width=width, height=120)
    holder.pack_propagate(False)
    holder.pack()
    nb = ScrollNotebook(holder, style=sp.TAB_STYLE)
    for item in sp.main_row():
        nb.add(ttk.Frame(nb, width=1, height=1), text=sp.GROUP_SHORT.get(item) or sp.SHORT[item])
    nb.pack(fill='both', expand=True)
    for _ in range(3):
        root.update()
    cuts = fit.tab_cuts(root)
    lost = []
    for tab in nb.tabs():
        nb.select(tab)
        for _ in range(2):
            root.update()
        if tab not in nb.shown_tabs():
            lost.append(nb.tab(tab, 'text'))
    return holder, nb, cuts, lost


class TestTabRow(unittest.TestCase):
    """ all tabs on (factory) in the ~425 px of the side frame, every theme, also with +10 % fonts: nothing cut,
        every tab reachable (the row pages with ◀ ▶ when it is wider - KOORDINATION>GUI-304) """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')

    def tearDown(self):
        self.root.destroy()

    def _row_width(self) -> int:
        from tkinter import ttk
        ttk.Style(self.root).configure(sp.TAB_STYLE + '.Tab', padding=sp.TAB_PAD)
        nb = ttk.Notebook(self.root, style=sp.TAB_STYLE)
        for item in sp.main_row():
            nb.add(ttk.Frame(nb, width=1, height=1), text=sp.GROUP_SHORT.get(item) or sp.SHORT[item])
        nb.pack()
        self.root.update_idletasks()
        width = nb.winfo_reqwidth()
        nb.destroy()
        return width

    def test_fits_or_pages_in_425(self):
        from tkinter import font, ttk
        base = font.nametofont('TkDefaultFont')
        size = base.cget('size')
        bad, widths = {}, {}
        try:
            for theme in _themes(self.root):
                ttk.Style(self.root).theme_use(theme)
                for scale in (1.0, 1.1):
                    base.configure(size=int(round(size * scale)))
                    widths[f'{theme} x{scale}'] = self._row_width()
                    holder, _nb, cuts, lost = side_row_in(self.root)
                    if cuts or lost:
                        bad[f'{theme} x{scale}'] = (cuts, lost)
                    holder.destroy()
        finally:
            base.configure(size=size)
        self.assertEqual(bad, {}, widths)
        sys.stderr.write(f'\nFIT side tab row: widest {max(widths.values())} px of 425 (pages above), {widths}\n')

    def test_the_side_frame_builds_a_scroll_notebook(self):
        """ KOORDINATION>GUI-304: the measured row above is the one the side frame builds """
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        self.assertIn('self._tabControl = ScrollNotebook(', inspect.getsource(SideTabbedFrame.__init__))

    def test_tab_tip_names_the_tab(self):
        from tkinter import ttk
        from gui.gui_classes.guiCL_tooltip import TabTip
        nb = ttk.Notebook(self.root)
        pages = {}
        for page in ('kanal', 'mh'):
            pages[page] = ttk.Frame(nb, width=50, height=20)
            nb.add(pages[page], text=sp.SHORT[page])
        nb.pack()
        self.root.update()
        tip = TabTip(nb, lambda w: {v: k for k, v in pages.items()}.get(w, '').upper())
        tip._tab = nb.tabs()[1]
        self.assertEqual(tip.text, 'MH')
        tip._tab = None
        self.assertEqual(tip.text, '')


class TestShowHide(unittest.TestCase):
    """ right click on the tab row: tick = shown; 'kanal' stays; a hidden page shown goes to 'kanal';
        a saved page that is hidden falls back to 'kanal' """
    def setUp(self):
        from tkinter import ttk
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        side._tabControl = ttk.Notebook(self.root)
        side._pages, side._hidden, side._sub_nbs, side._getTabStr = {}, [], {}, lambda k: k
        for item in sp.main_row(sp.PAGES[:-1]):
            if item in sp.GROUPS:
                inner = side._add_group(side._tabControl, item)
                for page in sp.GROUPS[item]:
                    side._add_page(inner, page, ttk.Frame(inner))
            else:
                side._add_page(side._tabControl, item, ttk.Frame(side._tabControl))
        side._tabControl.pack()
        self.side = side

    def tearDown(self):
        self.root.destroy()

    def shown(self, nb=None):
        nb = nb or self.side._tabControl
        return [nb.tab(t, 'text') for t in nb.tabs() if nb.tab(t, 'state') != 'hidden']

    def test_hide_and_show_back_at_its_place(self):
        self.side.show_page('mh', False)
        self.assertNotIn(sp.SHORT['mh'], self.shown())
        self.assertEqual(self.side.hidden_pages(), ['mh'])
        self.side.show_page('mh', True)
        self.assertEqual(self.shown(), [sp.GROUP_SHORT.get(i) or sp.SHORT[i] for i in sp.main_row(sp.PAGES[:-1])])

    def test_status_bars_in_the_tab_menu(self):
        """ the bars moved from the Global tab to the right-click menu of the tab row (GUI-103) """
        bv = lambda: tk.BooleanVar(self.root)       # noqa: E731
        self.side._root_class = SimpleNamespace(setting_stat_bar_top=bv(), setting_stat_bar_bottom=bv(),
                                                setting_ax25_details=bv(), apply_status_bars=lambda: None,
                                                apply_ax25_details=lambda: None)
        menu = tk.Menu(self.root, tearoff=False)
        bars = self.side._add_bars_menu(menu)
        self.assertEqual([bars.entrycget(i, 'label') for i in range(bars.index('end') + 1)],
                         ['sbar_top', 'sbar_bottom', 'gtab_ax25d_switch'])
        self.assertEqual(menu.entrycget('end', 'label'), 'gtab_glb_bars')

    def test_aprs_alarm_off_while_shown(self):
        calls = []
        self.side._aprs_msgs = SimpleNamespace(tasker=lambda: False)
        alarm = {'on': True}
        self.side._root_class = SimpleNamespace(
            Alarm_Frame=SimpleNamespace(is_aprsMail_alarm=lambda: alarm['on']),
            reset_aprsMail_alarm=lambda: (calls.append(1), alarm.update(on=False)))
        self.side._update_aprs_msgs()
        self.side._update_aprs_msgs()
        self.assertEqual(calls, [1])

    def test_post_inner_tabs(self):
        self.assertTrue(self.side.select_page('boxmail'))
        self.assertEqual(self.side._page_now(), 'boxmail')
        self.side.show_page('bbs', False)
        self.assertEqual(self.shown(self.side._sub_nbs['post']), ['Box', 'APRS'])
        self.assertIn('Post', self.shown())
        self.side.show_page('boxmail', False)
        self.side.show_page('aprs', False)                      # no shown page left: the group goes too
        self.assertNotIn('Post', self.shown())
        self.assertEqual(self.side._page_now(), 'kanal')
        self.side.show_page('bbs', True)
        self.assertIn('Post', self.shown())
        self.assertTrue(self.side.select_page('bbs'))
        self.assertEqual(self.side._page_now(), 'bbs')

    def test_kanal_cannot_be_hidden(self):
        self.side.show_page('kanal', False)
        self.assertEqual(self.side.hidden_pages(), [])

    def test_hiding_the_page_shown_goes_to_kanal(self):
        self.side.select_page('bbs')
        self.side.show_page('bbs', False)
        self.assertEqual(self.side._page_now(), 'kanal')

    def test_saved_hidden_and_index(self):
        self.side.set_hidden_pages(['prp', 'kanal'])
        self.assertEqual(self.side.hidden_pages(), ['prp'])
        self.side.set_tab_index(sp.code_of('prp'))
        self.assertEqual(self.side._page_now(), 'kanal')
        self.side.set_tab_index(sp.code_of('routing'))
        self.assertEqual(self.side._page_now(), 'routing')
        self.assertEqual(self.side.get_tab_index(), sp.code_of('routing'))


class _Bbs:
    def __init__(self, on=True):
        self.on = on

    def is_fwd_enabled(self):
        return self.on

    def set_fwd_enabled(self, on):
        self.on = on


class TestCoreAccess(unittest.TestCase):
    def test_fwd(self):
        bbs = _Bbs(True)
        self.assertTrue(sg.fwd_state(bbs))
        self.assertTrue(sg.set_fwd(bbs, False))
        self.assertFalse(sg.fwd_state(bbs))

    def test_fwd_old_bbs_has_no_switch(self):
        self.assertIsNone(sg.fwd_state(SimpleNamespace()))
        self.assertIsNone(sg.fwd_state(None))
        self.assertFalse(sg.set_fwd(SimpleNamespace(), False))

    def test_dx(self):
        """ Fern-GUI S2: the snapshot dx_state, the commands dx.start / dx.stop; the result comes as job_done """
        client = _DxClient({'available': True, 'active': True, 'ports': [1]})
        root = SimpleNamespace(ui_client=client, ui_collector=SimpleNamespace(job_waiters={}))
        got = []
        self.assertEqual(sg.set_dx(root, True, lambda ok, err: got.append((ok, err))), 1)
        self.assertEqual(sg.set_dx(root, False, lambda ok, err: got.append((ok, err))), 2)
        self.assertEqual(client.calls, [('dx.start', {}), ('dx.stop', {})])
        from gui.guiMain.ui_events_tk import TkUiCollector
        TkUiCollector._ev_job_done(root.ui_collector, {'id': 1, 'ok': False, 'error': 'JobFailed: no radio port'})
        self.assertEqual(got, [(False, 'JobFailed: no radio port')])
        self.assertEqual(list(root.ui_collector.job_waiters), [2])
        self.assertTrue(sg.dx_active(sg.dx_of(root)))
        self.assertFalse(sg.dx_active(None))
        client.state = {'available': False, 'active': False}
        self.assertIsNone(sg.dx_of(root))                              # no DX mode: switch disabled
        self.assertIsNone(sg.dx_of(SimpleNamespace()))                 # no client
        client.refuse = True
        self.assertEqual(sg.set_dx(root, True, lambda ok, err: got.append('never')), 0)


class _DxClient(UiClient):
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self, state):
        self.state, self.calls, self.refuse, self.version = state, [], False, 0

    def snapshot_version(self, name):
        self.version += 1
        return self.version

    def query(self, name, /, **args):
        if name == 'sched.next':
            return None                 # the planner switch of the tab asks too: no answer (switch disabled)
        assert name == 'dx_state', name
        return dict(self.state)

    def call(self, name, /, **args):
        if self.refuse:
            raise CommandRefused(f'{name}: refused')
        self.calls.append((name, args))
        return len(self.calls)


class TestGlobalTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        r = self.root
        self.blocked = []
        self.bbs = _Bbs(True)
        self.frozen = []
        bv = lambda v=False: tk.BooleanVar(r, value=v)      # noqa: E731
        self.main = SimpleNamespace(
            setting_bake=bv(), setting_tracer=bv(), setting_auto_tracer=bv(), setting_dx_alarm=bv(True),
            setting_rx_echo=bv(), setting_sound=bv(True), setting_noty_bell=bv(), setting_sprech=bv(),
            setting_sprech_gtts=bv(), setting_stat_bar_top=bv(True), setting_stat_bar_bottom=bv(True),
            setting_ax25_details=bv(True),
            get_tracer=lambda: False, set_dx_alarm=lambda: None, set_noty_bell_active=lambda: None,
            set_google_voice=lambda: None, apply_status_bars=lambda: None, apply_ax25_details=lambda: None,
            set_incoming_mode=self.blocked.append,
            setting_mon_freeze=bv(), mon_freeze=None, set_mon_frozen=self.frozen.append,
            get_PH_mainGUI=lambda: SimpleNamespace(
                port_manager=SimpleNamespace(get_glb_port_blocking=lambda: self.blocked[-1] if self.blocked else 0)),
        )
        noop = lambda *a: None      # noqa: E731
        self.side = SimpleNamespace(_getTabStr=lambda k: k, _get_bbs=lambda: self.bbs, _chk_beacon=noop,
                                    _chk_tracer=noop, _chk_auto_tracer=noop, _set_rx_echo=noop, _chk_sound=noop,
                                    _chk_sprech_on=noop)
        self.parent = tk.Frame(r, width=425, height=150)
        self.parent.pack()
        # R43: the block switch reads the stored incoming mode of the security center - here the last one set
        patcher = mock.patch.object(sg.incoming_mode, 'current_mode',
                                    lambda _owner=None: self.blocked[-1] if self.blocked else 'allow')
        patcher.start()
        self.addCleanup(patcher.stop)
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab = sg.GlobalTab(self.parent, self.side, self.main)

    def tearDown(self):
        self.root.destroy()

    def test_three_groups_side_by_side_four_rows_at_most(self):
        """ user 22.12. (GUI-103): the four service switches share the three groups (a fourth group did not fit);
            the bars left the tab. User 23.12.: RX echo (global) back here in Station (GUI-128), the monitor pause
            went to Monitor > Display (GUI-129) """
        groups = self.tab.frame.grid_slaves(row=0)
        self.assertEqual(len(groups), 3)
        for group in groups:
            self.assertLessEqual(len(group.pack_slaves()), 4)
        texts = [w.cget('text') for g in groups for row in g.pack_slaves() for w in row.winfo_children()
                 if isinstance(w, ttk.Checkbutton)]
        self.assertIn('RX-Echo', texts)
        self.assertNotIn('gtab_glb_monp', texts)
        for key in ('gtab_glb_sched', 'gtab_glb_rlock', 'Auto', 'Bell'):
            self.assertIn(key, texts)
        # AutoRoute left the tab (user 23.12., GUI-130/134): Routing > Configuration > Autorouting
        self.assertNotIn('gtab_glb_route', texts)
        self.assertNotIn('route', sg.SERVICES)
        self.assertFalse(hasattr(self.tab, 'bars_menu'))
        self.assertFalse(hasattr(self.tab, 'mon_box'))

    def test_rx_echo_switch_is_global(self):
        calls = []
        self.side._set_rx_echo = lambda *a: calls.append(self.main.setting_rx_echo.get())
        with mock.patch.object(sg, 'dx_of', return_value=None):
            tab = sg.GlobalTab(tk.Frame(self.root), self.side, self.main)
        self.assertEqual(str(tab.rx_echo_box.cget('variable')), str(self.main.setting_rx_echo))
        tab.rx_echo_box.invoke()
        self.assertEqual(calls, [True])

    def _sched(self, snap, sent=7):
        """ the snapshot sched.next and the command sched.pause_all of the fake core (CORE-103) """
        calls = []

        def call_then(_root, name, done, **kw):
            calls.append((name, kw, done))
            return sent
        p1 = mock.patch.object(sg, 'snapshot', lambda _root, name: snap if name == 'sched.next' else None)
        p2 = mock.patch.object(sg, 'core_call_then', call_then)
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        return calls

    def test_planner_pause_over_sched_names(self):
        """ S2 (KOORDINATION>GUI-182): paused from the snapshot sched.next, the switch sends sched.pause_all;
            the switch keeps its place until the core answered, a refused command is reported """
        snap = {'available': True, 'paused': False}
        calls = self._sched(snap)
        reports = []
        self.tab._report = reports.append
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab.sync()
            self.assertNotIn('disabled', self.tab.svc_boxes['sched'].state())
            self.tab.svc_vars['sched'].set(True)
            self.tab._on_service('sched')
            self.assertEqual([(c[0], c[1]) for c in calls], [('sched.pause_all', {'on': True})])
            self.tab.sync()                                 # no answer yet: the switch stays on
            self.assertTrue(self.tab.svc_vars['sched'].get())
            calls[0][2](True, '')
            snap['paused'] = True
            self.tab.sync()
        self.assertTrue(self.tab.svc_vars['sched'].get())
        self.assertEqual(self.tab.svc_boxes['sched'].cget('style'), sg.ALERT_STYLE)        # brake on: red
        self.assertEqual(reports, [])
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab.svc_vars['sched'].set(False)
            self.tab._on_service('sched')
            calls[-1][2](False, 'sched_pause_refused: remote_forbidden')
        self.assertEqual(calls[-1][1], {'on': False})
        self.assertEqual(reports, ['gtab_glb_svc_failed'])     # the fake tr has no placeholders
        self.assertTrue(self.tab.svc_vars['sched'].get())   # back to the core's state

    def test_planner_pause_refused_at_once(self):
        self._sched({'available': True, 'paused': False}, sent=0)
        self.assertEqual(sg.set_service(self.main, 'sched', True), 'refused')

    def test_planner_missing_disables_the_switch(self):
        self._sched({'available': False})
        self.assertIsNone(sg.service_state(self.main, 'sched'))     # no planner in the core
        self.assertEqual(sg.set_service(self.main, 'sched', True), 'n/a')

    def test_planner_without_answer_disables_the_switch(self):
        self.assertIsNone(sg.service_state(self.main, 'sched'))     # the fake window has no UI client
        self.assertIn('disabled', self.tab.svc_boxes['sched'].state())

    def test_no_planner_of_the_core_itself(self):
        src = inspect.getsource(sg)
        for door in ('get_scheduled_tasker', 'get_planner', 'get_PH_mainGUI'):
            self.assertNotIn(door, src)

    def test_autoroute_api_is_in_the_engine(self):
        """ gap rule: the side frame switch is gone (GUI-134); the main switch stays reachable - the engine API and
            the switch in Routing > Configuration > Autorouting (DEV-NetRom NETROM-97) """
        import inspect
        from core.routing import engine as eng_mod
        cls = [c for _n, c in inspect.getmembers(eng_mod, inspect.isclass) if hasattr(c, 'set_autoroute')]
        self.assertTrue(cls)
        self.assertTrue(callable(getattr(cls[0], 'autoroute_on', None)))
        self.assertIn('by', inspect.signature(cls[0].set_autoroute).parameters)
        from gui.routing import param_tips, tab_config
        self.assertIn('enabled', param_tips.AUTO_SWITCHES)
        self.assertIn("rt_auto_enabled", inspect.getsource(tab_config))

    def test_remote_lock_over_the_facade(self):
        """ R62b (DEV-Security): state from the snapshot security.icon 'remote_lock', the switch sends the command
        security.remote_lock_set (the core stores and audits it, by='gui'); applied but not stored is an error """
        lock = {'locked': False, 'by': '', 'since': 0, 'error': ''}
        sent, answers, got = [], [], []
        snap0 = sg.snapshot

        def snap(root, name):
            return {'remote_lock': dict(lock)} if name == 'security.icon' else snap0(root, name)

        def call(_root, name, done, **args):
            sent.append((name, args))
            answers.append(done)
            return 7
        with mock.patch.object(sg, 'snapshot', snap), mock.patch.object(sg, 'core_call_result', call):
            self.assertIs(sg.service_state(self.main, 'rlock'), False)
            self.assertEqual(sg.set_service(self.main, 'rlock', True, done=lambda ok, e: got.append((ok, e))), '')
            self.assertEqual(sent, [('security.remote_lock_set', {'on': True})])
            answers[-1](True, '', {'ok': True, 'stored': True, 'error': ''})
            self.assertEqual(got, [(True, '')])
            sg.set_service(self.main, 'rlock', True, done=lambda ok, e: got.append((ok, e)))
            answers[-1](True, '', {'ok': True, 'stored': False, 'error': 'not saved (OSError)'})
            self.assertEqual(got[-1], (False, 'not saved (OSError)'))
            sg.set_service(self.main, 'rlock', True, done=lambda ok, e: got.append((ok, e)))
            answers[-1](False, 'role too low')
            self.assertEqual(got[-1], (False, 'role too low'))
            lock.update(locked=True, by='gui', since=1.0e9)
            self.assertIn('gtab_glb_rlock_since', self.tab._svc_tip('rlock', 'gtab_glb_rlock_tip'))
            reported = []
            self.main.sysMsg_to_monitor = reported.append
            self.tab.svc_vars['rlock'].set(True)
            with mock.patch.object(sg, 'dx_of', return_value=None):
                self.tab._on_service('rlock')
                answers[-1](True, '', {'ok': False, 'stored': False, 'error': 'refused'})
            self.assertEqual(reported, ['gtab_glb_svc_failed'])
        with mock.patch.object(sg, 'snapshot', lambda _root, _name: None):
            self.assertIsNone(sg.service_state(self.main, 'rlock'))        # no answer: no switch, nothing sent
            self.assertEqual(sg.set_service(self.main, 'rlock', True), 'n/a')
        lock.update(error='not saved (OSError)')
        with mock.patch.object(sg, 'snapshot', snap):
            self.assertIn('gtab_glb_rlock_err', self.tab._svc_tip('rlock', 'gtab_glb_rlock_tip'))

    def test_block_switch_disabled_when_the_mode_is_unknown(self):
        """ R62b: the core does not tell the incoming mode - the switch shows neither open nor closed """
        with mock.patch.object(sg.incoming_mode, 'current_mode', lambda _owner=None: sg.incoming_mode.MODE_UNKNOWN):
            self.assertIsNone(sg.block_state(self.main))
            before = self.tab.block_var.get()
            self.tab.sync()
            self.assertTrue(self.tab.block_box.instate(['disabled', 'alternate']))   # neither open nor closed
            self.assertEqual(self.tab.block_var.get(), before)
        self.tab.sync()
        self.assertFalse(self.tab.block_box.instate(['disabled']))
        self.assertFalse(self.tab.block_box.instate(['alternate']))

    def test_fwd_switch(self):
        self.assertTrue(self.tab.fwd_var.get())
        self.tab.fwd_var.set(False)
        self.tab._on_fwd()
        self.assertFalse(self.bbs.on)

    def test_fwd_disabled_without_bbs_api(self):
        self.side._get_bbs = lambda: SimpleNamespace()
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab.sync()
        self.assertIn('disabled', self.tab.fwd_box.state())

    def test_sync_follows_the_core(self):
        self.bbs.on = False
        self.blocked.append('reject')
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab.sync()
        self.assertFalse(self.tab.fwd_var.get())
        self.assertTrue(self.tab.block_var.get())
        self.assertIn('disabled', self.tab.dx_box.state())      # no DX mode core

    def test_block_switch(self):
        self.tab.block_var.set(True)
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab._on_block()
        self.assertEqual(self.blocked, ['reject'])          # R43: through the security center, not the ports
        self.tab.block_var.set(False)
        with mock.patch.object(sg, 'dx_of', return_value=None):
            self.tab._on_block()
        self.assertEqual(self.blocked[-1], 'allow')

    def test_dx_start_failure_opens_the_window(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        opened = []
        self.main.toplevel_manager = SimpleNamespace(open_window=opened.append)
        self.main.ui_client = _DxClient({'available': True, 'active': False, 'ports': []})
        self.main.ui_collector = SimpleNamespace(job_waiters={})
        self.tab.dx_var.set(True)
        self.tab._on_dx()
        self.tab.sync()                                                 # tasker before the core ran it
        self.assertTrue(self.tab.dx_var.get())                          # the switch waits for the answer
        self.assertEqual(opened, [])
        TkUiCollector._ev_job_done(self.main.ui_collector, {'id': 1, 'ok': False, 'error': 'JobFailed: x'})
        self.assertEqual(opened, ['dx_mode'])
        self.assertFalse(self.tab.dx_var.get())

    def test_dx_start_done_switch_follows_the_core(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        client = self.main.ui_client = _DxClient({'available': True, 'active': False, 'ports': []})
        self.main.ui_collector = SimpleNamespace(job_waiters={})
        self.tab.dx_var.set(True)
        self.tab._on_dx()
        TkUiCollector._ev_job_done(self.main.ui_collector, {'id': 1, 'ok': True, 'error': ''})
        self.tab.sync()                                                 # snapshot not built again yet: stays
        self.assertTrue(self.tab.dx_var.get())
        client.state = {'available': True, 'active': True, 'ports': [1]}
        self.tab._dx_wait = 0.0
        self.tab.sync()
        self.assertTrue(self.tab.dx_var.get())
        client.state = {'available': True, 'active': False, 'ports': []}       # stopped elsewhere (CLI, rule)
        self.tab.sync()
        self.assertFalse(self.tab.dx_var.get())

    def test_fits_in_every_language(self):
        """ ~130 px high, ~425 px wide at 1280x720: no group may be cut, in no language, no theme, +10 % fonts """
        from tkinter import font
        from fnc.str_fnc import get_strTab
        self.root.deiconify()
        bad = {}
        fonts = [font.nametofont(n) for n in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont')]
        sizes = [f.cget('size') for f in fonts]
        for theme in _themes(self.root):
            ttk.Style(self.root).theme_use(theme)
            for scale in (1.0, 1.1):
                for f, size in zip(fonts, sizes):
                    f.configure(size=int(round(size * scale)))
                for lang in range(11):
                    self.side._getTabStr = lambda k, lang=lang: get_strTab(k, lang)
                    frame = tk.Frame(self.root)
                    with mock.patch.object(sg, 'dx_of', return_value=None):
                        tab = sg.GlobalTab(frame, self.side, self.main)
                    self.root.update()
                    w, h = tab.frame.winfo_reqwidth(), tab.frame.winfo_reqheight()
                    if w > 425 or h > 130:
                        bad[f'{theme} x{scale} lang {lang}'] = (w, h)
                    frame.destroy()
            for f, size in zip(fonts, sizes):
                f.configure(size=size)
        if bad:
            self.fail(repr(bad))


class TestSideFrameUsesIt(unittest.TestCase):
    def test_source(self):
        from gui.guiMain.frames import guiMain_TabbedSideFrame as m
        src = inspect.getsource(m)
        self.assertIn('GlobalTab(tab4_settings, self, self._root_class)', src)
        self.assertNotIn('ttk.Notebook(self._tabControl)', src)        # no inner notebooks (user 22.12.)
        self.assertIn('bind_menu(nb, self._tab_menu)', src)                   # GUI-2-166: the right button per Tk
        self.assertNotIn('.place(x=10, y=', src[src.index('# Global: quick switches'):src.index('# CH ECHO')])


if __name__ == '__main__':
    unittest.main()
