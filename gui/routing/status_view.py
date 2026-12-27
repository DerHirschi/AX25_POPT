"""
Compact routing status (ROADMAP 6.4 / 6.5.4): traffic lights per area and the
link schematic with state arrows. One widget, used in the side frame of the main
window (both instances) and on the overview tab of the routing window.

update(snap) only rewrites the text when it changed (no flicker); a click on a
line calls on_select(area, key), e.g. ('links', 'TEST01|2').
"""
from __future__ import annotations
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.routing import status_model as sm
from gui.routing.common import palette, STATE_SYMBOL, peer_tag, fmt_ms, fmt_age, node_name, fmt_bytes

TYPE_SHORT = {'I': 'I ', 'N+': 'N+', 'N': 'N ', 'N-': 'N-', 'F': 'F ', 'L': 'L ', 'L+': 'L+', 'L-': 'L-'}


class RoutingStatusView(ttk.Frame):
    def __init__(self, master, on_select=None, show_circuits=True, height=14):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._on_select = on_select
        self._show_circuits = show_circuits
        self._watch = sm.CircuitWatch()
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
            pass
        colors = palette(self)
        for tag, color in colors.items():
            self.text.tag_configure(tag, foreground=color)
        self.text.tag_configure('head', font='TkHeadingFont')
        # narrow side frames: wrapped lines continue below the text column, not below the symbol
        indent = tkfont.nametofont('TkFixedFont').measure('x' * 12)
        self.text.tag_configure('indent', lmargin2=indent)
        self.text.tag_configure('muted', foreground=colors['off'])
        self.text.configure(state=tk.DISABLED)
        self._content = None
        self._targets = {}           # line number -> (area, key)
        self.text.bind('<Button-1>', self._click)

    # ---- content ---------------------------------------------------------------------
    def update_snapshot(self, snap: dict | None):
        lines = self._build(snap)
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

    def _build(self, snap) -> list:
        """List of (segments, target); segments: [(text, tag), ...]."""
        s = self._getTabStr
        if not snap or 'status' not in snap:
            return [([(s('rt_st_waiting'), 'muted')], None)]
        status = snap['status']
        lines = []
        head = node_name(status.get('alias', ''), status.get('node_call', '') or '-')
        state = sm.engine_state_text(s, status)
        lines.append(([(f"{head}   {state}".rstrip(), 'head')], ('overview', '')))
        durations = self._watch.update(snap.get('circuits', []))
        rows = [
            ('engine',) + sm.engine_light(snap),
            ('circuits',) + sm.circuits_light(snap, durations),
            ('bridge',) + sm.bridge_light(snap),
        ]
        if 'ip' in snap:
            rows.append(('ip',) + sm.ip_light(snap))
        if 'traffic' in snap:
            rows.append(('traffic',) + sm.traffic_light(snap))
        for area, light, info in rows:
            lines.append(([(f'{STATE_SYMBOL[light]} ', light), (f'{s("rt_st_" + area):<9} ', ''),
                           (self._area_text(area, info), '')], (area, '')))
        lines.append(([('─' * 34, 'muted')], None))
        for peer in snap.get('peers', []):
            tag = peer_tag(peer)
            state = sm.link_state(peer)
            arrow = '──' + STATE_SYMBOL[tag]
            typ = TYPE_SHORT.get(peer.get('typ', ''), peer.get('typ', ''))
            if not peer.get('enabled', True):
                detail = s('rt_state_off')
            elif state == 'connecting':
                detail = s('rt_state_connecting')
            elif state in ('up', 'static'):
                detail = f"{fmt_ms(peer.get('quality'))} ms"
                if peer.get('contime') and not peer.get('internal'):
                    detail += f"  {fmt_age(peer['contime'])}"
            elif peer.get('on_demand'):
                detail = s('rt_state_on_demand')
            else:
                detail = s('rt_state_down')
            lines.append(([(f"{peer.get('call', ''):<9} ", ''), (arrow, tag), (f'  {typ} ', ''), (detail, tag)],
                          ('links', f"{peer.get('call')}|{peer.get('port_id')}")))
        if self._show_circuits:
            for cir in snap.get('circuits', []):
                state = cir.get('state', '')
                tag = 'up' if state == 'Conn' else 'wait'
                flags = ''
                if cir.get('busy') or cir.get('peer_busy'):
                    flags = ' choke'
                    tag = 'wait'
                if durations.get((cir.get('index'), cir.get('my_id')), 0) > sm.hang_sec(snap) and state != 'Conn':
                    tag = 'down'
                arrow = '──►' if cir.get('outgoing') else '◄──'
                lines.append(([(f"{cir.get('user_call', ''):<9} ", ''), (arrow, tag),
                               (f" {cir.get('l3node', ''):<9} {state} w{cir.get('window', '')}{flags}", tag)],
                              ('circuits', str(cir.get('index')))))
        return lines

    def _area_text(self, area: str, info: dict) -> str:
        s = self._getTabStr
        if area == 'engine':
            age = int(time.time() - info['last_change']) if info.get('last_change') else 0
            text = s('rt_st_engine_text').format(nodes=info['nodes'], links=info['links'],
                                                 age=fmt_age(info['last_change']) if age else '-')
            if info.get('suspect') or info.get('dead'):
                text += ', ' + s('rt_st_check_text').format(suspect=info['suspect'], dead=info['dead'])
            if info.get('probation'):
                text += ', ' + s('rt_st_check_probation').format(num=info['probation'])
            return text
        if area == 'circuits':
            return s('rt_st_circuits_text').format(**info)
        if area == 'bridge':
            if info['blocked']:
                return s('rt_st_bridge_blocked').format(num=len(info['blocked']))
            return s('rt_st_bridge_open')
        if area == 'ip':
            if not info['my_ip']:
                return s('rt_st_ip_off')
            return s('rt_st_ip_text').format(**info)
        if area == 'traffic':
            if not info['minutes']:
                return s('rt_st_traffic_wait')
            text = s('rt_st_traffic_text').format(minutes=info['minutes'], rx=fmt_bytes(info['rx']),
                                                  tx=fmt_bytes(info['tx']))
            if info['load'] is not None:
                text += '  ' + s('rt_st_traffic_load').format(port=info['port'], load=f"{info['load']:.0f}")
            return text
        return ''

    def _click(self, event):
        if self._on_select is None:
            return
        line = int(self.text.index(f'@{event.x},{event.y}').split('.')[0])
        target = self._targets.get(line)
        if target:
            self._on_select(*target)
