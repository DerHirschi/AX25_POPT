"""
PRIO 112 (doc/protokolle/linkprobe_lmin.md 3.4, 6): window "Quiet link probe (L-)" - a window of its own, opened by
the button "Requests (n)" of the routing window's link list and "Quiet probe …" on its configuration page (local
stations).

Three pages: open requests (Accept / Reject / Block), known measurers (Add by hand, e.g. a TNN that measures us with
L+, and Remove), blocked calls (Unblock); below them the switch "Send status to known measurers" and the limits.
After an accept a second step offers the counter link: an L- link to the measurer's node on the request's port and
digi path, MESSTIME shown, tick off by default. It goes through routing.link_put - local only (Security S2): over
the network the tick stays off and the reason is shown.

Facade only (fit for the remote GUI), nothing waits in the Tk thread:
    queries   linkprobe.requests / .known / .blocked / .settings, ports; routing.snapshot (peers, local) for the
              counter link - a read without answer is asked again (gui/guiMain/ask_again), the reason shown
    commands  linkprobe.request_accept / request_reject / request_block (call, port_id), .unblock (call),
              .known_add / .known_del (call, port_id), .status_set (on); routing.link_put (counter link)
A refusal of the core (JobFailed, wrong value, no right) is shown in the status line.
"""
import tkinter as tk
from collections.abc import Mapping
from tkinter import messagebox, ttk

from core.routing.constants import MESSTIME
from core.ui_port.plain import thaw
from gui.guiMain.ask_again import AskAgain, after_again
from gui.guiMain.ui_access import core_call_result_try, core_query_async, remote
from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui.routing import linkprobe_model as lm

SIZE = (780, 470)
MIN_SIZE = (660, 400)
WRAP = 620                      # px: long lines wrap (status line, limits, the second step) - fits MIN_SIZE
ASKING = -1                     # a read sent, its ticket not yet back (an answer may come before it)
READ_EVERY_MS = 15000           # the lists again while the window is open (new requests come in)
HELP_TOPIC = 'linkprobe'        # data/help/<lang>/topics/linkprobe.txt
READS = ('linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings')
REQ_COLS = (('call', 'lp_col_call', 110), ('port', 'lp_col_port', 50), ('digis', 'lp_col_digis', 180),
            ('t', 'lp_col_t', 130), ('mess', 'lp_col_mess', 90))
KNOWN_COLS = (('call', 'lp_col_call', 110), ('port', 'lp_col_port', 50), ('since', 'lp_col_since', 130),
              ('by', 'lp_col_by', 200))
BLOCKED_COLS = (('call', 'lp_col_call', 140), ('until', 'lp_col_until', 160))


def _help_text(lang) -> str:
    try:
        from gui.msgcenter.signature_win import help_text
        return help_text(lang, HELP_TOPIC)
    except ImportError:
        return ''


class LinkProbeWin(PoPTToplevel):

    def __init__(self, root_win):
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        lang = POPT_CFG.get_guiCFG_language()
        self._tr = lambda key: get_strTab(key, lang)
        self._lang = lang
        super().__init__(root_win, title=self._tr('lp_title'), size=SIZE, manager_attr='linkprobe_win')
        self.minsize(*MIN_SIZE)
        self._closed = False
        self._again = AskAgain()
        self._tickets = {}              # query name -> ticket of the read on its way
        self._data = {'linkprobe.requests': [], 'linkprobe.known': [], 'linkprobe.blocked': [],
                      'linkprobe.settings': {}}
        self._rows = {'req': {}, 'known': {}, 'blocked': {}}     # iid -> row
        self._ports = {}                # label -> port_id (Add of a known measurer)
        self._counter_req = None        # the accepted request the second step is about
        self._status_busy = False       # status_set on its way: the read does not reset the tick
        self._status_var = tk.BooleanVar(self, value=True)
        self._counter_var = tk.BooleanVar(self, value=False)
        self._call_var = tk.StringVar(self, value='')
        self._port_var = tk.StringVar(self, value='')
        self._build()
        self.read()
        self._ask_ports()
        self.after(READ_EVERY_MS, self._tick)

    # ------------------------------------------------------------------ build
    def _tree(self, parent, cols):
        tr = self._tr
        frame = ttk.Frame(parent)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=[c for c, _k, _w in cols], show='headings', selectmode='browse',
                            height=7)
        for col, key, width in cols:
            tree.heading(col, text=tr(key))
            tree.column(col, width=width, stretch=col == cols[-1][0], anchor='w')
        bar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)      # the lists only (fit rule)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        return frame, tree

    def _build(self):
        tr = self._tr
        # the status line and the switch first: a short window shrinks the lists, never them
        self._state = ttk.Label(self, anchor='w', justify='left', wraplength=WRAP, padding=(8, 0, 8, 4))
        self._state.pack(side='bottom', fill='x')
        self._limits = ttk.Label(self, anchor='w', justify='left', wraplength=WRAP, padding=(8, 0, 8, 0))
        self._limits.pack(side='bottom', fill='x')
        low = ttk.Frame(self, padding=(8, 2, 8, 0))
        low.pack(side='bottom', fill='x')
        self._status_chk = ttk.Checkbutton(low, text=tr('lp_status_on'), variable=self._status_var,
                                           command=self._status_toggled)
        self._status_chk.pack(side='left')
        Tooltip(self._status_chk, tr('lp_status_tip'))
        HelpButton(low, _help_text(self._lang), title=tr('lp_title')).pack(side='right')

        self._book = ttk.Notebook(self)
        self._book.pack(side='top', fill='both', expand=True, padx=8, pady=(6, 2))
        # ---- requests
        page = ttk.Frame(self._book, padding=4)
        self._req_page = page
        self._book.add(page, text=tr('lp_tab_requests').format(n=0))
        bar = ttk.Frame(page)
        bar.pack(side='top', fill='x', pady=(0, 4))
        self._accept_btn = ttk.Button(bar, text=tr('lp_accept'), command=self._accept)
        self._accept_btn.pack(side='left')
        self._reject_btn = ttk.Button(bar, text=tr('lp_reject'), command=self._reject)
        self._reject_btn.pack(side='left', padx=(6, 0))
        self._block_btn = ttk.Button(bar, text=tr('lp_block'), command=self._block)
        self._block_btn.pack(side='left', padx=(6, 0))
        # second step after an accept (hidden until then)
        self._counter = ttk.LabelFrame(page, text=tr('lp_counter_tick'), padding=4)
        self._counter_lbl = ttk.Label(self._counter, anchor='w', justify='left', wraplength=WRAP - 40)
        self._counter_lbl.pack(side='top', fill='x')
        row = ttk.Frame(self._counter)
        row.pack(side='top', fill='x', pady=(2, 0))
        self._counter_chk = ttk.Checkbutton(row, text=tr('lp_counter_tick'), variable=self._counter_var)
        self._counter_chk.pack(side='left')
        self._counter_btn = ttk.Button(row, text=tr('lp_counter_do'), command=self._counter_apply)
        self._counter_btn.pack(side='right')
        # why the tick stays off (over the network, a link exists already): a line of its own, wrapped
        self._counter_note = ttk.Label(self._counter, anchor='w', justify='left', wraplength=WRAP - 40)
        self._counter_note.pack(side='top', fill='x')
        frame, self._req_tree = self._tree(page, REQ_COLS)
        frame.pack(side='top', fill='both', expand=True)
        # ---- known measurers
        page = ttk.Frame(self._book, padding=4)
        self._known_page = page
        self._book.add(page, text=tr('lp_tab_known').format(n=0, max='?'))
        bar = ttk.Frame(page)
        bar.pack(side='top', fill='x', pady=(0, 4))
        ttk.Label(bar, text=tr('lp_col_call')).pack(side='left')
        self._call_e = ttk.Entry(bar, textvariable=self._call_var, width=11)
        self._call_e.pack(side='left', padx=(4, 8))
        self._call_e.bind('<Return>', lambda _e: self._known_add())
        ttk.Label(bar, text=tr('lp_col_port')).pack(side='left')
        self._port_box = ttk.Combobox(bar, textvariable=self._port_var, state='readonly', width=16)
        self._port_box.pack(side='left', padx=(4, 8))
        self._add_btn = ttk.Button(bar, text=tr('lp_add'), command=self._known_add)
        self._add_btn.pack(side='left')
        Tooltip(self._add_btn, tr('lp_add_tip'))
        self._del_btn = ttk.Button(bar, text=tr('lp_del'), command=self._known_del)
        self._del_btn.pack(side='right')
        frame, self._known_tree = self._tree(page, KNOWN_COLS)
        frame.pack(side='top', fill='both', expand=True)
        # ---- blocked calls
        page = ttk.Frame(self._book, padding=4)
        self._blocked_page = page
        self._book.add(page, text=tr('lp_tab_blocked').format(n=0))
        bar = ttk.Frame(page)
        bar.pack(side='top', fill='x', pady=(0, 4))
        self._unblock_btn = ttk.Button(bar, text=tr('lp_unblock'), command=self._unblock)
        self._unblock_btn.pack(side='left')
        frame, self._blocked_tree = self._tree(page, BLOCKED_COLS)
        frame.pack(side='top', fill='both', expand=True)
        for tree in (self._req_tree, self._known_tree, self._blocked_tree):
            tree.bind('<<TreeviewSelect>>', lambda _e: self._buttons())
        self._buttons()

    def show_requests(self):
        self._book.select(self._req_page)

    # ------------------------------------------------------------------ read
    def _tick(self):
        if self._closed:
            return
        self.read()
        self.after(READ_EVERY_MS, self._tick)

    def read(self):
        """ the four lists again; a name whose read is on its way is not asked twice """
        if self._closed:
            return
        for name in READS:
            if self._tickets.get(name):
                continue
            self._tickets[name] = ASKING
            ticket = core_query_async(self, name, lambda ok, error, value, n=name: self._read_done(n, ok, error, value))
            if not ticket:
                self._tickets[name] = 0
                self._say('lp_asking', self._tr('rt_action_failed'))
                after_again(self, self._again, self.read)
                return
            if self._tickets.get(name) == ASKING:       # not answered at once
                self._tickets[name] = ticket

    def _read_done(self, name, ok, error, value):
        self._tickets[name] = 0
        if self._closed:
            return
        if not ok:                  # timeout, refusal, connection lost: unknown - asked again, the reason shown
            self._say('lp_asking', str(error or '?'))
            after_again(self, self._again, self.read)
            return
        self._again.answered()
        if name == 'linkprobe.settings':
            self._data[name] = dict(value) if isinstance(value, Mapping) else {}
        else:
            self._data[name] = [dict(r) for r in (value or ()) if isinstance(r, Mapping)]
        self._show(name)
        if self._state_key == 'lp_asking':
            self._say('')

    def _fill(self, tree, kind, rows, values):
        keep = tree.selection()
        keep = self._rows[kind].get(keep[0]) if keep else None
        tree.delete(*tree.get_children())
        self._rows[kind] = {}
        for row in rows:
            iid = tree.insert('', 'end', values=values(row))
            self._rows[kind][iid] = row
            if keep is not None and self._key(row) == self._key(keep):
                tree.selection_set(iid)

    @staticmethod
    def _key(row) -> tuple:
        return str(row.get('call', '')), row.get('port_id')

    def _show(self, name):
        tr = self._tr
        data = self._data[name]
        if name == 'linkprobe.requests':
            self._fill(self._req_tree, 'req', data, lm.request_values)
            self._book.tab(self._req_page, text=tr('lp_tab_requests').format(n=len(data)))
        elif name == 'linkprobe.known':
            self._fill(self._known_tree, 'known', data, lm.known_values)
            most = self._data['linkprobe.settings'].get('known_max', '?')
            self._book.tab(self._known_page, text=tr('lp_tab_known').format(n=len(data), max=most))
        elif name == 'linkprobe.blocked':
            self._fill(self._blocked_tree, 'blocked', data, lm.blocked_values)
            self._book.tab(self._blocked_page, text=tr('lp_tab_blocked').format(n=len(data)))
        else:
            if not self._status_busy and 'status_on' in data:
                self._status_var.set(bool(data['status_on']))
            if data:
                self._limits.configure(text=tr('lp_limits').format(
                    req=data.get('requests_max', '?'), hour=data.get('requests_per_hour', '?'),
                    days=data.get('request_days', '?'), block=data.get('block_days', '?')))
            self._book.tab(self._known_page, text=tr('lp_tab_known').format(
                n=len(self._data['linkprobe.known']), max=data.get('known_max', '?')))
        self._buttons()

    def _ask_ports(self):
        if self._closed or self._tickets.get('ports'):
            return
        self._tickets['ports'] = ASKING
        ticket = core_query_async(self, 'ports', self._ports_done)
        if not ticket:
            self._tickets['ports'] = 0
            after_again(self, self._again, self._ask_ports)
        elif self._tickets.get('ports') == ASKING:
            self._tickets['ports'] = ticket

    def _ports_done(self, ok, error, value):
        self._tickets['ports'] = 0
        if self._closed:
            return
        if not ok or not isinstance(value, Mapping):
            self._say('lp_asking', str(error or '?'))
            after_again(self, self._again, self._ask_ports)
            return
        ports = {}
        for pid, row in value.items():
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                continue
            name = str(row.get('name', '') or '') if isinstance(row, Mapping) else ''
            ports[f'{pid} {name}'.strip()] = pid
        self._ports = dict(sorted(ports.items(), key=lambda item: item[1]))
        self._port_box.configure(values=list(self._ports))
        if self._port_var.get() not in self._ports:
            self._port_var.set(next(iter(self._ports), ''))

    # ------------------------------------------------------------------ buttons
    def _chosen(self, kind, tree):
        sel = tree.selection()
        return self._rows[kind].get(sel[0]) if sel else None

    def _buttons(self):
        def state(widget, on):
            widget.state(['!disabled'] if on else ['disabled'])
        req = self._chosen('req', self._req_tree) is not None
        for widget in (self._accept_btn, self._reject_btn, self._block_btn):
            state(widget, req)
        state(self._del_btn, self._chosen('known', self._known_tree) is not None)
        state(self._unblock_btn, self._chosen('blocked', self._blocked_tree) is not None)

    def _accept(self):
        req = self._chosen('req', self._req_tree)
        if req is None:
            self._say('lp_pick')
            return
        call, port = req['call'], req['port_id']
        self._command('linkprobe.request_accept', lambda result: self._accepted(call, result),
                      call=call, port_id=port)

    def _accepted(self, call, result):
        self._say('lp_done_accept', call=call)
        if isinstance(result, Mapping):
            self._offer_counter(dict(result))

    def _reject(self):
        req = self._chosen('req', self._req_tree)
        if req is None:
            self._say('lp_pick')
            return
        call = req['call']
        self._command('linkprobe.request_reject', lambda _r: self._say('lp_done_reject', call=call),
                      call=call, port_id=req['port_id'])

    def _block(self):
        req = self._chosen('req', self._req_tree)
        if req is None:
            self._say('lp_pick')
            return
        call = req['call']
        days = self._data['linkprobe.settings'].get('block_days', 90)
        if not messagebox.askyesno(self._tr('lp_block'), self._tr('lp_block_ask').format(call=call, days=days),
                                   icon='warning', default='no', parent=self):
            return
        self._command('linkprobe.request_block', lambda _r: self._say('lp_done_block', call=call),
                      call=call, port_id=req['port_id'])

    def _known_add(self):
        call = self._call_var.get().strip().upper()
        if call.endswith('-0'):
            call = call[:-2]
        if not lm.call_ok(call):
            self._say('lp_bad_call')
            return
        port = self._ports.get(self._port_var.get())
        if port is None:
            self._say('lp_bad_port')
            return

        def done(result):
            self._say('lp_done_add' if result else 'lp_done_add_known', call=call)
            self._call_var.set('')
        self._command('linkprobe.known_add', done, call=call, port_id=port)

    def _known_del(self):
        row = self._chosen('known', self._known_tree)
        if row is None:
            self._say('lp_pick')
            return
        call, port = row['call'], row['port_id']
        if not messagebox.askyesno(self._tr('lp_del'), self._tr('lp_del_ask').format(call=call, port=port),
                                   default='no', parent=self):
            return
        self._command('linkprobe.known_del', lambda _r: self._say('lp_done_del', call=call), call=call, port_id=port)

    def _unblock(self):
        row = self._chosen('blocked', self._blocked_tree)
        if row is None:
            self._say('lp_pick')
            return
        call = row['call']
        self._command('linkprobe.unblock', lambda _r: self._say('lp_done_unblock', call=call), call=call)

    def _status_toggled(self):
        on = bool(self._status_var.get())
        self._status_busy = True

        def done(_result):
            self._status_busy = False
            self._say('lp_done_status', state=self._tr('lp_on' if on else 'lp_off'))

        def failed():
            self._status_busy = False
            self._status_var.set(not on)            # the core kept the old value
        self._command('linkprobe.status_set', done, failed=failed, on=on)

    def _command(self, name, on_ok, failed=None, **args):
        """ a command; on_ok(result) and a read of the lists after it, the core's refusal in the status line """
        def done(ok, error, result=None):
            if self._closed:
                return
            if not ok:
                if failed is not None:
                    failed()
                self._say('lp_failed', str(error or '?'))
                self.read()
                return
            on_ok(result)
            self.read()
        job, why = core_call_result_try(self, name, done, **args)
        if not job:
            done(False, why or name)

    # ------------------------------------------------------------------ second step: counter link
    def _offer_counter(self, req):
        tr = self._tr
        self._counter_req = req
        self._counter_var.set(False)                # default off (3.4)
        link = lm.counter_link(req)
        digis = (' via ' + ' '.join(link['digis'])) if link['digis'] else ''
        self._counter_lbl.configure(text=tr('lp_counter_text').format(
            call=req.get('call', ''), port=link['port_id'], node=link['call'], digis=digis, mess=MESSTIME,
            his=req.get('mess') or '-'))
        self._counter_chk.state(['disabled'])
        self._counter_note.configure(text='')
        if not self._counter.winfo_manager():
            self._counter.pack(side='top', fill='x', pady=(0, 4), before=self._req_tree.master)
        if remote(self):                            # routing.link_put is local only (Security S2)
            self._counter_note.configure(text=tr('lp_counter_remote'))
            return
        ticket = core_query_async(self, 'routing.snapshot', lambda ok, error, value: self._peers_done(
            req, ok, error, value), parts=['peers'])
        if not ticket:
            self._counter_note.configure(text=tr('rt_action_failed'))

    def _peers_done(self, req, ok, error, value):
        if self._closed or req is not self._counter_req:
            return
        tr = self._tr
        if not ok:
            self._counter_note.configure(text=tr('lp_failed').format(str(error or '?')))
            return
        if not isinstance(value, Mapping):          # no routing engine (or not published yet)
            self._counter_note.configure(text=tr('rt_no_engine'))
            return
        peers = thaw(value).get('peers') or []
        found = lm.existing_link(peers, req)
        if found is not None:
            self._counter_note.configure(text=tr('lp_counter_exists').format(
                node=lm.node_call(req.get('call')), port=req.get('port_id'),
                typ=found.get('soll_typ') or found.get('typ') or '?'))
            return
        self._counter_chk.state(['!disabled'])

    def _counter_apply(self):
        req = self._counter_req
        if req is None:
            return
        on = bool(self._counter_var.get()) and not self._counter_chk.instate(['disabled'])
        self._counter_req = None
        self._counter.pack_forget()
        if not on:
            self._say('lp_counter_skipped')
            return
        link = lm.counter_link(req)
        self._command('routing.link_put', lambda _r: self._say('lp_counter_saved', node=link['call']),
                      link=link, orig=None)

    # ------------------------------------------------------------------ status line, close
    _state_key = ''

    def _say(self, key, *args, **kwargs):
        self._state_key = key
        text = self._tr(key).format(*args, **kwargs) if key else ''
        try:
            self._state.configure(text=text)
        except tk.TclError:
            pass

    def destroy_win(self):
        self._closed = True
        super().destroy_win()
