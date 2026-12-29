"""
Security window (menu Tools > Security; the old "Block List" entry opens the Calls tab).

Tabs: overview (watch strip), bans, calls (AX.25 call block list), own calls (C7), events, statistics,
traffic, rules. Design: DEV-Security berichte/DESIGN_SECURITY_GUI.md.

Threading (AGENTS/wissen/GUI_LEITFADEN.md):
    reading  – the engine publishes a finished snapshot once a second (engine.snapshot_data); the window asks
               the query security.window for the parts of the visible tab every DATA_INTERVAL (R63, Fern-GUI
               S2: over the main window's UiClient, gui/security/core_link.py) and only updates that tab;
               config, archive pages, statistics and allow lists come the same way (security.cfg ...);
    changing – every change is a security.* command over the same client (R63 step C,
               core/security/security_ui_cmd.py: admin, local only, checked and audited in the core);
               its answer comes back in tasker() (Tk thread) and shows in the status line.
The window holds no reference to the security system itself (no get_security, no runner thread).
Life cycle like the routing window: guiMain's ToplevelManager calls tasker() while the window
is open; close() withdraws, closes the link and hands the window to guiMain's win_gc, which
destroys the Toplevel (all_dead() - nothing runs in a thread of the window).
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui.guiMain.ui_access import client_of
from gui.guiToplevelBase import set_popt_icon
from gui.routing.common import theme_background
from gui.security.core_link import SecurityLink
from gui.security import model
from gui.security.model import tr
from gui.security.widgets import sec_palette
from gui.security.tab_overview import OverviewTab
from gui.security.tab_lists import AuditTab, BansTab, CallsTab, EventsTab, NoticesTab
from gui.security.tab_analysis import StatsTab, TrafficTab
from gui.security.tab_rules import RulesTab
from gui.security.tab_owncalls import OwnCallsTab

DATA_INTERVAL = 0.5         # s: ask for a new published snapshot (one question at a time)
# R63: the snapshot parts each tab reads (security.window); a tab not listed gets every part
TAB_PARTS = {
    'overview': ('status', 'audit', 'events', 'notices', 'hours', 'services', 'alerts', 'bans'),
    'schema': ('status', 'events', 'alerts', 'bans', 'services'),
    'notices': ('status', 'notices'),
    'bans': ('status', 'bans', 'calls'),
    'calls': ('status', 'calls', 'bans', 'login_waits'),
    'owncalls': ('status', 'own_call', 'notices'),
    'events': ('status', 'events'),
    'stats': ('status', 'bans', 'hours'),
    'traffic': ('status', 'traffic', 'services', 'bans'),
    'audit': ('status', 'audit'),
    'rules': ('status', 'protect'),
}
ALL_PARTS = ('status', 'bans', 'calls', 'events', 'alerts', 'actions', 'audit', 'login_waits', 'notices',
             'own_call', 'hours', 'traffic', 'services', 'protect')
ARCHIVE_PAGES_MAX = 20      # pages of one archive load (each at most 2000 rows)
PENDING_SELECT_SEC = 5.0     # s: how long a row to select (after a ban) may take to appear


def _schema_tab(book, win):
    """ System schema of DEV-GUI as a tab (SY4). Clicking a security circle calls win.open_events(service).
        None (tab left out) if the frame is missing or too old for this signature. """
    try:
        from gui.schema.frame import SystemSchemaFrame
        return SystemSchemaFrame(book, win._gui_root, theme='window', win=win)
    except Exception as ex:
        logger.warning(f'Security window: no schema tab ({ex})')
        return None


TAB_ORDER = ('overview', 'schema', 'notices', 'bans', 'calls', 'owncalls', 'events', 'stats', 'traffic', 'audit', 'rules')


class SecurityWindow:
    def __init__(self, gui_root, tab: str = '', client=None):
        self._gui_root = gui_root
        self.link = SecurityLink(client if client is not None else client_of(gui_root))
        self.active = None              # from the last answer of security.window: None = not known yet
        self._known = None              # (parts, t, seq) of the snapshot the window has
        self._down_shown = False
        main_win = gui_root.main_win
        self._window = tk.Toplevel(main_win)
        self.link.window = self._window     # core_only: the step-up dialog over this window
        self._window.title(tr('sec_win_title'))
        width = min(1180, self._window.winfo_screenwidth() - 40)
        height = min(720, self._window.winfo_screenheight() - 60)
        self._window.geometry(f'{width}x{height}+{main_win.winfo_x()}+{main_win.winfo_y()}')
        self._window.minsize(780, 460)
        self._window.protocol('WM_DELETE_WINDOW', self.close)
        # R67 (DEV-GUI find, pattern of the routing window d70e31db4): the Toplevel destroyed another way than
        # close() (a helper destroying raw Toplevels, the main window going) unregisters as well - else
        # toplevel_manager kept a dead window and the next open ended in a TclError
        self._window.bind('<Destroy>', self._destroyed, add='+')
        set_popt_icon(self._window)       # cached small logo, not popt.png decoded on every opening (GUI>SECURITY-12)
        self.is_destroyed = False
        self._quit = False
        self._next_data = 0.0
        self._tab_seen = {}             # tab -> snapshot seq it shows
        self._select_since = {}         # tab -> monotonic time its pending_select was first tried
        self.snap = {}
        bg = theme_background(self._window)
        if bg:
            self._window.configure(background=bg)
        self._status_var = tk.StringVar(self._window, value='')
        self._status = ttk.Label(self._window, textvariable=self._status_var, anchor='w')
        self._status.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 4))
        # R80 (GUI-2-130, SECURITY>KOORDINATION-777): a remote admin without TLS reads addresses as tokens ***#...;
        # this line says why and how plain text goes - shown only while an answer holds '***' (no row locally)
        self._masked = False
        self._mask_hint = ttk.Label(self._window, text=tr('sec_masked_hint'), anchor='w', justify=tk.LEFT,
                                    wraplength=max(400, width - 24))
        self._book = ttk.Notebook(self._window)
        self._book.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.tabs = {}
        for key, cls in (('overview', OverviewTab), ('schema', _schema_tab), ('notices', NoticesTab), ('bans', BansTab),
                         ('calls', CallsTab), ('owncalls', OwnCallsTab), ('events', EventsTab), ('stats', StatsTab),
                         ('traffic', TrafficTab), ('audit', AuditTab), ('rules', RulesTab)):
            frame = cls(self._book, self)
            if frame is None:
                continue
            self._book.add(frame, text=tr(f'sec_tab_{key}'))
            self.tabs[key] = frame
        self._book.bind('<<NotebookTabChanged>>', lambda _e: self.refresh())
        gui_root.toplevel_manager.security_win = self
        if not self.link.connected:
            self.set_status(tr('sec_read_failed').format(tr('sec_state_down')), 'down')
        if tab:
            self.show(tab)

    # ---- properties used by the tabs
    @property
    def window(self):
        return self._window

    def set_status(self, text: str, tag: str = ''):
        self._status_var.set(text)
        try:
            color = sec_palette(self._status).get(tag, '') if tag else ''
            self._status.configure(foreground=color)
        except tk.TclError:
            pass

    def _try_select(self, tab, now: float):
        """ Select a pending row (tab.pending_select). The row may come with a later snapshot (a ban done
            in the worker thread is not in the snapshot yet), so keep trying for PENDING_SELECT_SEC. """
        select = getattr(tab, 'pending_select', '') if tab is not None else ''
        if not select:
            self._select_since.pop(tab, None)
            return
        first = self._select_since.setdefault(tab, now)
        if tab.select_item(select) is not False or now - first > PENDING_SELECT_SEC:
            tab.pending_select = ''
            self._select_since.pop(tab, None)
        else:
            self._next_data = now + 0.1     # look again soon

    def visible_tab(self):
        try:
            return self._book.nametowidget(self._book.select())
        except (tk.TclError, KeyError):
            return None

    def show(self, key: str, select: str = '', **prefill):
        """ Switch to a tab; select a row (ban key, 'port|CALL') or prefill a form (target=…). """
        tab = self.tabs.get(key)
        if tab is None:
            return
        self._book.select(tab)
        if prefill and hasattr(tab, 'prefill'):
            tab.prefill(**prefill)
        if select and hasattr(tab, 'select_item'):
            tab.pending_select = select
        self.refresh()

    def set_tab_title(self, tab, text: str):
        """ Tab title with a count (notices). """
        try:
            self._book.tab(tab, text=text)
        except tk.TclError:
            pass

    def open_events(self, service: str = ''):
        """ Events tab filtered to one service (click on a circle of the system schema). """
        self.show('events', service=service)

    def refresh(self):
        """ Update the visible tab at the next tasker() call. """
        self._next_data = 0.0
        tab = self.visible_tab()
        if tab is not None:
            self._tab_seen.pop(tab, None)

    # ---- tasker (Tk thread)
    def tasker(self) -> bool:
        if self._quit:
            if not self.is_destroyed and self.all_dead():
                self.is_destroyed = True
                try:
                    self._window.destroy()
                except tk.TclError:
                    pass
            return False
        ret = False
        try:
            ret = self.link.poll()
        except tk.TclError:
            return False
        now = time.monotonic()
        if now < self._next_data:
            return ret
        self._next_data = now + DATA_INTERVAL
        try:
            tab = self.visible_tab()
            if tab is not None and hasattr(tab, 'update_snapshot'):
                self._ask_snapshot(tab)
            self._try_select(tab, now)
        except tk.TclError:
            return False
        except Exception as ex:
            logger.exception(f'Security window: {ex}')
        return ret

    def _tab_key(self, tab) -> str:
        return next((key for key, frame in self.tabs.items() if frame is tab), '')

    def _ask_snapshot(self, tab):
        parts = TAB_PARTS.get(self._tab_key(tab), ALL_PARTS)
        known = self._known if self._known is not None and self._known[0] == parts else None
        if self._tab_seen.get(tab) is None:
            known = None                # refresh(): the tab is drawn again from a full answer
        def done(ok, error, result):
            self._got_snapshot(tab, parts, ok, error, result)
        self.link.query_then('security.window', done, once=True, parts=list(parts),
                             known=[known[1], known[2]] if known else None)      # not twice while one waits

    def _got_snapshot(self, tab, parts, ok, error, result):
        if self._quit:
            return
        if not ok or not isinstance(result, dict):
            self.set_status(tr('sec_read_failed').format(error or '?'), 'login')
            return
        self.active = bool(result.get('active'))
        if not self.active:
            if not self._down_shown:
                self.set_status(tr('sec_state_down'), 'down')
                self._down_shown = True
        elif self._down_shown:
            self.set_status('')
            self._down_shown = False
        if result.get('same'):
            seq = (result.get('t'), result.get('seq'))
            if tab is self.visible_tab() and self.snap and self._tab_seen.get(tab) != seq:
                self._tab_seen[tab] = seq       # the same snapshot, but this tab has not drawn it yet
                tab.update_snapshot(self.snap)
            return
        self._known = (parts, result.get('t'), result.get('seq'))
        snap = dict(self.snap)
        snap.update({key: result[key] for key in parts if key in result})
        snap['t'], snap['seq'] = result.get('t'), result.get('seq')
        self.snap = snap
        self.note_masked(result)
        if result.get('truncated'):
            self.set_status(tr('sec_list_cut').format(', '.join(result['truncated'])), 'login')
        if tab is not self.visible_tab():
            return
        self._tab_seen[tab] = (snap['t'], snap['seq'])
        tab.update_snapshot(snap)

    # ---- reading over the facade (answers in the Tk thread)
    def query_then(self, name: str, on_done=None, once: bool = False, **args):
        """ a security.* query; on_done(result, error) in the Tk thread - error None when it worked, a failure
            goes to the status line """
        def done(ok, error, result):
            if self._quit:
                return
            if not ok:
                logger.warning(f'Security window: {name}: {error}')
                self.set_status(tr('sec_read_failed').format(error), 'login')
            elif result is not None:
                self.note_masked(result)
            if on_done is not None:
                on_done(result if ok else None, None if ok else (error or name))
        self.link.query_then(name, done, once=once, **args)

    def note_masked(self, result):
        """ R80: an answer with '***' (address tokens, masked values) shows the hint line; once shown it stays
            (the same login reads masked until the window closes) """
        if self._masked or not model.has_masked(result):
            return
        self._masked = True
        try:
            self._mask_hint.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 2), before=self._status)
            self._mask_hint.configure(foreground=sec_palette(self._mask_hint).get('knock', ''))
        except tk.TclError:
            pass

    @property
    def masked(self) -> bool:
        return self._masked

    def ask_archive(self, kind: str, since: float, limit: int, on_done):
        """ archive rows of kind since since, oldest first, at most limit of the newest: page by page
            (security.archive); on_done(rows, error) """
        rows = []

        def page(result, error, pages=1):
            if error is not None:
                on_done(None, error)
                return
            rows[:0] = result.get('rows') or []
            if result.get('more') and len(rows) < limit and pages < ARCHIVE_PAGES_MAX:
                self.query_then('security.archive', lambda r, e: page(r, e, pages + 1), kind=kind, since=float(since),
                         until=result.get('until'), skip=int(result.get('skip') or 0))
                return
            on_done(rows[-limit:], None)

        self.query_then('security.archive', page, kind=kind, since=float(since))

    # ---- actions (security.* commands, answers in the Tk thread)
    def do(self, name: str, done_text: str = '', on_done=None, **args):
        """ a security.* command; the result in the status line (done_text when it worked, the reason when not);
            on_done(result, error) in the Tk thread - error None when it worked """
        def finished(ok, error, result):
            if self._quit:
                return
            if not ok:
                logger.warning(f'Security window: {name}: {error}')
                self.set_status(tr('sec_action_failed').format(error), 'login')
                if on_done is not None:
                    on_done(None, error or name)
                return
            if done_text:
                self.set_status(done_text, 'ok')
            if on_done is not None:
                on_done(result if result is not None else {}, None)
            self.refresh()
        self.link.do(name, finished, **args)

    # ---- window
    def lift(self):
        try:
            self._window.deiconify()
            self._window.lift()
        except tk.TclError:
            pass

    def add_win_gc(self, win):
        self._gui_root.add_win_gc(win)

    def close(self):
        if self._quit:
            return
        self._quit = True
        try:
            self._window.withdraw()
        except tk.TclError:
            pass
        self.link.close()
        for tab in self.tabs.values():
            if hasattr(tab, 'close'):
                tab.close()
        if getattr(self._gui_root.toplevel_manager, 'security_win', None) is self:
            self._gui_root.toplevel_manager.security_win = None
        self._gui_root.add_win_gc(self)

    def _destroyed(self, event):
        """ <Destroy> of the Toplevel itself (not of a child): close() once, the Toplevel is gone already """
        if event.widget is self._window and not self._quit:
            self.is_destroyed = True        # nothing left for the tasker to destroy
            self.close()

    def destroy(self):
        self.close()

    def destroy_win(self):
        self.close()

    def all_dead(self) -> bool:
        return True             # R63 C: no thread of its own; an answer after close() is dropped (_quit)
