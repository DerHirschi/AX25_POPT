"""
Compact BBS status (PRIO 58b): head, forward per partner, last events. Side frame tab 'BBS' of the main window.
Same look as the routing status (gui/routing/status_view.py: colours, symbols, wrapped lines).

update_snapshot(snap) takes BBS.get_status_snapshot() (memory only, no DB) and only rewrites the text when it
changed. A click on a line calls on_select(area, key): ('partner', call), ('new', ''), ('hold', '').
A right click on a partner line offers the sysop actions (forward now, block now, release block) through
on_action(action, call); the side frame is only on the sysop's own screen.
"""
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import bbs.bbs_status_const as bs           # constants only (S2, R62)
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_popup import popup_menu
from gui.routing.common import palette, STATE_SYMBOL
from gui.gui_classes.guiCL_row_menu import bind_menu

# overview state -> (symbol key, colour tag) of gui/routing/common
STATE_LOOK = {bs.ST_IDLE: ('off', 'off'), bs.ST_WAIT: ('off', 'off'), bs.ST_OFF: ('off', 'off'),
              bs.ST_CONN: ('wait', 'wait'), bs.ST_NEGO: ('wait', 'wait'), bs.ST_SEND: ('up', 'up'),
              bs.ST_RECV: ('up', 'up'), bs.ST_DONE: ('up', 'up'), bs.ST_ERROR: ('down', 'down'),
              bs.ST_BLOCKED: ('down', 'down')}
SIDE_PARTNERS = 8
SIDE_EVENTS = 5
NOTE_S = 20.0           # A6 (R75): how long the answer of 'forward now' stays as the first line
ACT_NOW, ACT_BLOCK, ACT_UNBLOCK = 'now', 'block', 'unblock'


def _clock(ts) -> str:
    return time.strftime('%H:%M', time.localtime(ts)) if ts else '-'


def build_lines(snap, tr) -> list:
    """ [(segments, target)], segments [(text, tag)]. Tk-free, so tests can check the content. """
    if not snap:
        return [([(tr('bbs_st_waiting'), 'muted')], None)]
    fwd = tr('bbs_st_fwd_on') if snap.get('fwd_on') else tr('bbs_st_fwd_off')
    lines = [([(f"{snap.get('h_addr', '')}  ", 'head'),
               (f"{STATE_SYMBOL['up' if snap.get('fwd_on') else 'off']} {fwd}", 'up' if snap.get('fwd_on') else 'off')],
              None)]
    counts = []
    if snap.get('new') is not None:
        counts.append(([(f"✉ {tr('bbs_st_new').format(snap['new'])}", 'up' if snap['new'] else 'muted')], ('new', '')))
    if snap.get('hold') is not None:
        counts.append(([(f"⏸ {tr('bbs_st_hold').format(snap['hold'])}", 'wait' if snap['hold'] else 'muted')],
                       ('hold', '')))
    if snap.get('reject_today') is not None:                    # R70: offers refused today
        counts.append(([(f"✕ {tr('bbs_st_reject').format(snap['reject_today'])}",
                         'wait' if snap['reject_today'] else 'muted')], None))
    counts.append(([(tr('bbs_st_queue').format(snap.get('queue', 0)), 'muted')], None))
    # one line: the click target is the first count (new), the hold count gets its own line when it is set
    lines.append(([seg for segs, _t in counts for seg in segs + [('   ', '')]], counts[0][1]))
    lines.append(([(f"─ {tr('bbs_st_partners')} ─", 'muted')], None))
    partners = list(snap.get('partners', []))
    if not partners:
        lines.append(([(' ' + tr('bbs_st_none'), 'muted')], None))
    for p in partners[:SIDE_PARTNERS]:
        sym_key, tag = STATE_LOOK.get(p['state'], ('off', 'off'))
        state = tr('bbs_st_' + p['state'])
        if p.get('progress'):
            state += f" {p['progress']}"
        segs = [(f" {p['call']:<7}", ''), (f"{STATE_SYMBOL[sym_key]} {state}", tag),
                (f"  Q {p['q_pn']}/{p['q_bl']}", 'muted' if not (p['q_pn'] or p['q_bl']) else '')]
        if p.get('next_ts'):
            segs.append(('  ' + tr('bbs_st_next').format(_clock(p['next_ts'])), 'muted'))
        if p.get('last_ts'):
            key = 'bbs_st_last_ok' if p.get('last_ok') else 'bbs_st_last_fail'
            segs.append(('  ' + tr(key).format(_clock(p['last_ts'])), 'up' if p.get('last_ok') else 'down'))
        if p.get('errors'):
            text = tr('bbs_st_errors').format(p['errors'])
            if p.get('reason'):
                text += f" ({p['reason']})"
            segs.append(('  ' + text, 'down'))
        lines.append((segs, ('partner', p['call'])))
    more = len(partners) - SIDE_PARTNERS + int(snap.get('more', 0) or 0)
    if more > 0:
        lines.append(([(' ' + tr('bbs_st_more').format(more), 'muted')], None))
    events = list(snap.get('events', []))[-SIDE_EVENTS:]
    if events:
        lines.append(([(f"─ {tr('bbs_st_events')} ─", 'muted')], None))
        for ev in reversed(events):
            tag = 'down' if ev.get('severity') in ('warn', 'alarm') else 'muted'
            text = f" {_clock(ev.get('ts'))} {ev.get('partner', '')} {ev.get('text', '')}".rstrip()
            lines.append(([(text, tag)], ('partner', ev['partner']) if ev.get('partner') else None))
    return lines


class BBSStatusView(ttk.Frame):
    def __init__(self, master, on_select=None, on_action=None, height=12):
        super().__init__(master)
        self._tr = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._on_select = on_select
        self._on_action = on_action
        self.text = tk.Text(self, height=height, wrap=tk.WORD, font='TkFixedFont', cursor='arrow',
                            borderwidth=0, highlightthickness=0, padx=6, pady=4)
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=ysb.set)
        self.text.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        try:
            self.text.configure(background=ttk.Style(self).lookup('TFrame', 'background') or None)
        except tk.TclError:
            pass        # theme without a frame background: Tk default
        colors = palette(self)
        for tag, color in colors.items():
            self.text.tag_configure(tag, foreground=color)
        self.text.tag_configure('head', font='TkHeadingFont')
        self.text.tag_configure('muted', foreground=colors['off'])
        indent = tkfont.nametofont('TkFixedFont').measure('x' * 9)
        self.text.tag_configure('indent', lmargin2=indent)
        self.text.configure(state=tk.DISABLED)
        self._content = None
        self._targets = {}
        self._snap = None
        self._menu = None
        self._note, self._note_until = '', 0.0
        self.text.bind('<Button-1>', self._click)
        bind_menu(self.text, self._context, add=None)  # GUI-2-166 (Mac M2)

    def set_note(self, text: str, clock=time.monotonic):
        """ A6 (R75): a short answer (forward now: started / why not) as the first line for NOTE_S """
        self._note, self._note_until = str(text or ''), clock() + NOTE_S
        self.update_snapshot(self._snap, clock)

    def update_snapshot(self, snap, clock=time.monotonic):
        self._snap = snap
        lines = build_lines(snap, self._tr)
        if self._note and clock() < self._note_until:
            lines = [([(self._note, 'muted')], None)] + lines
        content = tuple(tuple(segments) for segments, _target in lines)
        if content == self._content:
            return
        self._content = content
        self._targets = {index + 1: target for index, (_seg, target) in enumerate(lines) if target}
        text = self.text
        pos = text.yview()[0]
        text.configure(state=tk.NORMAL)
        text.delete('1.0', tk.END)
        for segments, _target in lines:
            for part, tag in segments:
                text.insert(tk.END, part, (tag, 'indent') if tag else 'indent')
            text.insert(tk.END, '\n')
        text.configure(state=tk.DISABLED)
        text.yview_moveto(pos)

    def _target_at(self, event):
        line = int(self.text.index(f'@{event.x},{event.y}').split('.')[0])
        return self._targets.get(line)

    def _click(self, event):
        target = self._target_at(event)
        if target and self._on_select is not None:
            self._on_select(*target)

    def _context(self, event):
        target = self._target_at(event)
        if not target or target[0] != 'partner' or self._on_action is None:
            return
        call = target[1]
        blocked = any(p.get('call') == call and p.get('state') == bs.ST_BLOCKED
                      for p in (self._snap or {}).get('partners', []))
        if self._menu is not None:
            self._menu.destroy()
        menu = self._menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=f"{self._tr('bbs_st_act_now')} ({call})",
                         command=lambda: self._on_action(ACT_NOW, call))
        if blocked:
            menu.add_command(label=self._tr('bbs_st_act_unblock'), command=lambda: self._on_action(ACT_UNBLOCK, call))
        else:
            menu.add_command(label=self._tr('bbs_st_act_block'), command=lambda: self._on_action(ACT_BLOCK, call))
            menu.add_command(label=self._tr('bbs_st_act_unblock'), command=lambda: self._on_action(ACT_UNBLOCK, call))
        popup_menu(menu, event.x_root, event.y_root)

    def destroy(self):
        if self._menu is not None:
            try:
                self._menu.destroy()
            except tk.TclError:
                pass        # already gone with the window
            self._menu = None
        super().destroy()


def run_action(bbs, action: str, call: str) -> bool:
    """ Tk callback -> BBS core function (no direct state access from the GUI) """
    if bbs is None:
        return False
    fnc = {ACT_NOW: 'fwd_now', ACT_BLOCK: 'fwd_block', ACT_UNBLOCK: 'fwd_unblock'}.get(action)
    method = getattr(bbs, fnc, None) if fnc else None
    return bool(method(call)) if method else False
