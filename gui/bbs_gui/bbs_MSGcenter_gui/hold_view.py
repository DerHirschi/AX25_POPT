"""
Held mails in the message center (R41, sketch DEV-BBS SKIZZE_HELD_MAILS, released by the user; DEV-GUI-2).

The tab Hold reads and changes held mails only through the facade bbs/bbs_hold.py (DEV-BBS). Its calls ask the DB:
they run in one helper thread per window (HoldRunner), never in the Tk thread; the results come back through
poll() in the Tk thread. The counts for 'Hold (n)' and the counter come from BBS.held_summary() (memory).
No automatic release: every change is a button press, discard always asks, release asks above BULK_ASK mails.
"""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from bbs.bbs_hold import REASON_RULE
from cfg.logger_config import logger
from gui.bbs_gui.bbs_MSGcenter_gui.msg_charset import ENC_AUTO, decode_body
from gui import fonts
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI
from fnc.line_end import to_cr, to_cr_str

POLL_MS     = 100           # Tk thread: deliver finished jobs while one is running
REAP_TRIES  = 600           # after stop(widget): take back late jobs for up to 60 s (a slow DB call)
STOP_JOIN_S = 0.2           # TW-158: stop(widget) waits this long for the thread (a job that is just ending)
COUNT_MS    = 5000          # Tk thread: 'Hold (n)' and the counter from held_summary()
LOG_SIZE    = '820x420'
VIEW_SIZE   = '820x560'
WRAP        = 900           # px: header lines of a held mail (long addresses)
TIME_FMT    = '%d.%m. %H:%M'


class HoldRunner:
    """ One helper thread for the DB calls of the facade. Tk thread: submit() and poll(). """

    def __init__(self, name: str = 'BBSHoldGui'):
        self._jobs = queue.Queue()
        self._done = queue.Queue()
        self._busy = 0
        self._reap_root = self._reap_id = self._reap_bind = None     # TW-158: the reap chain, cancelled with Tk
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy > 0

    def submit(self, fnc, *args, on_done=None, **kwargs):
        """ Tk thread: fnc(*args, **kwargs) in the helper thread; later on_done(result, error) in the Tk thread """
        self._busy += 1
        self._jobs.put((fnc, args, kwargs, on_done))

    def poll(self, limit: int = 20) -> bool:
        """ Tk thread: deliver finished jobs; True if one was delivered """
        delivered = False
        while limit:
            try:
                job, result, error = self._done.get_nowait()
            except queue.Empty:
                break
            on_done = job[3]
            limit -= 1
            delivered = True
            self._busy = max(0, self._busy - 1)
            if on_done is None:
                continue
            try:
                on_done(result, error)
            except Exception as ex:
                logger.exception(f'BBS hold GUI: callback error: {ex}')
        return delivered

    def stop(self, widget=None):
        """ Tk thread: end the helper thread. widget (a widget of the closing window): until the thread has ended,
        jobs still on their way are taken back in the Tk thread and dropped there, without their callback.
        TW-158: a thread that is just ending is waited for (STOP_JOIN_S) and nothing is left behind; only a slow
        job keeps the reap chain, and that one ends with Tk (root destroyed: cancelled, the rest taken back) """
        self._jobs.put(None)
        if widget is None:
            return
        try:
            root = widget._root()
        except (AttributeError, tk.TclError):
            return
        self._thread.join(STOP_JOIN_S)
        self._reap(root, REAP_TRIES)

    def _drain(self):
        while True:
            try:
                self._done.get_nowait()         # the job's last references go here, in the Tk thread
            except queue.Empty:
                break

    def _reap(self, root, tries: int):
        self._reap_id = None
        self._drain()
        if tries > 0 and self._thread.is_alive():
            try:
                self._reap_id = root.after(POLL_MS, self._reap, root, tries - 1)
                if self._reap_bind is None:
                    self._reap_root = root
                    self._reap_bind = root.bind('<Destroy>', self._root_gone, add='+')
            except tk.TclError:
                self._reap_id = None            # PoPT is closing: Tk goes as a whole
            return
        self._unbind()

    def _root_gone(self, event=None):
        """ TW-158: Tk ends while the chain runs - its timer would call a deleted command ('invalid command name
        ..._reap'); cancel it and take back what is there, in the Tk thread """
        root = self._reap_root
        if root is None or (event is not None and event.widget is not root):
            return
        if self._reap_id is not None:
            try:
                root.after_cancel(self._reap_id)
            except tk.TclError:
                pass
            self._reap_id = None
        self._drain()
        self._unbind()

    def _unbind(self):
        root, funcid = self._reap_root, self._reap_bind
        self._reap_root = self._reap_bind = None
        if root is None or funcid is None:
            return
        try:
            # only this binding: Python 3.8's unbind(sequence, funcid) drops every <Destroy> binding of the root
            script = root.bind('<Destroy>') or ''
            root.bind('<Destroy>', '\n'.join(line for line in script.split('\n') if funcid not in line))
            root.deletecommand(funcid)
        except tk.TclError:
            pass

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self):
        while True:
            job = self._jobs.get()
            if job is None:
                break
            fnc, args, kwargs, _on_done = job
            try:
                result, error = fnc(*args, **kwargs), None
            except Exception as ex:
                result, error = None, ex
                logger.warning(f'BBS hold GUI: {getattr(fnc, "__name__", fnc)} failed: {ex!r}')
            # the whole job goes back and this thread keeps nothing of it: the last reference to a closed
            # window (bound methods, callbacks) must go in the Tk thread - here its Tk variables would be freed
            # outside the Tk thread ('main thread is not in main loop', each call waits; the reads hung)
            self._done.put((job, result, error))
            job = fnc = args = kwargs = _on_done = result = error = None


# --- Tk-free helpers --------------------------------------------------------------------------------------------
def fmt_ts(ts) -> str:
    """ epoch -> 'dd.mm. HH:MM', '' if unknown """
    if ts is None:
        return ''
    try:
        return date_fmt.strftime(TIME_FMT, time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def reason_text(get, key: str, arg: str = '') -> str:
    """ reason key and argument of the facade -> the text of the BOX list (bbs_hold_r_*) """
    text = get(f'bbs_hold_r_{key}')
    if key == REASON_RULE:
        return text.format(arg) if arg and '{}' in text else text.replace('{}', '').strip()
    return text


def reason_help(get, key: str, arg: str = '') -> str:
    """ PRIO 119 (a): the reason in plain text, the way to the release and, where there is one, to the switch or
        rule (bbs_hold_l_*); '' for no key. The names of tab, switch and menu item come from the string table """
    key = str(key or '')
    if not key:
        return ''
    try:
        if key == REASON_RULE:
            text = get('bbs_hold_l_rule').format(arg or '?', get('reject_settings'))
        elif key == 'passive_pn':
            text = get('bbs_hold_l_passive_pn').format(get('bbs_pf_hold'), get('passive_fwd_settings'))
        elif key == 'no_crc':
            text = get('bbs_hold_l_no_crc')
        elif key == 'by_hand':
            text = get('bbs_hold_l_by_hand')        # BBS-295 (b)
        else:
            text = get('bbs_hold_l_old')
        return text + '\n' + get('bbs_hold_l_release').format(get('mc_a_release'))
    except (KeyError, IndexError, ValueError):
        return ''


def row_values(entry: dict, get) -> tuple:
    """ one held mail of BBSHold.list() -> the values of the tree (nr, typ, from, to, subject, size, reason, time) """
    return (entry.get('nr', ''), entry.get('typ', ''), entry.get('frm', ''), entry.get('to', ''),
            entry.get('subject', ''), entry.get('size', 0),
            reason_text(get, entry.get('reason', ''), entry.get('reason_arg', '')), fmt_ts(entry.get('rx_ts')))


def header_lines(entry: dict, get) -> tuple:
    """ the three header lines of a held mail (formats of the BOX view, bbs_hold_view_*) """
    reason = reason_text(get, entry.get('reason', ''), entry.get('reason_arg', ''))
    try:
        return (get('bbs_hold_view_head').format(reason=reason, since=fmt_ts(entry.get('rx_ts'))),
                get('bbs_hold_view_addr').format(frm=entry.get('frm', ''), to=entry.get('to', ''),
                                                 bid=entry.get('bid', ''), size=entry.get('size', 0)),
                get('bbs_hold_view_subj').format(subject=entry.get('subject', '')))
    except (KeyError, IndexError, ValueError):
        return reason, f"{entry.get('frm', '')} > {entry.get('to', '')}  {entry.get('bid', '')}", \
            entry.get('subject', '')


def result_text(get, action: str, asked: list, changed: list) -> str:
    """ status line after apply(): 'released: 2', and how many were not changed """
    text = get('bbs_hold_gui_done').format(action=get(f'bbs_hold_gui_act_{action}'), count=len(changed))
    rest = len(set(asked) - set(changed))
    if rest:
        text += ' · ' + get('bbs_hold_gui_unchanged').format(count=rest)
    return text


def action_text(get, action: str) -> str:
    """ log action -> text; 'hold' (the mail was held) and unknown actions keep their name """
    if not action:
        return ''
    key = f'bbs_hold_gui_act_{action}'
    text = get(key)
    return action if text == key else text


def body_text(body, enc: str = ENC_AUTO) -> str:
    """ cleaned body bytes of BBSHold.view() -> text for the Text widget (CR, CRLF -> LF); 'Auto' guesses """
    if isinstance(body, str):
        return to_cr_str(body).replace('\r', '\n')
    body = to_cr(body).replace(b'\r', b'\n')
    return decode_body(body, enc, 'replace')


# --- windows ----------------------------------------------------------------------------------------------------
class HoldLogWin(tk.Toplevel):
    """ The last entries of the hold log (BBSHold.log()), read only """

    def __init__(self, master, get, rows: list):
        tk.Toplevel.__init__(self, master)
        self.title(get('bbs_hold_gui_log'))
        self.geometry(LOG_SIZE)
        frame = ttk.Frame(self, padding=5)
        frame.pack(fill=tk.BOTH, expand=True)
        heads = get('bbs_hold_gui_log_cols').split('|')
        heads = (heads + ['', '', '', '', '', ''])[:6]
        cols = ('ts', 'bid', 'action', 'reason', 'by', 'via')
        widths = (110, 130, 110, 130, 100, 60)
        self.tree = ttk.Treeview(frame, columns=cols, show='headings')
        for col, head, width in zip(cols, heads, widths):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=width, stretch=col == 'reason', anchor='w')
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.LEFT, fill=tk.Y)
        for row in rows or []:
            action = row.get('action', '')
            self.tree.insert('', tk.END, values=(
                fmt_ts(row.get('ts')), row.get('bid', ''),
                action_text(get, action),
                reason_text(get, row.get('reason', ''), row.get('reason_arg', '')),
                row.get('by', ''), row.get('via', '')))
        ttk.Button(self, text='OK', command=self.destroy).pack(side=tk.BOTTOM, pady=5)


class HoldReadWin(tk.Toplevel):
    """ One held mail, header and cleaned text (BBSHold.view()), read only """

    def __init__(self, master, get, entry: dict, text_size: int = 12, enc: str = ENC_AUTO):
        tk.Toplevel.__init__(self, master)
        self.title(f"Hold {entry.get('bid', '')}")
        self.geometry(VIEW_SIZE)
        frame = ttk.Frame(self, padding=5)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(3, weight=1)
        for row, line in enumerate(header_lines(entry, get)):
            ttk.Label(frame, text=line, wraplength=760, justify=tk.LEFT).grid(row=row, column=0, columnspan=2,
                                                                               sticky='w')
        self.text = tk.Text(frame, font=fonts.mono(self, text_size), wrap='word', height=5)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.grid(row=3, column=0, sticky='nsew', pady=(5, 0))
        sb.grid(row=3, column=1, sticky='ns', pady=(5, 0))
        self.text.insert('1.0', body_text(entry.get('body', b''), enc))
        self.text.configure(state='disabled')
        ttk.Button(self, text='OK', command=self.destroy).pack(side=tk.BOTTOM, pady=5)
