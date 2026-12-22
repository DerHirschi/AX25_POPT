"""Window "Port group" (PRIO 12, D3; sketch DEV-GUI/berichte/SKIZZE_PORTGRUPPE_FENSTER.md).

Group list on the left; tabs Settings, Status and Stations. Reads at runtime only through
port_manager.get_port_groups() -> snapshot() / station_rows() (cheap, thread-safe), every 2 s and only
for the visible tab. Saving: check with validate_groups() (errors stop it, warnings do not), then
POPT_CFG.set_portGroup_CFG(), port_manager.set_portGroup_fm_cfg() and POPT_CFG.request_save().
The old window guiDualPortSettings was removed with PG-4 (R33).
"""
import time
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.popt_config import POPT_CFG
from gui.guiToplevelBase import PoPTToplevel
from gui.portgroup import model as m
from gui.portgroup.tab_settings import SettingsTab
from gui.portgroup.tab_stations import StationsTab
from gui.portgroup.tab_status import StatusTab
from gui.routing.common import palette, theme_background, theme_foreground

TICK = 2.0


class PortGroupWin(PoPTToplevel):

    def __init__(self, root_win):
        super().__init__(root_win, size=(1060, 660), manager_attr='port_group_win')
        self.tr = self._getTabStr
        self.title(self.tr('pg_title'))
        self.minsize(820, 480)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._ph = root_win.get_PH_mainGUI() if hasattr(root_win, 'get_PH_mainGUI') else None
        self.form = m.GroupForm(POPT_CFG.get_portGroup_CFG(), POPT_CFG.get_port_CFGs())
        self.gid = None
        self._next = 0.0
        tr = self.tr

        body = ttk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(body)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(8, 4), pady=8)
        ttk.Label(left, text=tr('pg_groups')).pack(anchor=tk.W)
        self.group_list = tk.Listbox(left, width=26, exportselection=False, activestyle='none')
        self.group_list.pack(fill=tk.Y, expand=True, pady=4)
        self.group_list.bind('<<ListboxSelect>>', lambda _e: self._on_select())
        btn = ttk.Frame(left)
        btn.pack(fill=tk.X)
        ttk.Button(btn, text=tr('pg_new'), command=self.new_group).pack(side=tk.LEFT)
        ttk.Button(btn, text=tr('pg_delete'), command=self.delete_group).pack(side=tk.RIGHT)

        self.tabs = ttk.Notebook(body)
        self.tabs.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(4, 8), pady=8)
        self.settings = SettingsTab(self.tabs, self)
        self.status = StatusTab(self.tabs, self)
        self.stations = StationsTab(self.tabs, self)
        self.tabs.add(self.settings, text=tr('pg_tab_settings'))
        self.tabs.add(self.settings.adv_page, text=tr('pg_advanced'))
        self.tabs.add(self.status, text=tr('pg_tab_status'))
        self.tabs.add(self.stations, text=tr('pg_tab_stations'))
        self.tabs.bind('<<NotebookTabChanged>>', lambda _e: self.refresh_live())

        foot = ttk.Frame(self)
        foot.pack(fill=tk.X, padx=8, pady=(0, 8))
        self.msg = tk.Text(foot, height=4, wrap=tk.WORD, relief=tk.FLAT, takefocus=0)
        self.msg.pack(fill=tk.X, pady=(0, 6))
        self.msg.configure(state=tk.DISABLED)
        colors = palette(self)
        self.msg.tag_configure('error', foreground=colors['down'])
        self.msg.tag_configure('warn', foreground=colors['wait'])
        self.msg.tag_configure('ok', foreground=colors['up'])
        ttk.Button(foot, text=tr('pg_check'), command=self.check).pack(side=tk.LEFT)
        ttk.Button(foot, text=tr('pg_save'), command=self.save).pack(side=tk.LEFT, padx=6)
        ttk.Button(foot, text=tr('pg_monitor'), command=self._open_monitor).pack(side=tk.LEFT, padx=6)
        ttk.Button(foot, text=tr('pg_close'), command=self.close).pack(side=tk.RIGHT)

        self._theme_tk()
        self._fill_list()
        if self.form.ids():
            self.select(self.form.ids()[0])

    def _theme_tk(self):
        """ tk.Listbox and tk.Text are not styled by ttk: theme colours, no light border (GUI-64) """
        bg, fg = theme_background(self), theme_foreground(self)
        if not bg:
            return
        for widget in (self.group_list, self.msg):
            try:
                widget.configure(background=bg, foreground=fg, highlightthickness=0)
            except tk.TclError:
                return

    # ------------------------------------------------------------ group list
    def _fill_list(self):
        self.group_list.delete(0, tk.END)
        for gid in self.form.ids():
            self.group_list.insert(tk.END, self.form.label(gid, self.tr))
        if self.gid in self.form.ids():
            index = self.form.ids().index(self.gid)
            self.group_list.selection_clear(0, tk.END)
            self.group_list.selection_set(index)

    def _on_select(self):
        sel = self.group_list.curselection()
        if not sel:
            return
        gid = self.form.ids()[sel[0]]
        if gid != self.gid:
            self.select(gid)

    def select(self, gid):
        self.settings.pull()
        self.gid = gid
        self._fill_list()
        self.settings.show(gid)
        self.refresh_live()

    def new_group(self):
        self.settings.pull()
        gid = self.form.add()
        if gid is None:
            self.show_msgs([(None, m.LEVEL_ERROR, self.tr('pg_no_free_port'))])
            return
        self.select(gid)
        self.form_changed()

    def delete_group(self):
        if self.gid is None:
            return
        if not messagebox.askyesno(self.tr('pg_delete'),
                                   self.tr('pg_del_ask').format(self.form.label(self.gid, self.tr)), parent=self):
            return
        self.settings.pull()
        self.form.remove(self.gid)
        self.gid = None
        self.settings.show(None)
        ids = self.form.ids()
        self.select(ids[0] if ids else None)
        self.form_changed()

    def form_changed(self):
        """ Called by the settings tab after every change: list labels and messages up to date """
        self._fill_list()
        self.show_msgs(self.form.check(self.tr), quiet_ok=True)

    # ------------------------------------------------------------ messages
    def show_msgs(self, items: list, ok_text: str = '', quiet_ok=False):
        self.msg.configure(state=tk.NORMAL)
        self.msg.delete('1.0', tk.END)
        for gid, level, text in items:
            label = self.form.label(gid, self.tr) + ': ' if gid in self.form.groups else ''
            self.msg.insert(tk.END, f'{label}{text}\n', level)
        if not any(level == m.LEVEL_ERROR for _g, level, _t in items) and not quiet_ok:
            self.msg.insert(tk.END, (ok_text or self.tr('pg_check_ok')) + '\n', 'ok')
        self.msg.configure(state=tk.DISABLED)

    def msg_text(self) -> str:
        return self.msg.get('1.0', tk.END).strip()

    # ------------------------------------------------------------ check / save
    def check(self):
        self.settings.pull()
        items = self.form.check(self.tr)
        self.show_msgs(items)
        return items

    def save(self) -> bool:
        items = self.check()
        if any(level == m.LEVEL_ERROR for _g, level, _t in items):
            self.show_msgs(items + [(None, m.LEVEL_ERROR, self.tr('pg_save_blocked'))])
            return False
        self._apply()
        self.show_msgs(items, ok_text=self.tr('pg_saved'))
        return True

    def _apply(self):
        POPT_CFG.set_portGroup_CFG(self.form.to_cfg())
        port_manager = getattr(self._ph, 'port_manager', None)
        if port_manager is not None:
            port_manager.set_portGroup_fm_cfg()
        POPT_CFG.request_save()         # background writer, the GUI does not wait for the disk (R28 S1)
        self.form.mark_saved()

    def set_station_tx(self, call: str, port_id):
        """ Stations tab: fixed TX member of a station (port_id None removes it); saved at once """
        if self.gid is None:
            return False
        if self.form.changed():
            self.show_msgs([(None, m.LEVEL_ERROR, self.tr('pg_save_first'))])
            return False
        if not self.form.set_station_tx(self.gid, call, port_id):
            return False
        self._apply()
        self.refresh_live()
        return True

    # ------------------------------------------------------------ live data
    def live_group(self):
        """ The running PortGroup of the selected group (by its saved primary port), else None """
        prim = self.form.saved_primary(self.gid)
        if prim is None:
            return None
        port_manager = getattr(self._ph, 'port_manager', None)
        if port_manager is None:
            return None
        try:
            groups = port_manager.get_port_groups()
        except Exception:      # noqa: BLE001 - the window must not die on a port shutting down
            return None
        for group in groups.values():
            if getattr(group, 'cfg_primary', group.primary) == prim:
                return group
        return None

    def _names(self) -> dict:
        return {p['port']: p['name'] for p in self.form.ports}

    def refresh_live(self):
        current = self.tabs.select()
        if current == str(self.status):
            self.status.refresh(self.live_group(), self._names())
        elif current == str(self.stations):
            group = self.live_group()
            station_tx = self.form.cfg(self.gid)['station_tx'] if self.gid is not None else {}
            self.stations.refresh(group, station_tx)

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
        self.refresh_live()
        return True

    # ------------------------------------------------------------ other
    def _open_monitor(self):
        manager = getattr(self._root_win, 'toplevel_manager', None)
        if manager is not None:
            manager.open_window('dualPort_monitor')

    def close(self):
        """ Close button / window manager: asks before unsaved changes are dropped. destroy_win() does
        not ask: the toplevel manager calls it when PoPT ends. """
        self.settings.pull()
        if self.form.changed() and not messagebox.askyesno(self.tr('pg_title'), self.tr('pg_discard_ask'),
                                                           parent=self):
            return
        self.destroy_win()
