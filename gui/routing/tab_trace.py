"""Tab 'Route trace' (ROADMAP 6.1/6.2, TNN 'NODES <call>'): all known ways to a destination
from the local routing table, and the NET/ROM Record Route (NRR) results as a path
(boxes per hop, outbound and return way, missing hops '?', error reasons).

'Check route' sends exactly one NRR request over the best way; TNN does the same
(TNN manual (N)ODES <call>). The frame costs about 20 bytes plus 8 bytes per hop on every
hop, out and back. NRR carries no per-hop times, only the total time is known."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.routing.common import SortableTree, fmt_ms, fmt_age, fmt_clock, palette, theme_background, theme_foreground
from gui.routing.tab_nodes import ROUTE_COLUMNS
from gui.gui_classes.guiCL_tooltip import Tooltip

RESULT_COLUMNS = [('time', 'rt_col_time', 70, tk.CENTER), ('dest', 'rt_col_dest', 90),
                  ('via', 'rt_col_first_hop', 90, tk.CENTER),
                  ('status', 'rt_col_state', 70, tk.CENTER), ('rtt', 'rt_col_total_time', 80, tk.CENTER),
                  ('by', 'rt_col_requester', 80, tk.CENTER), ('text', 'rt_col_content', 520)]
# colour of a result row / of the path by NRR status; 'not_reached' (NETROM-108: our request came back over a loop,
# the destination was never reached) gets its own colour, everything else that is not 'ok' is an error
STATUS_TAG = {'ok': 'up', 'not_reached': 'wait'}
STATUS_TEXT = {'not_reached': 'rt_nrr_not_reached'}


def status_tag(status: str) -> str:
    return STATUS_TAG.get(status, 'down')


MISSING_TAG = 'nrr_missing'          # canvas items of a hop '?' (NETROM-109: node without NRR entry)


class PathTip(Tooltip):
    """ tooltip on the path canvas: text_of(tags) of the items under the mouse ('' = no tip) """

    def __init__(self, canvas, text_of, **kw):
        self._text_of = text_of
        self._tags = ()
        self._pointer = (0, 0)
        super().__init__(canvas, lambda: self._text_of(self._tags), focus=False, **kw)
        canvas.bind('<Motion>', self._motion, add='+')

    def tags_at(self, x: int, y: int) -> tuple:
        canvas = self._widget
        tags = set()
        for item in canvas.find_overlapping(x - 2, y - 2, x + 2, y + 2):
            tags.update(canvas.gettags(item))
        return tuple(sorted(tags))

    def _motion(self, event):
        self._pointer = (event.x, event.y)
        tags = self.tags_at(event.x, event.y)
        if tags != self._tags:
            self._tags = tags
            self._hide()
            if self._text_of(tags):
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty() + y, 20


def turn_hop(hops: list) -> str:
    """ call of the hop where a 'not_reached' request turned (hop 'turn', NETROM-108), '' if none """
    return next((str(h.get('call', '')) for h in hops if isinstance(h, dict) and h.get('turn')), '')


class TraceTab(ttk.Frame):
    parts = ('nodes', 'peers', 'nrr', 'check')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(bar, text=s('rt_lbl_dest')).pack(side=tk.LEFT)
        self._dest = tk.StringVar(self)
        entry = ttk.Entry(bar, textvariable=self._dest, width=12)
        entry.pack(side=tk.LEFT, padx=4)
        entry.bind('<Return>', lambda _e: self._mark())
        ttk.Button(bar, text=s('rt_btn_show_ways'), command=self._mark).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_check_route'), command=self._check).pack(side=tk.LEFT, padx=2)
        self._via_btn = ttk.Button(bar, text=s('rt_btn_check_via'), command=self._check_via)
        self._via_btn.pack(side=tk.LEFT, padx=2)
        self._block_btn = ttk.Button(bar, text=s('rt_btn_block'), command=self._toggle_block)
        self._block_btn.pack(side=tk.LEFT, padx=2)
        ttk.Label(bar, text=s('rt_hint_nrr_cost')).pack(side=tk.LEFT, padx=10)
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        ways = ttk.LabelFrame(pane, text=s('rt_trace_ways'))
        self._ways_info = ttk.Label(ways, text='')
        self._ways_info.pack(anchor='w', padx=4)
        self.ways = SortableTree(ways, ROUTE_COLUMNS, height=5)
        self.ways.pack(fill=tk.BOTH, expand=True)
        self.ways.tree.bind('<<TreeviewSelect>>', lambda _e: self._update_via())
        self.ways.row_menu(self.ways.call_entries(window, 'peer'))
        results = ttk.LabelFrame(pane, text=s('rt_trace_results'))
        self.results = SortableTree(results, RESULT_COLUMNS, height=6)
        self.results.pack(fill=tk.BOTH, expand=True)
        self.results.tree.bind('<<TreeviewSelect>>', lambda _e: self._draw_selected())
        self.results.row_menu(self.results.call_entries(window, 'dest'))
        path = ttk.LabelFrame(pane, text=s('rt_trace_path'))
        self._canvas = tk.Canvas(path, height=130, highlightthickness=0)
        if theme_background(self):
            self._canvas.configure(background=theme_background(self))
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas.bind('<Configure>', lambda _e: self._draw_selected())
        self.path_tip = PathTip(self._canvas, self.path_tip_text)
        pane.add(ways, weight=2)
        pane.add(results, weight=2)
        pane.add(path, weight=1)
        self._snap = {}
        self._colors = palette(self)
        self.dirty = False

    def _mark(self):
        self.dirty = True

    def select_item(self, call: str):
        self._dest.set(call)
        self.dirty = True

    def update_snapshot(self, snap):
        s = self._getTabStr
        self._snap = snap
        dest = self._dest.get().strip().upper()
        node = next((n for n in snap.get('nodes', []) if n['call'] == dest or (n['alias'] or '').upper() == dest),
                    None)
        rows = []
        if node is None:
            self._ways_info.configure(text=s('rt_trace_unknown').format(dest=dest) if dest else '')
        else:
            self._ways_info.configure(text=s('rt_trace_ways_info').format(
                name=f"{node['alias']}:{node['call']}" if node['alias'] else node['call'],
                best=node['best_peer'] or '-', q=fmt_ms(node['best_quality']), hops=node['hops'],
                ip=node['ip'] or '-'))
            for route in node['routes']:
                best = node['best_peer'] == route['peer']
                rows.append((f"{route['peer']}|{route['port_id']}", (
                    route['peer'] + (' *' if best else '') + (' ⊘' if (node['call'], route['peer']) in self._manual_blocks() else ''),
                    route['typ'], route['port_id'],
                    fmt_ms(route['route_quality']), fmt_ms(route['quality']), route['lt'],
                    route['timeout'] or s('rt_fixed'), route['reported'], fmt_age(route['updated'])),
                    ('own' if best else ('up' if route['quality'] else 'off'),)))
        self.ways.set_rows(rows)
        self._update_via()
        result_rows = []
        for result in snap.get('nrr', []):
            tag = status_tag(result['status'])
            result_rows.append((str(result['seq']), (
                fmt_clock(result['finished']), result['dest'],
                f"{result.get('via', '')}{' !' if result.get('forced') else ''}", self._status_text(result['status']),
                f"{result['rtt'] * 1000:.0f} ms" if result['rtt'] else '-', result.get('requester', ''),
                result['text']), (tag,)))
        self.results.set_rows(result_rows)
        if result_rows and not self.results.selected():
            last = result_rows[-1][0]
            self.results.tree.selection_set(last)
            self.results.tree.see(last)

    def path_tip_text(self, tags) -> str:
        return self._getTabStr('rt_nrr_missing_tip') if MISSING_TAG in tags else ''

    def _status_text(self, status: str) -> str:
        key = STATUS_TEXT.get(status)
        return self._getTabStr(key) if key else status

    def not_reached_text(self, result: dict) -> str:
        """ own line under the path for 'not_reached': loop, destination not reached, where it turned """
        hop = turn_hop(result.get('hops', []))
        if hop:
            return self._getTabStr('rt_nrr_not_reached_at').format(dest=result.get('dest', '?'), hop=hop)
        return self._getTabStr('rt_nrr_not_reached_line').format(dest=result.get('dest', '?'))

    def _selected_way(self) -> str:
        iid = self.ways.selected()
        return iid.split('|')[0] if iid else ''

    def _manual_blocks(self) -> set:
        return {tuple(p) for p in (self._snap.get('check') or {}).get('manual', [])}

    def _update_via(self):
        """'Check over this way' only for a selected neighbour that reports the destination."""
        iid = self.ways.selected()
        ok = bool(iid) and 'off' not in self.ways.tree.item(iid, 'tags')
        self._via_btn.state(['!disabled'] if ok else ['disabled'])
        dest = self._dest_call()
        way = (dest, self._selected_way())
        self._block_btn.state(['!disabled'] if iid and dest else ['disabled'])
        self._block_btn.configure(text=self._getTabStr('rt_btn_unblock' if way in self._manual_blocks()
                                                       else 'rt_btn_block'))

    def _dest_call(self) -> str:
        dest = self._dest.get().strip().upper()
        node = next((n for n in self._snap.get('nodes', []) if n['call'] == dest or (n['alias'] or '').upper() == dest),
                    None)
        return node['call'] if node else ''

    def _toggle_block(self):
        engine = self._win.engine
        dest, nbr = self._dest_call(), self._selected_way()
        if engine is None or not dest or not nbr:
            return
        blocked = (dest, nbr) not in self._manual_blocks()
        text = self._getTabStr('rt_done_blocked' if blocked else 'rt_done_unblocked').format(dest=dest, nbr=nbr)
        self._win.submit(engine.admin.check_block, dest, nbr, blocked, done_text=text)

    def _check_via(self):
        via = self._selected_way()
        if via:
            self._check(via)

    def _check(self, via: str = ''):
        engine = self._win.engine
        dest = self._dest.get().strip().upper()
        if engine is None or not dest:
            return

        def done(result, error):
            if error is not None or result is None:
                return
            uid, err = result
            if err:
                self._win.set_status(err)
            else:
                self._win.set_status(self._getTabStr('rt_done_nrr_sent').format(dest=dest))
        self._win.submit(engine.route_trace, dest, 'GUI', via, on_done=done)

    def _draw_selected(self):
        canvas = self._canvas
        canvas.delete('all')
        self._colors = palette(self)          # theme may have changed
        if theme_background(self):
            canvas.configure(background=theme_background(self))
        iid = self.results.selected()
        result = next((r for r in self._snap.get('nrr', []) if str(r['seq']) == iid), None)
        if result is None:
            return
        hops = []
        for hop in result.get('hops', []):
            if isinstance(hop, dict):
                hops.append(hop)
            else:
                text = str(hop)
                hops.append(dict(call=text.rstrip('*'), echo=text.endswith('*'), missing=text == '?', reason=''))
        not_reached = result['status'] == 'not_reached'
        if not hops:
            canvas.create_text(10, 20, anchor='w', fill=self._colors[status_tag(result['status'])],
                               text=self.not_reached_text(result) if not_reached else result['text'])
            return
        width = max(canvas.winfo_width(), 300)
        box_w = max(60, min(110, (width - 20) // max(1, len(hops)) - 14))
        x, y = 10, 40
        echo_seen = False
        for index, hop in enumerate(hops):
            if hop.get('missing'):
                color, dash = self._colors['down'], (3, 2)
            elif hop.get('echo'):
                color, dash = self._colors['own'], None
                echo_seen = True
            else:
                color, dash = (self._colors['static'] if echo_seen else self._colors['up']), None
            if hop.get('turn'):                 # NETROM-108: here our request turned back, the destination unreached
                color, dash = self._colors['wait'], None
                canvas.create_text(x + box_w / 2, y + 50, text='↺ ' + self._getTabStr('rt_nrr_turn'), fill=color)
            tags = (MISSING_TAG,) if hop.get('missing') else ()
            # the frame is filled with the canvas colour so that the whole box (not only its line) is under the mouse
            canvas.create_rectangle(x, y, x + box_w, y + 36, outline=color, width=3 if hop.get('turn') else 2,
                                    dash=dash, tags=tags, fill=canvas.cget('background'))
            label = hop.get('call', '?') + ('*' if hop.get('echo') else '')
            canvas.create_text(x + box_w / 2, y + 18, text=label, fill=color, font='TkFixedFont', tags=tags)
            if hop.get('reason'):
                canvas.create_text(x + box_w / 2, y + 50, text=hop['reason'], fill=self._colors['down'])
            if index < len(hops) - 1:
                canvas.create_line(x + box_w, y + 18, x + box_w + 14, y + 18, arrow=tk.LAST, fill=color)
            x += box_w + 14
        summary = self._getTabStr('rt_trace_summary').format(
            status=self._status_text(result['status']), rtt=f"{result['rtt'] * 1000:.0f}" if result['rtt'] else '-',
            hops=sum(1 for h in hops if not h.get('missing')))
        canvas.create_text(10, 14, anchor='w', text=summary, fill=theme_foreground(self))
        if not_reached:
            canvas.create_text(10, y + 68, anchor='w', text=self.not_reached_text(result), fill=self._colors['wait'])
