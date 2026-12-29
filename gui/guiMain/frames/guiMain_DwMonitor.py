"""Direwolf monitor in the monitor PanedWindow of the main window (R40, user decision: variant B; sketch
DEV-Direwolf/planung/DW_MONITOR_SKIZZE.md). DEV-GUI owns the placement, DEV-Direwolf the view and its model.

A FoldPane (gui_classes/guiCL_pane) between the text monitor and the table monitor, folded by default: a grip of one
line with the state of the chosen instance. The pane is only there while a port uses a managed program
(parm_ext_instance): without Direwolf the monitor keeps every pixel. Open/closed and the height are saved in the
guiMain block (CFG_OPEN, CFG_HEIGHT); the view saves its own keys (gui_parm_dwmon_instance/_lines).
The view polls with after() in the Tk thread and never controls a process (P-11). No keyboard shortcut.
"""
import importlib.util
import tkinter as tk
import tkinter.font as tkfont

from cfg.logger_config import logger
from gui.gui_classes.guiCL_pane import FoldPane
from gui.guiMain.ui_access import channel_snap

CFG_OPEN = 'gui_parm_dwmon_open'
CFG_HEIGHT = 'gui_parm_dwmon_height'
HEIGHT_DEFAULT = 110            # px: head line and about four text lines (sketch §7)
MIN_HEIGHT = 100
TEXT_MIN_LINES = 6              # the text monitor above keeps at least these lines (sketch §7)
PRESENCE_MS = 5000              # how often the port config is checked for a managed program
VIEW_MODULE = 'gui.guiMain.dw_monitor_view'


def has_view() -> bool:
    """ the view of DEV-Direwolf is there (feature/direwolf merged) """
    try:
        return importlib.util.find_spec(VIEW_MODULE) is not None
    except (ImportError, ValueError):
        return False


def uses_managed_program(port_cfgs) -> bool:
    """ a port runs a program PoPT manages (Direwolf): only then the monitor gets the pane """
    for cfg in (port_cfgs or {}).values():
        if isinstance(cfg, dict) and cfg.get('parm_ext_instance'):
            return True
    return False


class DwMonitorHost:
    """ the pane and the view in _mon_pw; index: the place of the pane (1 = below the text monitor) """

    def __init__(self, gui, pw, text_widget, get_port_cfgs, get_manager, tr, gui_cfg: dict, index: int = 1):
        self._gui = gui
        self._pw = pw
        self._index = index
        self._get_port_cfgs = get_port_cfgs
        self._shown = False
        self._job = None
        self.view = None
        self.pane = FoldPane(pw, title=tr('dwmon_title'), opened=bool(gui_cfg.get(CFG_OPEN, False)),
                             height=int(gui_cfg.get(CFG_HEIGHT, HEIGHT_DEFAULT) or HEIGHT_DEFAULT),
                             min_height=MIN_HEIGHT, give='above', other_min=self._text_min(text_widget),
                             too_small=tr('mpane_too_small'))
        from gui.guiMain.dw_monitor_view import DwMonitorView
        self.view = DwMonitorView(self.pane.body, get_manager=get_manager, get_port_cfgs=get_port_cfgs, text=tr,
                                  get_current_port=self._current_port, gui_cfg=gui_cfg,
                                  on_grip=lambda text, colour: self.pane.set_info(text, fg=colour))
        self.view.pack(fill='both', expand=True)
        self.pane.attached()
        self.update_presence()
        self.view.start()

    @staticmethod
    def _text_min(text_widget) -> int:
        try:
            font = tkfont.nametofont(str(text_widget.cget('font')))
        except (tk.TclError, ValueError):
            try:
                font = tkfont.Font(root=text_widget, font=text_widget.cget('font'))
            except tk.TclError:
                return 100
        return font.metrics('linespace') * TEXT_MIN_LINES + 8

    def _current_port(self):
        try:
            row = channel_snap(self._gui, self._gui.channel_index)       # S2: snapshot 'channels'
            return row.get('port_id') if row else None
        except Exception:       # GUI starting or closing: no current port
            return None

    def update_presence(self):
        """ show the pane while a port uses a managed program, else take it out of the PanedWindow """
        try:
            want = uses_managed_program(self._get_port_cfgs())
        except Exception:       # port config being saved: try again next time
            want = self._shown
        try:
            if want and not self._shown:
                index = min(self._index, len(self._pw.panes()))
                self._pw.insert(index, self.pane, weight=0)
                self._shown = True
            elif not want and self._shown:
                self._pw.forget(self.pane)
                self._shown = False
        except tk.TclError:
            pass
        try:
            self._job = self.pane.after(PRESENCE_MS, self.update_presence)
        except tk.TclError:
            self._job = None

    @property
    def shown(self) -> bool:
        return self._shown

    def save(self, gui_cfg: dict):
        gui_cfg[CFG_OPEN] = bool(self.pane.is_open)
        gui_cfg[CFG_HEIGHT] = int(self.pane.height)
        if self.view is not None:
            self.view.save(gui_cfg)

    def refit(self):
        """ after the sash positions of the monitor were restored """
        if self._shown:
            self.pane.refit()

    def set_tags(self):
        if self.view is not None:
            self.view.set_tags()

    def stop(self):
        if self._job is not None:
            try:
                self.pane.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self.view is not None:
            self.view.stop()


def build(gui, pw, text_widget, gui_cfg: dict, tr):
    """ DwMonitorHost or None (view not there yet, or any error: the main window must start anyway)
        P172 S5 (KOORDINATION>DIREWOLF-45): the ports come from the main window's CfgMirror - the station's, never
        this computer's config. The remote GUI has no core of its own (SECURITY-449: no popt_handler): there the
        state and the log of the programs come from the station over the query ext.instance (admin; the core masks
        secrets and, without a gate, addresses - KOORDINATION>DIREWOLF-49, SECURITY>DIREWOLF-35) """
    if not has_view():
        return None
    try:
        from gui.guiMain.ui_access import mirror_of
        get_port_cfgs = mirror_of(gui).get_port_CFGs
        handler = getattr(gui, '_popt_handler', None)
        if handler is not None:
            get_manager = handler.get_ext_process
        else:
            get_port_cfgs = _admin_only(gui, get_port_cfgs)
            source = _remote_source(gui, get_port_cfgs)
            get_manager = lambda: source        # noqa: E731
        return DwMonitorHost(gui, pw, text_widget, get_port_cfgs, get_manager, tr, gui_cfg)
    except Exception:
        logger.exception('GUI: Direwolf monitor not built')
        return None


def _is_admin(gui) -> bool:
    """ ext.instance and cfg.get are admin: below it the remote monitor asks nothing """
    from gui.guiMain.ui_access import client_of
    return getattr(client_of(gui), 'role', '') == 'admin'


def _admin_only(gui, get_port_cfgs):
    """ the remote GUI's ports for the monitor: below admin none - the mirror would ask the station for the port area
        (cfg.get, admin) at every read, blocking and refused (an operator or viewer login lost its connection) """
    def read():
        return get_port_cfgs() if _is_admin(gui) else {}
    return read


def _remote_source(gui, get_port_cfgs):
    """ the stand-in of the ExtProcessManager in the remote GUI: ext.instance without waiting (Tk thread) """
    from gui.guiMain.dw_monitor_remote import RemoteDwSource
    from gui.guiMain.ui_access import core_query_async

    def ask(query, done, /, **args):        # args hold name= (the instance)
        return core_query_async(gui, query, done, **args)
    return RemoteDwSource(ask, get_port_cfgs, allowed=lambda: _is_admin(gui))
