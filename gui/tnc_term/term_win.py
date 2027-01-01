"""
TNC terminal window ('tnc_term', PRIO 35): operate the TF terminal of a TNC2-EMU port inside PoPT.
All logic is in the Tk free TermModel (gui/tnc_term/term_model.py, targets: targets.py); this window only polls
it from the Tk main loop (thread rule of gui/guiToplevelBase.py). Opened with open_tnc_term(): Tools menu and button on the
TNC2-EMU port settings page (both via the shared files, hook berichte/PRIO35_TERM_HOOK.diff, round 22).
"""
import tkinter as tk
from tkinter import ttk
from tkinter import scrolledtext
from tkinter.messagebox import askokcancel

from cfg.logger_config import logger
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui.guiToplevelBase import PoPTToplevel, theme_scrolled_text
from gui.settings.port_settings.common import show_state, state_color, text_colors
from gui.tnc_term.remote import RemoteTargets
from gui.tnc_term.tf_commands import esc_look
from gui.tnc_term.term_model import TermModel, MAX_LINES
from gui.gui_classes.guiCL_wrap import follow_wrap

POLL_MS = 50
POLL_IDLE_MS = 250          # not connected: only the port list may change (review GUI>TNC-2)
WAIT_KEYS = ('t2e_term_full', 't2e_term_no_host', 't2e_term_no_kiss')     # hints: input refused
DOWN_KEYS = ('t2e_term_busy', 't2e_term_stopped', 't2e_term_closed', 't2e_term_lend_failed', 't2e_term_serial_lost',
             't2e_term_return_failed')
MANAGER_ATTR = 'tnc_term_win'
HELP_TOPIC = 'tncterm'          # data/help/<lang>/topics/tncterm.txt (DIREWOLF-73)


def _help_text(lang) -> str:
    try:
        from gui.msgcenter.signature_win import help_text
        return help_text(lang, HELP_TOPIC)
    except ImportError:
        return ''


def open_tnc_term(root_win, port_id=None):
    """ Open the window (or bring the open one up), optionally on a port. """
    manager = getattr(root_win, 'toplevel_manager', None)
    win = getattr(manager, MANAGER_ATTR, None) if manager is not None else None
    if win is None:
        win = TncTermWin(root_win)
    else:
        try:
            win.lift()
        except tk.TclError:
            win = TncTermWin(root_win)
    if port_id is not None:
        win.choose_port(port_id)
    return win


class TncTermWin(PoPTToplevel):
    def __init__(self, root_win, model: TermModel = None):
        super().__init__(root_win, size=(800, 480), manager_attr=MANAGER_ATTR)   # 760 cut the top row (RU, +10 %)
        self.title(self._getTabStr('t2e_term_title'))
        self.minsize(460, 260)
        get_ui = getattr(root_win, 'get_ui_client', None)          # R62b: the core only through tncterm.*
        self._model = model or TermModel(RemoteTargets(get_ui() if callable(get_ui) else None))
        self._after_id = None
        self._closed = False
        self._port_ids = []
        self._shown = None              # last state put on the widgets (review GUI>TNC-2: no 50 ms rebuild)
        self._build()
        self._refresh_ports()
        self._update_state()
        self._after_id = self.after(POLL_MS, self._poll)

    # ------------------------------------------------------------------ widgets
    def _build(self):
        tab = self._getTabStr
        top = ttk.Frame(self)
        top.pack(fill='x', padx=6, pady=4)
        ttk.Label(top, text=tab('t2e_term_port')).pack(side='left')
        self._port_var = tk.StringVar(self)
        self._port_box = ttk.Combobox(top, textvariable=self._port_var, state='readonly', width=22,
                                      postcommand=self._refresh_ports)
        self._port_box.pack(side='left', padx=4)
        self._conn_btn = ttk.Button(top, text=tab('t2e_term_connect'), command=self._on_connect)
        self._conn_btn.pack(side='left', padx=4)
        ttk.Label(top, text=tab('t2e_term_channel')).pack(side='left', padx=(12, 0))
        self._ch_var = tk.StringVar(self, value='0')
        self._ch_box = ttk.Combobox(top, textvariable=self._ch_var, state='disabled', width=4)
        self._ch_box.pack(side='left', padx=4)
        self._ch_box.bind('<<ComboboxSelected>>', lambda _e: self._on_channel())
        for name in ('Q', 'S', 'R'):              # packed from the right: shows ^R ^S ^Q
            ttk.Button(top, text=f'^{name}', width=4,
                       command=lambda n=name: self._model.send_ctrl(n) or self._update_state()
                       ).pack(side='right', padx=1)

        # PRIO 35d: watch the host mode of a port (read only, off by default, memory only)
        tap_row = ttk.Frame(self)
        tap_row.pack(fill='x', padx=6, pady=(0, 4))
        self._tap_var = tk.BooleanVar(self, value=False)
        self._tap_box = ttk.Checkbutton(tap_row, text=tab('t2e_term_tap'), variable=self._tap_var,
                                        command=self._on_tap)
        self._tap_box.pack(side='left')
        Tooltip(self._tap_box, tab('t2e_term_tap_tip'))
        self._polls_var = tk.BooleanVar(self, value=True)
        polls = ttk.Checkbutton(tap_row, text=tab('t2e_term_tap_polls'), variable=self._polls_var,
                                command=self._on_tap_polls)
        polls.pack(side='left', padx=(12, 0))
        Tooltip(polls, tab('t2e_term_tap_polls_tip'))

        self._text = scrolledtext.ScrolledText(self, wrap='char', height=12, state='disabled', font='TkFixedFont')
        theme_scrolled_text(self._text)
        fg, bg, _cursor = text_colors(self)
        self._text.configure(foreground=fg, background=bg)
        self._text.pack(fill='both', expand=True, padx=6)

        self._text.tag_configure('popt_hint', foreground=state_color(self._text, 'wait'))

        entry = ttk.Frame(self)
        entry.pack(fill='x', padx=6, pady=4)
        # DIREWOLF-73: ESC is a clear switch - amber with 'ESC ▸' while on, and the input line gets an amber frame
        # (tk widgets: their colours are the same in every theme); off it has the colours of the theme
        self._esc_var = tk.BooleanVar(self, value=False)
        self._esc_btn = tk.Checkbutton(entry, text=tab('t2e_term_esc'), variable=self._esc_var, indicatoron=False,
                                       width=6, borderwidth=2, font='TkFixedFont', takefocus=False)
        self._esc_btn.pack(side='left', padx=(0, 4))
        self._entry_var = tk.StringVar(self)
        self._entry_frame = tk.Frame(entry, highlightthickness=2, borderwidth=0)
        self._entry_frame.pack(side='left', fill='x', expand=True)
        self._entry = ttk.Entry(self._entry_frame, textvariable=self._entry_var, font='TkFixedFont')
        self._entry.pack(fill='x', expand=True)
        self._esc_var.trace_add('write', lambda *_a: self._show_esc())
        self._entry.bind('<Return>', lambda _e: self._on_send())
        self._entry.bind('<KP_Enter>', lambda _e: self._on_send())
        self._entry.bind('<Escape>', lambda _e: self._esc_var.set(not self._esc_var.get()))
        self._entry.bind('<Up>', lambda _e: self._history(self._model.history.prev()))
        self._entry.bind('<Down>', lambda _e: self._history(self._model.history.next()))
        for name in ('r', 's', 'q', 'R', 'S', 'Q'):          # upper case too: Caps Lock
            self._entry.bind(f'<Control-{name}>', lambda _e, n=name.upper(): self._ctrl(n))
        ttk.Button(entry, text=tab('t2e_term_send'), command=self._on_send).pack(side='left', padx=(4, 0))

        # DIREWOLF-73: the ESC hint stays (its own line), the state below it; 'Commands ...' opens the TF list
        hint_row = ttk.Frame(self)
        hint_row.pack(fill='x', padx=6)
        HelpButton(hint_row, lambda: _help_text(self._gui_lang()), title=tab('t2e_term_title')).pack(side='right',
                                                                                                padx=(4, 0))
        ttk.Button(hint_row, text=tab('t2e_term_cmds_btn'), command=self.open_commands).pack(side='right')
        self._esc_hint = ttk.Label(hint_row, text=tab('t2e_term_esc_hint'))
        self._esc_hint.pack(side='left', fill='x', expand=True)
        follow_wrap(self._esc_hint, (self._esc_hint,), lambda w: max(w, 100), add=None)
        self._state_label = ttk.Label(self, text='')
        self._state_label.pack(fill='x', padx=6, pady=(0, 4))
        self._cmd_dialog = None
        self._show_esc()
        self._entry.focus_set()

    def _show_esc(self):
        fg, bg, _cursor = text_colors(self)
        look = esc_look(self._esc_var.get(), fg, ttk.Style(self).lookup('TButton', 'background') or bg)
        try:
            self._esc_btn.configure(text=look['text'], foreground=look['fg'], background=look['bg'],
                                    selectcolor=look['bg'], activeforeground=look['fg'],
                                    activebackground=look['bg'], relief=look['relief'], offrelief=look['relief'])
            self._entry_frame.configure(highlightbackground=look['frame'], highlightcolor=look['frame'],
                                        background=look['frame'])
        except tk.TclError:
            pass

    def open_commands(self):
        """ DIREWOLF-73: the dialog with the TF commands (Tab. 5); a double click puts one into the input line """
        from gui.tnc_term.cmd_dialog import TfCommandsDialog
        dialog = self._cmd_dialog
        if dialog is not None and dialog.alive():
            dialog.top.lift()
            return dialog
        self._cmd_dialog = TfCommandsDialog(self, self._getTabStr, self.insert_command)
        return self._cmd_dialog

    def insert_command(self, command: str):
        """ a command from the dialog: ESC on, the command in the input line, ready for its value """
        self._esc_var.set(True)
        self._entry_var.set(command)
        self._entry.icursor('end')
        self._entry.focus_set()

    # ------------------------------------------------------------------ actions
    def choose_port(self, port_id):
        self._refresh_ports()
        if port_id in self._port_ids:
            self._port_box.current(self._port_ids.index(port_id))
            if not self._model.connected or self._model.port_id != port_id:
                self._on_connect()

    def _refresh_ports(self):
        ports = self._model.ports()
        self._port_ids = [pid for pid, _label in ports]
        tab = self._getTabStr
        # PRIO 45d: a label may be (text key, args) (stopped serial port)
        self._port_box.configure(values=[label if isinstance(label, str) else tab(label[0]).format(*label[1])
                                         for _pid, label in ports])
        if self._model.connected and self._model.port_id in self._port_ids:
            self._port_box.current(self._port_ids.index(self._model.port_id))
        elif ports and self._port_box.current() < 0:
            self._port_box.current(0)

    def _selected_port(self):
        index = self._port_box.current()
        return self._port_ids[index] if 0 <= index < len(self._port_ids) else None

    def _on_connect(self):
        if self._model.connected:
            self._model.disconnect()
        else:
            port_id = self._selected_port()
            if port_id is None:
                self._model.message = ('t2e_term_no_ports', ())
            elif self._confirmed(port_id):
                self._model.connect(port_id)
        self._update_state()

    def _confirmed(self, port_id) -> bool:
        """ PRIO 35c/45c: an exclusive target (real TNC) takes the device away from PoPT, ask first (Cancel) """
        question = self._model.confirm_text(port_id)
        if not question:
            return True
        key, args = question
        return askokcancel(self._getTabStr('t2e_term_title'), self._getTabStr(key).format(*args),
                           default='cancel', parent=self)

    def _on_tap(self):
        model = self._model
        if self._tap_var.get():
            port_id = self._selected_port()
            if port_id is None or not model.start_tap(port_id, hide_polls=self._polls_var.get()):
                self._tap_var.set(False)
                if port_id is None:
                    model.message = ('t2e_term_no_ports', ())
        else:
            model.stop_tap()
            self._clear_text()          # host mode data can hold user texts: nothing stays on the screen
        self._update_state()

    def _on_tap_polls(self):
        self._model.trace.hide_polls = bool(self._polls_var.get())

    def _clear_text(self):
        self._text.configure(state='normal')
        self._text.delete('1.0', 'end')
        self._text.configure(state='disabled')

    def _on_channel(self):
        try:
            self._model.select_channel(int(self._ch_var.get()))
        except ValueError:
            pass
        self._update_state()

    def _on_send(self):
        if self._model.send_line(self._entry_var.get(), command=self._esc_var.get()):
            self._entry_var.set('')
            self._esc_var.set(False)
        self._update_state()
        return 'break'

    def _ctrl(self, name):
        self._model.send_ctrl(name)
        self._update_state()
        return 'break'

    def _history(self, line):
        command = line.startswith('\x1b')
        self._esc_var.set(command)
        self._entry_var.set(line[1:] if command else line)
        self._entry.icursor('end')
        return 'break'

    # ------------------------------------------------------------------ display
    def _append(self, text):
        at_bottom = self._text.yview()[1] >= 0.999
        self._text.configure(state='normal')
        self._text.insert('end', text)
        lines = int(self._text.index('end-1c').split('.')[0])
        if lines > MAX_LINES:
            self._text.delete('1.0', f'{lines - MAX_LINES + 1}.0')
        self._text.configure(state='disabled')
        if at_bottom:                   # the user scrolled up to read: leave the view there
            self._text.see('end')

    def _append_hint(self, text):
        """ DIREWOLF-73: a hint of the window itself (not from the TNC), on a line of its own, in the hint colour """
        at_bottom = self._text.yview()[1] >= 0.999
        self._text.configure(state='normal')
        if self._text.get('end-2c', 'end-1c') not in ('', '\n'):
            self._text.insert('end', '\n')
        self._text.insert('end', text + '\n', 'popt_hint')
        self._text.configure(state='disabled')
        if at_bottom:
            self._text.see('end')

    def _update_state(self):
        model = self._model
        tab = self._getTabStr
        count = model.channel_count() if model.connected else 0
        waiting = model.tap_waiting()
        shown = (model.connected, count, model.channel() if model.connected else 0, model.locked(), model.message,
                 model.tapping, waiting)
        if shown == self._shown:
            return
        self._shown = shown
        if not model.tapping and self._tap_var.get():
            self._tap_var.set(False)        # the port stopped under the tap
            self._clear_text()
        self._conn_btn.configure(text=tab('t2e_term_disconnect' if model.connected else 't2e_term_connect'),
                                 state='disabled' if model.tapping else 'normal')
        self._tap_box.configure(state='disabled' if model.connected else 'normal')
        self._port_box.configure(state='disabled' if model.connected or model.tapping else 'readonly')
        self._ch_box.configure(values=[str(n) for n in range(count + 1)],
                               state='readonly' if count else 'disabled')
        if model.connected and self.focus_get() is not self._ch_box:
            self._ch_var.set(str(model.channel()))
        key, args = model.locked() or model.message
        if waiting:
            key, args = 't2e_term_tap_wait', (model.port_id,)
        if model.tapping:
            state = 'wait' if waiting else 'up'
        elif model.connected:
            state = 'wait' if model.locked() or key in WAIT_KEYS else 'up'
        else:
            state = 'down' if key in DOWN_KEYS else 'off'
        try:
            text = tab(key).format(*args)
        except (IndexError, KeyError):
            text = tab(key)
        show_state(self._state_label, state, text)

    def _poll(self):
        self._after_id = None
        if self._closed:
            return
        try:
            was_active = self._model.connected or self._model.tapping
            text = self._model.poll()
            if text:
                self._append(text)
            for key, args in self._model.take_hints():
                self._append_hint(self._getTabStr(key).format(*args))
            if was_active or self._model.connected or self._model.tapping:
                self._update_state()
        except tk.TclError:
            return
        except Exception as ex:
            logger.error(f'TNC terminal window: {ex!r}', exc_info=True)
        active = self._model.connected or self._model.tapping
        self._after_id = self.after(POLL_MS if active else POLL_IDLE_MS, self._poll)

    def destroy_win(self):
        self._closed = True
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        if self._cmd_dialog is not None:
            self._cmd_dialog.close()
        self._model.stop_tap()          # PRIO 35d: the copy in memory is forgotten
        self._model.disconnect()
        super().destroy_win()
