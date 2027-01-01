"""
FIXME:
    - Keine sysMSG für änderung d Station-Settings.(Nur neue/gelöschte o geänderte Calls werden returned)
    - Keine sysMSG für änderung d Port-Settings.(Nur neue o gelöschte Ports werden returned)
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx, mirror_of, unknown_of
from gui.settings.remote_pages import REMOTE_PAGES
from cfg.cfg_remote_copy import CONFLICT_MARK
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import settings_view_keep as view_keep
from fnc.str_fnc import get_strTab, lob_gen
from gui.settings.cfg_transfer.tab import ConfigTransferTab
from gui.settings.gui1WireSettings import OneWireSettings
from gui.settings.guiBeaconSettings import BeaconSettings
from gui.settings.guiConverseSettings import ConverseSettings
from gui.settings.guiDBSettings import DBSettings
from gui.settings.guiDxModeSettings import DxModeSettings
from gui.settings.guiDigiSettings import DIGI_SettingsWin
from gui.settings.guiFTextSettings import FTextSettings
from gui.settings.guiGPIO_Settings import GPIOSettings
from gui.settings import core_link
from gui.settings import gpio_model
from gui.settings.guiGeneralSettings import GeneralSettings
from gui.settings.guiMCastSettings import MulticastSettings
from gui.settings.guiPortSettings import PortSettingsWin
from gui.settings.guiPRPSettings import PRPSettings
from gui.settings.guiRxEchoSettings import RxEchoSettings
from gui.settings.guiMonColorSettings import MonColorSettings
from gui.settings.guiStationSettings import StationSettingsWin
from gui.settings.guiWebSettings import WebSettings
from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
from gui.settings.guiNotifySettings import NotifySettings
from gui.settings.guiMqttSettings import MqttSettings
from gui.settings.guiPrinterSettings import PrinterSettings
from gui.settings.guiFTSettings import FTSettings
from gui.settings.guiNetInventorySettings import NetInventorySettings
from cfg.settings_page import settings_page, page_to_store
from gui.settings import settings_nav
from gui.settings import core_changed

# R41 (user 22.12.): navigation column like the statistics window instead of the side tabs (settings_nav.py)
# the page shown last, kept over a restart (KOORDINATION 22.12.; window state, DEV-Config)
PAGE_KEY = 'gui_parm_settings_page'
UNREAD_ROUND_MS = 1000      # how often the window looks whether those values came
COVER_WRAP = 520            # px: the reason on the cover of such a page (GCV-20)
CORE_NOTE_WRAP = 420        # px: 'changed in the core - reload?' beside the buttons (GCV-28)
CORE_NOTE_NAME = 'gcv28_core_changed'



def shown_pages(pages: dict) -> dict:
    """ N131 M2: the pages of the GUI modules shown, in their order (fail open: no table, every page) """
    try:
        from gui import gui_modules
        from gui.guiMain.module_hint import modules_cfg
        off = gui_modules.off_keys('page', modules_cfg())
    except Exception as ex:          # a broken config never loses a page
        logger.warning(f'Settings: module filter: {ex!r}')
        return dict(pages)
    return {key: page for key, page in pages.items() if key not in off}

def shows_local_config(win) -> bool:
    """ PRIO 172: a remote GUI whose config mirror still reads this computer's config (no copy of the core's) """
    from gui.guiMain import ui_access
    from gui.settings import core_link
    try:
        origin = getattr(ui_access.client_of(core_link.owner_of(win)), 'origin', 'local')
    except Exception:       # noqa: BLE001 - a half built window: as before (local)
        return False
    if not isinstance(origin, str) or origin == 'local':
        return False        # local, or a stand-in client of a test (its origin is no text)
    return not getattr(mirror_of(win), 'remote', False)


def _holds_input(tab) -> bool:
    """ GCV-45: the page has input of the user (has_changes); a page that cannot tell, or fails asking: False """
    check = getattr(tab, 'has_changes', None)
    try:
        return bool(check()) if callable(check) else False
    except Exception as ex:         # noqa: BLE001  a page that cannot tell blocks no save
        logger.debug(f'Settings: has_changes of {type(tab).__name__} failed: {ex!r}')
        return False


class SettingsMain(tk.Toplevel):

    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        win_width = 1200
        win_height = 660
        self.style      = root_win.style
        self.style_name = root_win.style_name
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.main_win.winfo_x()}+"
                      f"{root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._abort_btn)    # closing the window = cancel (asks on changes)
        # self.attributes("-topmost", True)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        self._lang = POPT_CFG.get_guiCFG_language()
        self.title(get_strTab(str_key='settings', lang_index=self._lang))
        self._root_win = root_win
        self._root_win.toplevel_manager.settings_win = self
        ######################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ###############################################################
        self._win_tab = {
            'general_settings'  : GeneralSettings,
            'prp_settings'      : PRPSettings,
            'stat_settings'     : StationSettingsWin,
            'port'              : PortSettingsWin,
            'beacon_settings'   : BeaconSettings,
            'Digipeater'        : DIGI_SettingsWin,
            'F-Text'            : FTextSettings,
            'MCast'             : MulticastSettings,
            'RX-Echo'           : RxEchoSettings,
            'dx_mode_settings'  : DxModeSettings,       # R43 (PRIO 53 config gap L1), local only
            'converse_settings' : ConverseSettings,    # DEV-Converse, host links (PRIO 9)
            'cfg_monc_tab'      : MonColorSettings,     # DEV-GUI G6b
            'web_settings'      : WebSettings,          # DEV-GUI, PRIO 21 (B-0155), local only
            'remote_gui_settings': RemoteGuiSettings,   # DEV-GUI, remote GUI listener (S3.1), local only
            'notify_settings'   : NotifySettings,       # DEV-Plan-Headless E5 (B-0304), local only
            'mqtt_settings'     : MqttSettings,         # DEV-Web R72 PRIO 107 (N195), switching on local only
            'ft_settings'       : FTSettings,           # DEV-FileTransfer S6, local only
            'printer_settings'  : PrinterSettings,      # DEV-TNC R40 (dot matrix printer), local only
            'db_settings'       : DBSettings,           # DEV-DB R42 U2 (database, nightly job), local only
            'net_inventory_settings': NetInventorySettings,   # DEV-UserDB, PRIO 63 (Lücken-Audit B7)
            'cfg_transfer_tab'  : ConfigTransferTab,
        }
        # 1-Wire: only when the core's computer has a bus (R58: asked over the facade, not this computer)
        if self.onewire_available():
            self._win_tab.update({
                '1-Wire'        : OneWireSettings
            })
        # GPIO (L22: also without a device when pins are set up: the tab then says why GPIO is off)
        if gpio_model.show_tab(True if self.gpio_state().get('device') else None, mirror_of(self).get_gpio_cfg()):
            self._win_tab.update({
                'GPIO'          : GPIOSettings
            })

        # N131 M2: no pages of hidden GUI modules (gui/gui_modules.OWNER['page']); show_tab() then says False
        self._all_pages = dict(self._win_tab)
        self._win_tab = shown_pages(self._all_pages)
        ###############################################################

        ###########################################
        # BTN - packed first at the bottom: a tall page shrinks, it never pushes the buttons out of the window
        btn_frame = ttk.Frame(main_f, height=50)
        btn_frame.pack(side=tk.BOTTOM, expand=False, fill=tk.X, padx=10, pady=10)
        ok_btn = ttk.Button(btn_frame, text=' OK ', command=self._ok_btn)
        ok_btn.pack(side=tk.LEFT)

        save_btn = ttk.Button(btn_frame, text=get_strTab(str_key='save', lang_index=self._lang), command=self._save_btn)
        save_btn.pack(side=tk.LEFT)
        self._write_btns = (ok_btn, save_btn)     # GUI-2-176: shut while the remote login is gone
        from gui.remote_connect.remote_link import is_lost
        if is_lost(self._root_win):
            self.remote_lost(True)                  # opened while the login is gone

        abort_btn = ttk.Button(btn_frame, text=get_strTab(str_key='cancel', lang_index=self._lang), command=self._abort_btn)
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E)
        # PRIO 172 (GUI-264): a remote GUI whose pages still read this computer's config says so (no lock)
        if shows_local_config(self):
            ttk.Label(btn_frame, text=get_strTab('cfg_remote_local_note', self._lang), foreground='red',
                      wraplength=640).pack(side=tk.LEFT, padx=(16, 8))
        # GUI-323: the shown page was built before the core's values of its areas came (remote GUI under load)
        self._unread_note = ttk.Label(btn_frame, text='', foreground='red')
        self._unread_full = ''
        Tooltip(self._unread_note, lambda: self._unread_full)
        self._built_unread = {}             # page name -> areas not read from the core when it was built
        # GCV-28: an area of a built page changed in the core - the page follows, or (input) the window asks
        self._core_watch = core_changed.Watch()
        self._core_note = ttk.Label(btn_frame, text='', foreground='red', wraplength=CORE_NOTE_WRAP,
                                    name=CORE_NOTE_NAME)
        self._core_reload = ttk.Button(btn_frame, text=get_strTab('cfg_core_reload', self._lang),
                                       command=lambda: SettingsMain._reload_shown(self))

        ###########################################
        # navigation column + page area; a page is built when it is first shown
        self._tab_list = {}
        self._tabControl = settings_nav.PageStack(main_f, self._lang, on_build=self._page_built)
        self._tabControl.pack(expand=True, fill='both', padx=10, pady=(10, 0))     # R33: pages grow with the window
        self._add_pages()
        self._tabControl.select(self._start_page())
        self.after(core_changed.ROUND_MS, lambda: SettingsMain._core_round(self))

    ################################################
    def reinit_tabs(self):
        """ Rebuild all tabs from POPT_CFG (after a config import, gui/settings/cfg_transfer). """
        self._reinit_tabs()

    def _reinit_tabs(self):
        try:
            ind = self._tabControl.index(self._tabControl.select())
        except tk.TclError:
            ind = None

        # R73 (user): the view of every built page (inner tabs, the port by its id, list scrolling) comes back when
        # the page is built again - after Save the port page jumped to port 0 and its first tab
        self._views = {name: view_keep.view_of(tab) for name, tab in self._tab_list.items()}
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()
            self._tabControl.forget(strTab_name)      # built again when shown

        self._tab_list = {}
        watch = getattr(self, '_core_watch', None)
        if isinstance(watch, core_changed.Watch):
            watch.taken.clear()                     # GCV-28: every page takes its versions again when built
            watch.stale.clear()
        self._add_pages()
        if ind is not None:
            self._tabControl.select(ind)

    def cfg_reloaded(self, areas) -> bool:
        """ GUI-281: the remote GUI showed areas with factory values (the station did not answer), now their values
        came (all of a GUI round together): the pages are built again, once -> True. With unsaved input: kept
        (built on factory values, its save is refused with the hint to open the window again) -> False """
        if self.has_changes():
            logger.info(f"Settings: {', '.join(areas)} came from the station - the input stays, the window holds "
                        f"factory values")
            return False
        self._reinit_tabs()
        return True

    def apply_modules(self) -> bool:
        """ N131 M3 (GUI-2 NIT 186): the GUI modules changed while the window is open - the pages follow at once.
        A page that goes with unsaved input stays until Save, OK or Cancel (GUI-2 SOLL, KOORDINATION>PLAN-WIZARD-31),
        the monitor says so once; an unchanged page that goes and was the one shown gets the module hint. -> changed? """
        shown = shown_pages(self._all_pages)
        kept = set(self.__dict__.setdefault('_kept_pages', set()))
        for name in [n for n in self._win_tab if n not in shown]:
            if self._page_changed(name):
                if name not in kept:
                    self._root_win.sysMsg_to_monitor(get_strTab('mod_page_kept', self._lang).format(
                        get_strTab(name, self._lang).strip()))
                kept.add(name)
            else:
                kept.discard(name)
        kept &= set(self._all_pages) - set(shown)
        self._kept_pages = kept
        new = {n: f for n, f in self._all_pages.items() if n in shown or n in kept}
        if list(new) == list(self._win_tab):
            return False
        try:
            current = self._tabControl.select()
        except tk.TclError:
            current = ''
        for name in [n for n in self._win_tab if n not in new]:
            page = self._tab_list.pop(name, None)
            if page is not None and hasattr(page, 'destroy_win'):
                page.destroy_win()
            self._tabControl.remove(name)
        for name, frame in new.items():
            if name not in self._win_tab:
                self._tabControl.add_page(name, frame, self, get_strTab(str_key=name, lang_index=self._lang))
        self._win_tab = new
        self._tabControl.fill()
        if current and current not in new:
            self._tabControl.select(self._tabControl.names()[0])
            self._page_gone_hint(current)
        return True

    def _page_changed(self, name: str) -> bool:
        check = getattr(self._tab_list.get(name), 'has_changes', None)
        try:
            return bool(callable(check) and check())
        except Exception as ex:                 # cannot tell: keep it, losing input is worse
            logger.warning(f'Settings: has_changes of {name}: {ex!r}')
            return True

    def _page_gone_hint(self, page: str):
        from gui import gui_modules
        from gui.guiMain.module_hint import ModuleHint
        try:
            ModuleHint(self, gui_modules.module_of('page', page), owner=self._root_win,
                       on_show=getattr(self._root_win, 'apply_modules', None))
        except tk.TclError as ex:
            logger.warning(f'Settings: module hint: {ex}')

    def _add_pages(self):
        for strTab_name, frame in self._win_tab.items():
            self._tabControl.add_page(strTab_name, frame, self, get_strTab(str_key=strTab_name, lang_index=self._lang))
        self._tabControl.fill()

    def _page_built(self, name: str, page):
        self._tab_list[name] = page
        SettingsMain._take_unread(self, name)
        watch = getattr(self, '_core_watch', None)
        if isinstance(watch, core_changed.Watch):
            watch.take(name, mirror_of(self))
            SettingsMain._show_core_note(self)
        views = getattr(self, '_views', None)
        if views and name in views:
            view_keep.give_back(page, views.pop(name))

    def _start_page(self) -> str:
        """ the page shown last (gui_main_parm, over a restart); unknown or missing: the first """
        return settings_page(POPT_CFG.load_guiPARM_main().get(PAGE_KEY, ''), self._tabControl.names())

    def _keep_page(self):
        current = page_to_store(self._tabControl.select() if hasattr(self._tabControl, 'names') else '')
        if current and POPT_CFG.load_guiPARM_main().get(PAGE_KEY) != current:
            with cfg_tx(self) as tx:            # GUI area: written locally by the mirror (Art H)
                tx.set_guiPARM_main({PAGE_KEY: current})

    ################################################

    def get_root_gui(self):
        return self._root_win

    def gpio_state(self, fresh: bool = False) -> dict:
        """ R56: the running GPIO part as the core reports it (gpio.state: device, levels, alarm pin errors);
        {} without a core. Kept per main window (core_link.KEPT, R68); fresh: read now (the GPIO tab's update) """
        if fresh:
            core_link.fresh(self, 'gpio.state')
        state = core_link.query(self, 'gpio.state')
        return state if isinstance(state, dict) else {}

    def onewire_available(self) -> bool:
        """ R58: the core's computer has a 1-Wire bus (onewire.available); False without a core """
        return core_link.query(self, 'onewire.available') is True

    ################################################
    def _save_cfg(self):
        """ Saves every tab in one config transaction (Fern-GUI S2: one cfg.set per changed area, sent when the
        last tab is done); returns the name of the first tab with input errors ('' = none). The window redraws
        what depends on the new config once the core answered (_after_saved). """
        with cfg_tx(self) as tx:
            error_tab, reinit_tr, set_tag = SettingsMain._save_tabs(self)
            tx.on_done(lambda failed: SettingsMain._after_saved(self, failed, reinit_tr, set_tag))
        return error_tab

    def _after_saved(self, failed: list, reinit_tr: bool, set_tag: bool):
        """ the core took the transaction over (or refused parts of it: failed) """
        watch = getattr(self, '_core_watch', None)
        if isinstance(watch, core_changed.Watch):                   # GCV-28: the own save is no change in the core
            watch.saved({a for name in self._tab_list for a in core_changed.areas_of(name)}, mirror_of(self))
        unknown = unknown_of(failed)        # PRIO 98 (fern_gui.md 5.2a): no answer - not "failed", read again
        # GCV-13: the station holds other values than the window read (cfg.patch expect) - nothing was written;
        # the areas are read again and the pages built again on them (GUI-323 covers them until they came)
        conflict = sorted({str(what) for what, error in failed if CONFLICT_MARK in str(error) and what not in unknown})
        failed = [(what, error) for what, error in failed if str(what) not in conflict]
        if conflict:
            SettingsMain._conflict(self, conflict)
        refused = sorted({str(what) for what, _error in failed if what not in unknown})
        for key, names in (('cfg_settings_not_saved', refused), ('cfg_result_unknown', unknown)):
            if names:
                self._root_win.sysMsg_to_monitor(get_strTab(key, self._lang).format(', '.join(names)))
        alive = True
        exists = getattr(self, 'winfo_exists', None)
        try:
            alive = bool(exists()) if callable(exists) else True
        except Exception:               # TclError: closed with OK meanwhile
            alive = False
        if refused:
            SettingsMain._say_refused(self, failed, unknown, alive)
        if reinit_tr or unknown or conflict:   # New Station | Station deleted | PRIO 98: forgot unknown areas
            if alive:
                self._reinit_tabs()
            self._root_win.tabbed_sideFrame.update_mon_port_id()
        if set_tag:
            self._root_win.set_text_tags()

    REFUSED_LINES = 12          # areas shown in the message; the monitor line names all of them
    REFUSED_REASON = 160        # characters of one reason

    @staticmethod
    def refused_text(failed, unknown=()) -> str:
        """ PRIO 98 (R71 #6, never a silent loss of a save): one line per refused area or command with the
        core's reason (core_only, remote_system, a local field, a check), each once, in order """
        lines, seen = [], set()
        for what, error in failed or ():
            if what in unknown or what in seen:
                continue
            seen.add(what)
            reason = ' '.join(str(error or '').split())[:SettingsMain.REFUSED_REASON]
            lines.append(f'{what}: {reason}' if reason else str(what))
        more = len(lines) - SettingsMain.REFUSED_LINES
        lines = lines[:SettingsMain.REFUSED_LINES] + ([f'+ {more}'] if more > 0 else [])
        return '\n'.join(lines)

    def _conflict(self, areas):
        mirror = mirror_of(self)
        again = getattr(mirror, 'read_again', None)
        if callable(again):
            again(areas)
        text = get_strTab('cfg_conflict_reload', self._lang).format(areas=', '.join(areas))
        self._root_win.sysMsg_to_monitor(text)
        try:
            messagebox.showwarning(get_strTab('settings', self._lang), text, parent=self)
        except Exception as ex:     # noqa: BLE001  no Tk (tests, closed): the monitor line stays
            logger.warning(f'Settings: conflict not shown: {ex!r}')

    def _say_refused(self, failed, unknown, alive: bool):
        """ the refusal where the user looks: a warning over the settings window (or the main window once it
        was closed with OK) - the monitor line alone was easy to miss, a remote save looked saved """
        text = get_strTab('cfg_settings_refused', self._lang).format(SettingsMain.refused_text(failed, unknown))
        parent = self if alive else getattr(self._root_win, 'main_win', None)
        try:
            messagebox.showwarning(get_strTab('settings', self._lang), text, parent=parent)
        except Exception as ex:     # noqa: BLE001  no Tk (tests, quit): the monitor line stays
            logger.warning(f'Settings: refusal not shown: {ex!r}')

    # ---- KOORDINATION>GUI-323 (GCV-12, GCV-9): a page without the core's values is not saved
    def _take_unread(self, name: str):
        """ the areas of a page just built that the remote copy did not hold yet (it shows factory values) """
        unread = getattr(self, '_built_unread', None)
        if unread is None:
            unread = self._built_unread = {}
        page = REMOTE_PAGES.get(name)
        mirror = mirror_of(self)
        if page is not None and page.kind != 'gui':
            mirror.settle(page.areas)       # GCV-23: a page that read by a query of its own (one place for all)
        missing = mirror.unread(page.areas) if page is not None and page.kind != 'gui' else []
        if missing:
            unread[name] = missing
            logger.info(f"Settings: page {name} built before the core's {', '.join(missing)} came - not saved")
            # GCV-20: no factory values shown as the core's - the page is covered (refused for the role: for good)
            key = 'cfg_page_admin_only' if mirror.refused(missing) else 'cfg_page_unread_note'
            SettingsMain._cover(self, name, key, missing)
        else:
            unread.pop(name, None)
        SettingsMain._show_unread(self)
        if missing and not getattr(self, '_unread_round_on', False):
            self._unread_round_on = True
            self.after(UNREAD_ROUND_MS, lambda: SettingsMain._unread_round(self))

    def _cover(self, name: str, key: str, areas):
        """ a cover over the page with the reason: its widgets (factory values) stay hidden until it is built again """
        page = self._tab_list.get(name)
        if page is None or not hasattr(page, 'winfo_exists'):
            return
        try:
            cover = ttk.Frame(page)
            cover.place(relx=0, rely=0, relwidth=1, relheight=1)
            # named as the note of the other windows (gui/guiMain/unread_note.NOTE_NAME): the P176 comparison knows it
            ttk.Label(cover, text=get_strTab(key, self._lang).format(areas=', '.join(areas)), foreground='red',
                      wraplength=COVER_WRAP, justify='center', name='gcv20_unread_note').place(
                relx=0.5, rely=0.3, anchor='center')
            cover.lift()
        except tk.TclError:
            pass                            # the page went meanwhile: nothing to cover

    def _core_round(self):
        """ GCV-28: the areas of the built pages changed in the core: a page without input follows at once """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        watch = self._core_watch
        for name in [n for n in watch.taken if n not in self._tab_list]:
            watch.forget(name)                  # the page went (modules)
        changed = watch.look(mirror_of(self), skip=set(getattr(self, '_built_unread', {})))
        for name, areas in changed.items():
            if core_changed.page_input(self._tab_list.get(name)) is False:
                logger.info(f"Settings: {', '.join(areas)} changed in the core - page {name} built again")
                SettingsMain._rebuild_page(self, name)
            else:
                if name not in watch.stale:
                    logger.info(f"Settings: {', '.join(areas)} changed in the core - page {name} holds input, "
                                f"the window asks")
                watch.stale[name] = sorted(set(watch.stale.get(name, ())) | set(areas))
        SettingsMain._show_core_note(self)
        self.after(core_changed.ROUND_MS, lambda: SettingsMain._core_round(self))

    def _rebuild_page(self, name: str):
        """ build one page again on the config as it is now (its view comes back) """
        page = self._tab_list.pop(name, None)
        self._core_watch.forget(name)
        if page is None:
            return
        views = self.__dict__.setdefault('_views', {})
        views[name] = view_keep.view_of(page)
        shown = self._tabControl.select() == name
        if hasattr(page, 'destroy_win'):
            page.destroy_win()
        self._tabControl.forget(name)           # built again when shown
        if shown:
            self._tabControl.select(name)

    def _reload_shown(self):
        """ the button of the note: the shown page again on the core's values (its input goes) """
        name = self._tabControl.select() or ''
        if name in self._core_watch.stale:
            SettingsMain._rebuild_page(self, name)
        SettingsMain._show_core_note(self)

    def _show_core_note(self):
        note, button = getattr(self, '_core_note', None), getattr(self, '_core_reload', None)
        if note is None:
            return
        areas = self._core_watch.stale.get(self._tabControl.select() or '')
        try:
            if areas:
                note.configure(text=get_strTab('cfg_core_changed_note', self._lang).format(areas=', '.join(areas)))
                if not note.winfo_manager():
                    button.pack(side=tk.RIGHT, padx=(8, 8))
                    note.pack(side=tk.RIGHT, padx=(16, 0))
            elif note.winfo_manager():
                note.configure(text='')
                note.pack_forget()
                button.pack_forget()
        except tk.TclError:
            pass                            # closed meanwhile

    def _show_unread(self):
        note = getattr(self, '_unread_note', None)
        if note is None:
            return
        missing = getattr(self, '_built_unread', {}).get(self._tabControl.select() or '')
        try:
            if missing:
                note.configure(text=get_strTab('cfg_page_unread_short', self._lang))
                self._unread_full = get_strTab('cfg_page_unread_note', self._lang).format(areas=', '.join(missing))
                if not note.winfo_manager():
                    note.pack(side=tk.LEFT, padx=(16, 8))
            elif note.winfo_manager():
                note.configure(text='')
                note.pack_forget()
        except tk.TclError:
            pass                            # closed meanwhile: nothing to show

    def _unread_round(self):
        """ once their values came: the pages built without them are built again, unless they hold input """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        unread = getattr(self, '_built_unread', {})
        mirror = mirror_of(self)
        came = [name for name, areas in unread.items() if not mirror.unread(areas)]
        if came and not any(SettingsMain._page_changed(self, name) for name in came):
            for name in came:
                unread.pop(name, None)
            self._reinit_tabs()             # the views come back (view_keep); built pages take their state again
        SettingsMain._show_unread(self)
        if unread:
            self.after(UNREAD_ROUND_MS, lambda: SettingsMain._unread_round(self))
        else:
            self._unread_round_on = False

    def _save_tabs(self):
        """ save_config of every built tab -> (first tab with errors, tabs need a redraw, text tags changed) """
        reinit_tr       = False
        set_tag         = False
        error_tab       = ''
        unread = getattr(self, '_built_unread', {})
        skipped = [name for name in self._tab_list if unread.get(name)]
        # GCV-45 (Testwache 471): a skipped page that holds input loses it - _save_btn says so, no praise
        self._lost_pages = [name for name in skipped if _holds_input(self._tab_list.get(name))]
        if skipped:
            self._root_win.sysMsg_to_monitor(get_strTab('cfg_page_unread_skipped', self._lang).format(
                pages=', '.join(get_strTab(name, self._lang).strip() for name in skipped)))
        for strTab_name, tab in self._tab_list.items():
            if not (hasattr(tab, 'save_config')) or strTab_name in skipped:
                continue
            saved = tab.save_config()
            if getattr(tab, 'errors', None) and not error_tab:
                error_tab = strTab_name
            if saved:
                # FIXME: Keine sysMSG für änderung d. Station-Settings. (Nur neue o geänderte Calls werden returned)
                self._root_win.sysMsg_to_monitor(
                    get_strTab('setting_saved', self._lang).format(get_strTab(strTab_name, self._lang))
                )
                if strTab_name in ['stat_settings', 'port']:
                    set_tag   = True
                    reinit_tr = True
                if strTab_name in ['general_settings']:
                    set_tag      = True

        return error_tab, reinit_tr, set_tag

    def show_tab(self, key: str) -> bool:
        """ bring a page to the front, built if needed (PRIO 36: web icon -> 'web_settings') """
        if key not in self._win_tab:
            return False
        self._tabControl.select(key)
        return True

    def page(self, key: str):
        """ the page of key, built if needed (None: no such page) """
        return self._tabControl.page(key) if key in self._win_tab else None

    def _show_error_tab(self, error_tab: str):
        """ Input errors: stay open, show the tab and say so in the monitor. """
        tab = self._tab_list.get(error_tab)         # a page with errors is built; by name if not
        if tab is not None or error_tab in getattr(self, '_win_tab', {}):
            self._tabControl.select(tab if tab is not None else error_tab)
        self._root_win.sysMsg_to_monitor(
            get_strTab('cfg_settings_not_saved', self._lang).format(get_strTab(error_tab, self._lang).strip()))

    def has_changes(self) -> bool:
        """ True when a tab that can tell (has_changes) has unsaved changes. """
        for tab in self._tab_list.values():
            check = getattr(tab, 'has_changes', None)
            if callable(check) and check():
                return True
        return False

    ################################################
    def _ok_btn(self):
        """ OK = save and close (user decision, DEV-Config K7). With input errors the window stays open. """
        if self._save_btn():
            self.destroy_win()

    def remote_lost(self, lost: bool):
        """ GUI-2-176 (remote_link hook): OK and Save shut while the login is gone, open again after the new one """
        for btn in getattr(self, '_write_btns', ()):
            try:
                btn.state(['disabled'] if lost else ['!disabled'])
            except tk.TclError:
                pass                    # the window is closing

    def _save_btn(self) -> bool:
        from gui.remote_connect.remote_link import is_lost
        if is_lost(self._root_win):
            self._root_win.sysMsg_to_monitor(get_strTab('rcon_save_lost', self._lang))
            return False                        # GUI-2-176: nothing goes to a core that is not there
        if shows_local_config(self) and not messagebox.askyesno(
                title=get_strTab('settings', self._lang), message=get_strTab('cfg_remote_local_ask', self._lang),
                parent=self):
            return False                        # PRIO 172: nothing written
        error_tab = self._save_cfg()    # cfg.set saves soon (core; port files too), the GUI does not wait
        if error_tab:
            self._show_error_tab(error_tab)
            return False
        lost = getattr(self, '_lost_pages', None) or []
        if lost:
            # GCV-45: input on a page whose core values were not read was not saved - a dialog in the window (not
            # only the monitor line), no praise, the window stays open (OK does not close it)
            pages = ', '.join(get_strTab(name, self._lang).strip() for name in lost)
            messagebox.showwarning(get_strTab('settings', self._lang),
                                   get_strTab('cfg_page_unread_lost', self._lang).format(pages=pages), parent=self)
            return False
        self._root_win.sysMsg_to_monitor(lob_gen(self._lang))
        if getattr(self, '_kept_pages', None):
            self.apply_modules()                # saved: pages of hidden modules kept for their input may go now
        return True

    def _abort_btn(self):
        """ Cancel asks first when a tab reports unsaved changes. """
        if self.has_changes() and not messagebox.askyesno(
                get_strTab('cancel', self._lang).strip(), get_strTab('cfg_discard_changes', self._lang), parent=self):
            return
        self._root_win.sysMsg_to_monitor(get_strTab('hin2', self._lang))
        self.destroy_win()

    def destroy_win(self):
        self._keep_page()
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()

        self._root_win.toplevel_manager.settings_win = None
        self.destroy()
