"""PRIO 143 with the load factors of PRIO 131 (user 28.12.): the live table form x1, x10, x20, x50 (tests/routing_shape)
through net.graph, the GUI model (network picture, NET/ROM node list, map labels) and the NetromFrame of the route
audit. Measured times are logged as 'SCALE x<f> ...' lines; the bounds catch a hang, not a slow computer (vps:
Python 3.8). Calls MD<n>xxx; the Tk part needs a display."""
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import core.netgraph.netgraph_ui_port as ng
from cfg.logger_config import logger
from core.ui_port import queries, wire
from gui.netmap import map_view, model
from routing_shape import counts, make_engine
from tests.display_ok import display_ok

GRAPH_MAX = 30.0        # s: net.graph of the table (a slow query, in its own thread)
MODEL_MAX = 5.0         # s: parse, view, node list and map items of one answer (Tk thread: the frame's answer)
FRAME_MAX = 5.0         # s: the NetromFrame takes one answer (Tk thread)
NETROM_LAYERS = ['ax25', 'netrom']
_TABLES = {}


def say(factor, what, seconds, extra=''):
    logger.warning(f'SCALE x{factor:g} {what}: {seconds:.3f} s {extra}'.rstrip())


def frozen_answer(answer):
    """ as the client gets it: through the wire """
    return wire.loads(wire.dumps(answer))


def graph_answer(factor, port_id=-1):
    """ net.graph of the table: (answer, seconds) """
    from test_ui_port_s2_facade import fake_core
    if factor not in _TABLES:
        _TABLES.clear()
        _TABLES[factor] = make_engine(factor)
    eng = _TABLES[factor]
    core = fake_core()
    core.get_routing_engine = lambda: eng
    ng.cache_clear()
    t0 = time.perf_counter()
    got = ng._net_graph(core, since_h=24, layers=NETROM_LAYERS, port_id=port_id, call='', depth=0,
                        limit_nodes=ng.GRAPH_NODES_MAX, limit_edges=ng.GRAPH_EDGES_MAX)
    took = time.perf_counter() - t0
    ng.cache_clear()
    return eng, got, took


class ScaleNetmap:
    """ mixin: FACTOR """
    FACTOR = 1

    def test_net_graph_and_model(self):
        eng, got, took = graph_answer(self.FACTOR)
        size = len(wire.dumps(got).encode('utf-8'))
        say(self.FACTOR, 'p143 net_graph', took, f'{size} bytes, {len(got["stations"])} stations, {counts(eng)}, '
                                                 f'truncated {got["truncated"]}')
        self.assertLess(took, GRAPH_MAX)
        self.assertLessEqual(size, queries.RESULT_MAX_BYTES)
        t0 = time.perf_counter()
        graph = model.parse_graph(frozen_answer(got))
        view = model.build_view(graph, model.ViewFilter(view='netrom', layers=frozenset(model.LAYERS)))
        rows = model.node_rows(graph)
        markers, _paths, _n = map_view.map_items(view)
        took = time.perf_counter() - t0
        say(self.FACTOR, 'p143 model', took, f'{len(view.stations)} stations in view, {len(rows)} node rows, '
                                             f'{len(markers)} markers')
        self.assertLess(took, MODEL_MAX)
        self.assertTrue(rows)
        self.assertLessEqual(len(rows), model.NODE_ROWS_MAX)
        self.assertGreater(len(view.stations), min(len(eng.db.nodes), 100))

    def test_port_filter_keeps_routes(self):
        """ P143 (a) at size: a link's port shows its reported routes, not only the link """
        eng, got, took = graph_answer(self.FACTOR, port_id=1)
        on_port = {p.call for p in eng.db.peers if p.port_id == 1}
        say(self.FACTOR, 'p143 net_graph port 1', took, f'{len(got["stations"])} stations, {len(on_port)} links')
        self.assertLess(took, GRAPH_MAX)
        self.assertTrue(on_port)
        graph = model.parse_graph(frozen_answer(got))
        view = model.build_view(graph, model.ViewFilter(view='netrom', layers=frozenset(model.LAYERS), port=1))
        # the answer is capped at size (x50: 1500 stations), so ask for many routes, not more than links
        self.assertGreater(len(set(view.stations) - on_port), min(len(on_port), 100))

    def test_netrom_frame_takes_the_answer(self):
        if not display_ok():
            raise unittest.SkipTest('needs a display (xvfb-run)')
        import tkinter as tk
        from gui.netmap.frames import NetromFrame
        from test_gui_netmap_frames import _Client
        _eng, got, _took = graph_answer(self.FACTOR)
        answer = frozen_answer(got)
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        lang = mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', lambda: 1)
        lang.start()
        self.addCleanup(lang.stop)
        client = _Client()
        frame = NetromFrame(root, SimpleNamespace(ui_client=client))
        self.addCleanup(frame.destroy)
        frame.start()
        t0 = time.perf_counter()
        client.answer('net.graph', answer)
        root.update()
        took = time.perf_counter() - t0
        listed = len(frame.nodes.get_children(''))
        t0 = time.perf_counter()
        frame.target_var.set('JN58')
        frame.find()
        root.update()
        find = time.perf_counter() - t0
        say(self.FACTOR, 'p143 netrom_frame', took, f'{listed} nodes listed, find {find:.3f} s')
        self.assertLess(took, FRAME_MAX)
        self.assertLess(find, FRAME_MAX)
        self.assertTrue(listed)
