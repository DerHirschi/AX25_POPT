"""Window "DAMA diagnosis" (PRIO 46, sketch DEV-Plan-Protokoll/berichte/SKIZZE_PRIO46_DAMA_DIAGNOSE.md).

Read only. Ports with DAMA on the left; tabs Slave, Master and Events. R42 (DEV-GUI-2): button 'Port settings …'
(port page, the port's tab 'EAX.25 / DAMA'), empty state with a hint, MH row menu entry, columns as wide as their
headings in every language. Reads at runtime only through the facade (Fern-S2 order 8, KOORDINATION>GUI-2-62):
query dama.ports (DEV-AX25: the slave and master snapshots of every port) and mh.dama_masters (DEV-Statistik: the
DAMA masters the MH list heard), every 2 s and only while the window is visible. A refused or failed query shows
no ports (empty state), as a port that fails to answer did before. All texts and rows come from gui/dama/model.py.
"""
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from cfg.logger_config import logger
from gui.guiToplevelBase import PoPTToplevel
from gui.dama import model as m
from gui.gui_classes.guiCL_row_menu import RowMenu, station_monitor_entry, userdb_entry
from gui.routing.common import theme_background, theme_foreground

TICK = 2.0
MIN_SIZE = (760, 460)     # R45 (GUI-2>AX25-9): at 760x420 with +10 % fonts up to 30 px height were missing
SLAVE_COLS = ('dd_c_call', 'dd_c_last', 'dd_c_polls', 'dd_c_proof', 'dd_c_active', 'dd_c_why')
MASTER_COLS = ('dd_c_call', 'dd_c_state', 'dd_c_prio', 'dd_c_polls', 'dd_c_tries', 'dd_c_frames', 'dd_c_violations',
               'dd_c_next')
EVENT_COLS = ('dd_c_age', 'dd_c_side', 'dd_c_kind', 'dd_c_call', 'dd_c_detail')



def mh_list(ph):
    """ the MH list of the core (DEV-Core 22.12.: PoPTCore.get_MH is a property, get_mh() the method; the call
    get_MH() raised TypeError and the window never saw a DAMA master) """
    fnc = getattr(ph, 'get_mh', None)
    if callable(fnc):
        return fnc()
    mh = getattr(ph, 'get_MH', None)
    return mh() if callable(mh) else mh

class _SideTab(ttk.Frame):
    """ head lines (label: value) and a table """

    def __init__(self, parent, tr, cols, widths):
        super().__init__(parent)
        self.tr = tr
        self.head = ttk.Frame(self)
        self.head.pack(fill=tk.X, padx=6, pady=6)
        self.off = ttk.Label(self, text=tr('dd_side_off'))
        self.tree = _table(self, tr, cols, widths)
        self._head_vars = []

    def show(self, head: list, rows: list):
        if not head:
            self.head.pack_forget()
            self.tree.master.pack_forget()
            self.off.pack(anchor=tk.W, padx=6, pady=6)
            return
        self.off.pack_forget()
        if not self.head.winfo_ismapped():
            self.head.pack(fill=tk.X, padx=6, pady=6)
            self.tree.master.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 6))
        if len(self._head_vars) != len(head):
            for child in self.head.winfo_children():
                child.destroy()
            self._head_vars = []
            for row, _item in enumerate(head):
                label, value = tk.StringVar(self), tk.StringVar(self)
                ttk.Label(self.head, textvariable=label).grid(row=row, column=0, sticky=tk.W, padx=(0, 12))
                ttk.Label(self.head, textvariable=value).grid(row=row, column=1, sticky=tk.W)
                self._head_vars.append((label, value))
        for (label_var, value_var), (label, value) in zip(self._head_vars, head):
            label_var.set(label)
            value_var.set(value)
        _fill(self.tree, rows)

    def head_text(self) -> dict:
        return {label.get(): value.get() for label, value in self._head_vars}


def _table(parent, tr, cols, widths):
    frame = ttk.Frame(parent)
    frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 6))
    tree = ttk.Treeview(frame, columns=cols, show='headings', height=10)
    measure = _heading_font(tree).measure
    for col, width in zip(cols, widths):
        tree.heading(col, text=tr(col))
        width = m.column_width(width, tr(col), measure)        # R42: heading readable in every language
        tree.column(col, width=width, minwidth=min(width, 60), stretch=col == cols[-1])
    scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
    # R45 tree fit: the headings stay readable (column_width), so in long languages (PT/IT/RU/UA/ES) the columns
    # of the Master tab are wider than the table - scroll sideways instead of cutting the right columns off
    xscroll = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=tree.xview)
    tree.configure(yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
    tree.grid(row=0, column=0, sticky=tk.NSEW)
    scroll.grid(row=0, column=1, sticky=tk.NS)
    xscroll.grid(row=1, column=0, sticky=tk.EW)
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    return tree


def _heading_font(widget):
    name = ttk.Style(widget).lookup('Treeview.Heading', 'font') or 'TkHeadingFont'
    try:
        return tkfont.nametofont(name)
    except tk.TclError:         # a font description, not a named font
        return tkfont.Font(widget, font=name)


def open_port_settings(root_win, port_id=None) -> bool:
    """ settings window on the port page, on the tab of port_id and its inner tab 'EAX.25 / DAMA' when there
    (R42, PRIO 46 rest). False: no settings window (another configuration editor holds the slot). """
    manager = getattr(root_win, 'toplevel_manager', None)
    if manager is None:
        return False
    manager.open_settings_window('all_sett')
    shown = False
    for win in list(manager.get_settings_windows() if hasattr(manager, 'get_settings_windows') else []):
        if not hasattr(win, 'show_tab') or not win.show_tab('port'):
            continue
        shown = True
        page = win.page('port') if hasattr(win, 'page') else getattr(win, '_tab_list', {}).get('port')
        tab = getattr(page, '_tab_list', {}).get(port_id) if port_id is not None else None
        if tab is None:
            continue
        try:
            page._tabControl.select(tab.tab)
            inner = getattr(tab, '_inner_pages', {}).get(m.PORT_SETTINGS_PAGE)
            if inner is not None:
                tab._inner_nb.select(inner)
        except (AttributeError, tk.TclError):      # the port page was rebuilt meanwhile: the page stays shown
            pass
    return shown


def open_dama_diag(root_win, port_id=None):
    """ open (or lift) the DAMA window and show port_id (MH row menu, R42) """
    manager = getattr(root_win, 'toplevel_manager', None)
    if manager is None:
        return None
    manager.open_window('dama_diag')
    win = getattr(manager, 'dama_diag_win', None)
    if win is not None and port_id is not None:
        win.show_port(port_id)
    return win


def mh_menu_entry(root_win) -> tuple:
    """ row menu entry of the MH list (RowMenu, row_menu_model.resolve): 'DAMA diagnosis …', only on rows with a
    DAMA mark; opens the window on the port of the row (PRIO 46 rest, R42) """
    return ('action', 'dd_mh_menu', lambda values: open_dama_diag(root_win, m.mh_row_port(values)), '',
            m.mh_row_has_dama)


def _fill(tree, rows):
    old = tree.get_children()
    if len(old) == len(rows):
        for iid, row in zip(old, rows):
            if tuple(tree.item(iid, 'values')) != tuple(str(v) for v in row):
                tree.item(iid, values=row)
        return
    tree.delete(*old)
    for row in rows:
        tree.insert('', tk.END, values=row)


class DamaDiagWin(PoPTToplevel):

    def __init__(self, root_win):
        super().__init__(root_win, size=(1000, 560), manager_attr='dama_diag_win')
        self.tr = self._getTabStr
        self.title(self.tr('dd_title'))
        self.minsize(*MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        get = getattr(root_win, 'get_ui_client', None)
        self._ui = get() if callable(get) else None
        self._failed = set()        # queries that failed: logged once until they answer again
        self._owner = root_win
        self._rounds = {}           # name -> RoundQuery (PRIO 98): read every TICK, one wait per open
        self._next = 0.0
        self.ports = []             # model.diag_ports() of the last refresh
        self.port_id = None
        tr = self.tr

        # the button row first, at the bottom: when the window is short, the tables give way, not the buttons
        # (packed after the body, wider fonts - DejaVu on vps - cut it by 25 px at the minimum size)
        foot = ttk.Frame(self)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(foot, text=tr('dd_close'), command=self.destroy_win).pack(side=tk.RIGHT)
        self.settings_btn = ttk.Button(foot, text=tr('dd_port_settings'), command=self._open_port_settings)
        self.settings_btn.pack(side=tk.LEFT)

        body = ttk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(body)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(8, 4), pady=8)
        ttk.Label(left, text=tr('dd_ports')).pack(anchor=tk.W)
        self.port_list = tk.Listbox(left, width=40, exportselection=False, activestyle='none')
        self.port_list.pack(fill=tk.Y, expand=True, pady=4)
        self.port_list.bind('<<ListboxSelect>>', lambda _e: self._on_select())
        # R42: empty state says where DAMA is switched on (button 'Port settings' below)
        self.none_label = ttk.Label(left, text=tr('dd_no_ports') + '\n\n' + tr('dd_no_ports_hint'), wraplength=280)

        self.tabs = ttk.Notebook(body)
        self.tabs.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(4, 8), pady=8)
        self.slave_tab = _SideTab(self.tabs, tr, SLAVE_COLS, (110, 80, 60, 100, 60, 260))
        self.master_tab = _SideTab(self.tabs, tr, MASTER_COLS, (110, 80, 80, 60, 80, 90, 70, 100))
        self.event_tab = ttk.Frame(self.tabs)
        self.event_tree = _table(self.event_tab, tr, EVENT_COLS, (70, 60, 90, 110, 380))
        self.tabs.add(self.slave_tab, text=tr('dd_tab_slave'))
        self.tabs.add(self.master_tab, text=tr('dd_tab_master'))
        self.tabs.add(self.event_tab, text=tr('dd_tab_events'))
        self.tabs.bind('<<NotebookTabChanged>>', lambda _e: self.refresh())
        self.row_menus = self._call_menus(root_win)

        self._theme_tk()
        self.refresh()

    def _call_menus(self, root_win) -> list:
        """ PRIO 67: on the call of every table (the masters in the slave view, our slaves, the events)
        'station monitor' and 'open in user DB'; copy cell / row(s) from the base menu. Nothing sends (N5). """
        entries = [station_monitor_entry(root_win, 'dd_c_call'),
                   userdb_entry(root_win, 'dd_c_call')]          # P149: greyed for a call without entry
        return [RowMenu(tree, entries, self.tr)
                for tree in (self.slave_tab.tree, self.master_tab.tree, self.event_tree)]

    def _theme_tk(self):
        bg, fg = theme_background(self), theme_foreground(self)
        if not bg:
            return
        try:
            self.port_list.configure(background=bg, foreground=fg, highlightthickness=0)
        except tk.TclError:     # colours only: the list keeps the Tk default (theme without these options)
            pass

    # ------------------------------------------------------------ data
    def _query(self, name, default):
        if self._ui is None:
            return default
        try:
            value = self._round(name).get()
            if self._rounds[name].error:
                raise RuntimeError(self._rounds[name].error)
        except Exception as ex:     # noqa: BLE001 - refused (role), not there yet, core gone: shown as empty
            if name not in self._failed:
                self._failed.add(name)
                logger.warning(f"DAMA window: {name}: {ex}")
            return default
        self._failed.discard(name)
        return value

    def _round(self, name):
        """ PRIO 98 (200 ms bar, R67): the first read waits, later rounds show the last answer and ask again over
        query_async (gui/guiMain/ui_round.py); without query_async every read waits as before """
        rq = self._rounds.get(name)
        if rq is None:
            from gui.guiMain.ui_round import RoundQuery
            rq = self._rounds[name] = RoundQuery(self._owner, name, ask=lambda: self._ui.query(name))
            rq.logs_failure = True      # its failure is logged below (P131: not twice)
        return rq

    def _snapshots(self) -> list:
        """ [(port_id, name, slave, master)] as dama_diag.port_snapshots, from dama.ports """
        out = []
        for row in self._query('dama.ports', None) or []:
            try:
                out.append((int(row['port_id']), str(row.get('name') or ''), row.get('slave'), row.get('master')))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        return out

    def _mh_masters(self) -> dict:
        out = {}
        for port_id, calls in dict(self._query('mh.dama_masters', None) or {}).items():
            try:
                out[int(port_id)] = list(calls or [])
            except (TypeError, ValueError):
                continue
        return out

    def _selected(self):
        for port in self.ports:
            if port['port_id'] == self.port_id:
                return port
        return None

    # ------------------------------------------------------------ view
    def _fill_list(self):
        labels = [m.port_label(self.tr, port) for port in self.ports]
        if list(self.port_list.get(0, tk.END)) != labels:
            self.port_list.delete(0, tk.END)
            for label in labels:
                self.port_list.insert(tk.END, label)
        ids = [port['port_id'] for port in self.ports]
        if self.port_id not in ids:
            self.port_id = ids[0] if ids else None
        if self.port_id is not None:
            index = ids.index(self.port_id)
            if self.port_list.curselection() != (index,):
                self.port_list.selection_clear(0, tk.END)
                self.port_list.selection_set(index)
        if ids:
            self.none_label.pack_forget()
            if not self.port_list.winfo_manager():
                self.port_list.pack(fill=tk.Y, expand=True, pady=4)
        elif not self.none_label.winfo_manager():
            # R45 (GUI-2>AX25-9): the hint in place of the empty list - list and hint one below the other did
            # not fit the minimum size with +10 % fonts (button row cut by up to 34 px)
            self.port_list.pack_forget()
            self.none_label.pack(anchor=tk.W, pady=4)

    def _on_select(self):
        sel = self.port_list.curselection()
        if sel and sel[0] < len(self.ports):
            self.port_id = self.ports[sel[0]]['port_id']
            self._show_tab()

    def show_port(self, port_id):
        """ select port_id in the list (from the MH list); a port without DAMA is not in the list """
        self.refresh()
        if any(port['port_id'] == port_id for port in self.ports):
            self.port_id = port_id
            self._fill_list()
            self._show_tab()
        try:
            self.lift()
        except tk.TclError:
            pass

    def _open_port_settings(self):
        open_port_settings(self._root_win, self.port_id)

    def _show_tab(self):
        port = self._selected() or {}
        slave, master = port.get('slave'), port.get('master')
        current = self.tabs.select()
        if current == str(self.slave_tab):
            self.slave_tab.show(m.slave_head(self.tr, slave), m.slave_rows(self.tr, slave))
        elif current == str(self.master_tab):
            self.master_tab.show(m.master_head(self.tr, master), m.master_rows(self.tr, master))
        elif current == str(self.event_tab):
            _fill(self.event_tree, m.event_rows(self.tr, slave, master))

    def refresh(self):
        self.ports = m.diag_ports(self._snapshots(), self._mh_masters())
        self._fill_list()
        self._show_tab()

    def destroy_win(self):
        for rq in self._rounds.values():
            rq.close()              # no answer of a round after the close
        super().destroy_win()

    def tasker(self) -> bool:
        now = time.time()
        if now < self._next:
            return False
        self._next = now + TICK
        try:
            if not self.winfo_viewable():
                return False
        except tk.TclError:
            return False
        self.refresh()
        return True
