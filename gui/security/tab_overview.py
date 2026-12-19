"""
Security window: overview tab – state sentence, 24 h watch strip, facts, recent events.
"""
import time
import tkinter as tk
from tkinter import ttk

from gui.routing.common import SortableTree
from gui.security import model
from gui.security.model import tr
from gui.security.widgets import StackedBars, legend, update_legend, sec_palette, apply_tags

RECENT_EVENTS = 12


class OverviewTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=10)
        self._win = win
        self.pending_select = ''
        head = ttk.Frame(self)
        head.pack(fill=tk.X)
        self._state_sym = ttk.Label(head, text='', font='TkHeadingFont')
        self._state_sym.pack(side=tk.LEFT, padx=(0, 6))
        self._state = ttk.Label(head, text='', font='TkHeadingFont', wraplength=640, justify=tk.LEFT)
        self._state.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(head, text=tr('sec_btn_events'), command=lambda: win.show('events')).pack(side=tk.RIGHT)
        ttk.Button(head, text=tr('sec_btn_new_ban'), command=lambda: win.show('bans', target='')).pack(
            side=tk.RIGHT, padx=(0, 6))
        # watch strip
        strip_box = ttk.Frame(self)
        strip_box.pack(fill=tk.X, pady=(12, 0))
        ttk.Label(strip_box, text=tr('sec_strip_title')).pack(anchor='w')
        self._strip = StackedBars(strip_box, height=130, bucket=3600, label_every=3)
        self._strip.pack(fill=tk.X, pady=(4, 2))
        frame, self._legend = legend(strip_box)
        frame.pack(anchor='w', pady=(2, 0))
        # facts | recent events
        body = ttk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True, pady=(14, 0))
        facts = ttk.Frame(body)
        facts.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 16))
        self._facts = []
        for row in range(6):
            lab = ttk.Label(facts, text='')
            val = ttk.Label(facts, text='', font='TkFixedFont')
            lab.grid(row=row, column=0, sticky='w', pady=1)
            val.grid(row=row, column=1, sticky='e', padx=(12, 0), pady=1)
            self._facts.append((lab, val))
        ttk.Label(facts, text=tr('sec_services')).grid(row=7, column=0, columnspan=2, sticky='w', pady=(12, 2))
        self._services = ttk.Label(facts, text='', font='TkFixedFont', justify=tk.LEFT)
        self._services.grid(row=8, column=0, columnspan=2, sticky='w')
        right = ttk.Frame(body)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ttk.Label(right, text=tr('sec_recent_events')).pack(anchor='w')
        self._events = SortableTree(right, [
            ('time', tr('sec_col_time'), 70), ('service', tr('sec_col_service'), 70),
            ('ip', tr('sec_col_ip'), 130), ('kind', tr('sec_col_kind'), 200), ('detail', tr('sec_col_detail'), 160),
        ], height=RECENT_EVENTS, translate=False)
        self._events.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        apply_tags(self._events.tree, self)
        self._events.tree.bind('<Double-1>', self._open_event)
        self._empty = ttk.Label(right, text=tr('sec_no_events'))

    def update_snapshot(self, snap: dict):
        now = time.time()
        text, state = model.state_sentence(snap, now)
        pal = sec_palette(self)
        color = {'ok': pal['ok'], 'busy': pal['garbage'], 'off': pal['knock'], 'down': pal['login']}[state]
        self._state_sym.configure(text=model.STATE_SYMBOL[state], foreground=color)
        self._state.configure(text=text)
        buckets = model.strip_hours(snap, now)
        self._strip.set_data(buckets)
        update_legend(self._legend, model.group_totals(buckets))
        for (lab, val), (label, value) in zip(self._facts, model.overview_facts(snap)):
            lab.configure(text=label)
            val.configure(text=value)
        self._services.configure(text='\n'.join(model.service_lines(snap)))
        rows = []
        for iid, values, tags in model.event_rows(snap.get('events', []), now, limit=RECENT_EVENTS):
            rows.append((iid, (values[0], values[1], values[3], values[4], values[6]), tags))
        self._events.set_rows(rows)
        if rows:
            self._empty.pack_forget()
        else:
            self._empty.pack(anchor='w', pady=6)

    def _open_event(self, _event=None):
        iid = self._events.selected()
        if not iid:
            return
        ip = self._events.tree.set(iid, 'ip')
        if ip and ip != '–':
            self._win.show('events', search=ip)
