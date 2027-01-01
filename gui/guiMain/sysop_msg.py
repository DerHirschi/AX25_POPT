"""
PRIO 184 (a), user 29.12. (idea.txt 'Sysop-Nachricht an alle Kanäle senden'): one text of the sysop to every
connected channel - menu Connections > 'Message to all ...', below 'Disconnect all'. No new core command: the dialog
sends chan.send to each channel as the input field does (the core's encoding of the station, '\n' -> '\r', the send
limit and the audit of chan.send; uid / gen of the connection over chan_call, P151).

Targets (targets()): every channel of the snapshot 'channels' with a connection, but no pipe (a pipe carries data
between programs, a text there would break it). From the net below admin only the own channels (chan.mine, PRIO
108 d), as for 'Disconnect all'. The dialog names the number before sending; the result (sent / refused at once)
goes to the monitor as a system line. Empty text: nothing is sent.
"""
import tkinter as tk
from tkinter import ttk

from gui.guiMain import ui_access

TEXT_MAX = 2000            # characters: a few lines of a notice, not a file (the core cuts nothing itself)
WRAP = 420


def targets(rows, free=None) -> list:
    """ the channel ids to send to: connected rows of the snapshot 'channels' (dict ch_id -> row), no pipe and
        not channel 0; free(ch_id) -> bool keeps only the ones this GUI may use. Sorted """
    out = []
    for key, row in dict(rows or {}).items():
        try:
            ch_id = int(key)
        except (TypeError, ValueError):
            continue
        if ch_id <= 0 or not isinstance(row, dict) or row.get('pipe'):
            continue
        if free is not None and not free(ch_id):
            continue
        out.append(ch_id)
    return sorted(set(out))


def clean(text) -> str:
    """ the text to send: the trailing blank lines dropped, one line end added; '' when nothing is left """
    text = str(text or '')[:TEXT_MAX].rstrip()
    return text + '\n' if text else ''


def current_targets(owner) -> list:
    from gui.guiMain.chan_mine import chan_free
    return targets(ui_access.snapshot(owner, 'channels'), lambda ch: chan_free(owner, ch))


def send_all(owner, text: str, send=None) -> tuple:
    """ chan.send of text to every target -> (sent, refused at once). send(ch_id, text) -> job id (tests);
        default chan_call (a refusal shows in the QSO of its channel) """
    text = clean(text)
    if not text:
        return 0, 0
    if send is None:
        from gui.guiMain.chan_refusal import chan_call

        def send(ch_id, txt):
            return chan_call(owner, 'chan.send', ch_id=ch_id, text=txt, encoding='', use_prp=True)
    sent = refused = 0
    for ch_id in current_targets(owner):
        if send(ch_id, text):
            sent += 1
        else:
            refused += 1
    return sent, refused


class SysopMsgDialog(tk.Toplevel):
    def __init__(self, gui, tr):
        """ gui: the main window (snapshot, chan_call, sysMsg_to_monitor); tr(key) -> text """
        tk.Toplevel.__init__(self, gui.main_win)
        self._gui = gui
        self._tr = tr
        self.title(tr('sysop_msg_title'))
        self.transient(gui.main_win)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        self._head = tk.StringVar(self, value='')
        ttk.Label(page, textvariable=self._head, wraplength=WRAP, justify=tk.LEFT).grid(row=0, column=0, sticky='w')
        self.text = tk.Text(page, width=50, height=5, wrap=tk.WORD, undo=True)
        self.text.grid(row=1, column=0, sticky='nsew', pady=(6, 0))
        self._note = tk.StringVar(self, value='')
        ttk.Label(page, textvariable=self._note, wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=2, column=0, sticky='w', pady=(4, 0))
        btns = ttk.Frame(page)
        btns.grid(row=3, column=0, sticky='e', pady=(8, 0))
        self._btn_send = ttk.Button(btns, text=tr('sysop_msg_send'), command=self.send)
        self._btn_send.pack(side=tk.LEFT)
        ttk.Button(btns, text=tr('cancel'), command=self.close).pack(side=tk.LEFT, padx=(8, 0))
        self.refresh()
        self.text.focus_set()

    def refresh(self) -> int:
        """ the head line with the number of channels now; the button shut without one -> the number """
        n = len(current_targets(self._gui))
        self._head.set(self._tr('sysop_msg_head').format(n) if n else self._tr('sysop_msg_none'))
        self._btn_send.state(['!disabled'] if n else ['disabled'])
        return n

    def send(self) -> bool:
        if not self.refresh():
            return False
        text = self.text.get('1.0', 'end-1c')
        if not clean(text):
            self._note.set(self._tr('sysop_msg_empty'))
            return False
        sent, refused = send_all(self._gui, text)
        line = self._tr('sysop_msg_done').format(sent)
        if refused:
            line += ' ' + self._tr('sysop_msg_refused').format(refused)
        monitor = getattr(self._gui, 'sysMsg_to_monitor', None)
        if callable(monitor):
            monitor(line)
        self.close()
        return True

    def close(self):
        closed = getattr(self._gui, 'sysop_msg_closed', None)
        if callable(closed):
            closed()
        try:
            self.destroy()
        except tk.TclError:
            pass                # closed with the main window
