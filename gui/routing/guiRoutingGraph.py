import tkinter as tk
from tkinter import ttk

import networkx as nx
from gui import plt
from gui import FigureCanvasTkAgg, NavigationToolbar2Tk

from cfg.constant import COLOR_MAP
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab

PROTOCOL_COLORS = {
    'NET/ROM': '#4FC3F7',
    'INP': '#81C784',
    'FlexNet': '#FFD54F',
    'ROSE': '#E57373',
    'LOCAL': '#CE93D8',
    'IP': '#90A4AE',
}


class GraphFrame(ttk.Frame):
    def __init__(self, master, routing_engine, parent_win):
        super().__init__(master)
        self._routing_engine = routing_engine
        self._parent_win = parent_win
        fg, bg = COLOR_MAP.get(parent_win.style_name, ('#000000', '#d9d9d9'))
        self._bg = bg
        self._fg = fg
        self._pos = None
        self._getTabStr = lambda sk: get_strTab(sk, POPT_CFG.get_guiCFG_language())

        self._build_ui()

    def _build_ui(self):
        ctrl_frame = ttk.Frame(self)
        ctrl_frame.pack(fill=tk.X, padx=5, pady=5)

        ttk.Label(ctrl_frame, text=self._getTabStr('filter')).pack(side=tk.LEFT, padx=(0, 5))
        self._proto_filter = tk.StringVar(value='All')
        proto_combo = ttk.Combobox(ctrl_frame, textvariable=self._proto_filter,
                                    values=['All', 'NET/ROM', 'INP', 'FlexNet', 'ROSE', 'LOCAL'],
                                    width=12, state='readonly')
        proto_combo.pack(side=tk.LEFT)
        proto_combo.bind('<<ComboboxSelected>>', lambda e: self._draw())

        self._fig_frame = ttk.Frame(self)
        self._fig_frame.pack(fill=tk.BOTH, expand=True)

        self._fig, self._ax = plt.subplots(figsize=(8, 5))
        self._fig.set_facecolor('#000000')
        self._ax.set_facecolor('#000000')
        self._canvas = FigureCanvasTkAgg(self._fig, master=self._fig_frame)
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self._canvas.get_tk_widget().configure(bg='black')

        toolbar_frame = ttk.Frame(self._fig_frame)
        toolbar_frame.pack(fill=tk.X)
        self._toolbar = NavigationToolbar2Tk(self._canvas, toolbar_frame)
        self._toolbar.update()

        self._draw()

    def _draw(self):
        if not self._routing_engine:
            return
        self._ax.clear()
        routes = self._routing_engine.get_all_routes()
        proto_filter = self._proto_filter.get()
        if proto_filter != 'All':
            routes = [r for r in routes if r.get('protocol', '').upper() == proto_filter.upper()]

        G = nx.DiGraph()
        for route in routes:
            dest = route.get('dest', '')
            via = route.get('via', '') or route.get('via_call', '')
            proto = route.get('protocol', 'UNKNOWN')
            quality = route.get('quality', 100)
            metric = route.get('metric', 100)
            src = route.get('source', '')
            color = PROTOCOL_COLORS.get(proto, '#ffffff')

            if via:
                G.add_edge(via, dest, color=color, quality=quality, protocol=proto, metric=metric, source=src)
            else:
                G.add_node(dest, color=color, quality=quality, protocol=proto, source=src)

        if not G.nodes:
            self._ax.text(0.5, 0.5, self._getTabStr('no_data'),
                          ha='center', va='center', color='gray', fontsize=14,
                          transform=self._ax.transAxes)
            self._canvas.draw()
            return

        if self._pos is None or len(self._pos) != len(G.nodes):
            self._pos = nx.spring_layout(G, k=1.5, iterations=50)
        pos = self._pos

        node_colors = []
        for node in G.nodes:
            nd = G.nodes[node]
            node_colors.append(nd.get('color', '#4FC3F7'))
        edge_colors = [d.get('color', '#ffffff') for _, _, d in G.edges(data=True)]
        edge_widths = [min(max(d.get('quality', 100) / 50, 0.5), 4.0) for _, _, d in G.edges(data=True)]

        nx.draw(G, pos, ax=self._ax, with_labels=True,
                node_color=node_colors, node_size=400,
                font_size=7, font_color='white',
                edge_color=edge_colors, width=edge_widths,
                arrows=True, arrowsize=10)

        self._fig.tight_layout(pad=0)
        self._canvas.draw()

    def _refresh(self):
        self._draw()
