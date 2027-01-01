"""
R83 GCV-4 (KOORDINATION): the remote GUI's menu entry Connections > 'Release ports (start block) ...'. The core
(b0d10fa53) lets port.unblock_all from the net through only for an admin with gui.remote_system; while the start
block of --start-blocked holds, only with confirm=True (else the refusal 'ports held closed by --start-blocked:
release them only with confirm'). It then releases as the console's --release-ports, with its own audit line
(ports_release_remote) and a notice at the station.

- the entry only in a remote window (menubar_model.REMOTE_WINDOW_ONLY), the local window keeps its way (console
  --release-ports, the station's own GUI);
- greyed for operator / viewer and without gui.remote_system: the reason stands in the label (a disabled menu
  entry shows no tooltip on every system - as 'close GUI only');
- the dialog warns that the station takes connections afterwards; 'Release' sends confirm=True, the answer of the
  core goes to the monitor as a system line (sent / released / refused with the core's reason).
"""
import tkinter as tk
from tkinter import ttk

from gui.guiMain import ui_access

WRAP = 460
COMMAND = 'port.unblock_all'


def entry_key(admin: bool, remote_system: bool) -> str:
    """ the label of the menu entry: active, or the reason why it is grey """
    if not admin:
        return 'port_release_off_role'
    if not remote_system:
        return 'port_release_off_system'
    return 'port_release_menu'


def allowed(owner) -> tuple:
    """ (admin, remote_system) of this remote GUI's login """
    from gui.guiMain.chan_mine import remote_system_on
    client = ui_access.client_of(owner)
    session = getattr(owner, 'remote_session', None)
    role = getattr(session, 'role', None) or getattr(client, 'role', '')
    return role == 'admin', remote_system_on(owner)


def release(owner, monitor) -> int:
    """ port.unblock_all(confirm=True) to the core; monitor(line) gets the result -> the job id, 0 if not sent """
    tr = owner._getTabStr

    def done(ok, error=''):
        monitor(tr('port_release_done') if ok else tr('port_release_failed').format(error or '?'))
    job, why = ui_access.core_call_then_try(owner, COMMAND, done, confirm=True)
    if job:
        monitor(tr('port_release_sent'))
    else:
        monitor(tr('port_release_failed').format(why or '?'))
    return job


class PortReleaseDialog(tk.Toplevel):
    def __init__(self, gui, tr):
        """ gui: the main window (main_win, sysMsg_to_monitor, the client); tr(key) -> text """
        tk.Toplevel.__init__(self, gui.main_win)
        self._gui = gui
        self._tr = tr
        self.title(tr('port_release_title'))
        self.transient(gui.main_win)
        self.resizable(False, False)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        page = ttk.Frame(self, padding=10)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        self.warn = ttk.Label(page, wraplength=WRAP, justify=tk.LEFT, font='TkHeadingFont')
        self.warn.grid(row=0, column=0, sticky='w')
        from gui.settings.port_settings.common import show_state
        show_state(self.warn, 'down', tr('port_release_warn'))
        self.text = ttk.Label(page, text=tr('port_release_text'), wraplength=WRAP, justify=tk.LEFT)
        self.text.grid(row=1, column=0, sticky='w', pady=(8, 0))
        btns = ttk.Frame(page)
        btns.grid(row=2, column=0, sticky='e', pady=(12, 0))
        self.btn_ok = ttk.Button(btns, text=tr('port_release_ok'), command=self.confirm)
        self.btn_ok.pack(side=tk.LEFT)
        self.btn_cancel = ttk.Button(btns, text=tr('cancel'), command=self.close)
        self.btn_cancel.pack(side=tk.LEFT, padx=(8, 0))
        self.btn_cancel.focus_set()             # the safe button first: Return does not release

    def confirm(self) -> int:
        monitor = getattr(self._gui, 'sysMsg_to_monitor', None)
        job = release(self._gui, monitor if callable(monitor) else (lambda _line: None))
        self.close()
        return job

    def close(self):
        closed = getattr(self._gui, 'port_release_closed', None)
        if callable(closed):
            closed()
        try:
            self.destroy()
        except tk.TclError:
            pass                # closed with the main window
