"""R48 (user, KOORDINATION>GUI-143): system schema - no line runs through a box that is not one of its ends.
The user saw DIGI <-> P1 AXIP (chosen path) through the ROUTER box; the TNC-Emu security line ran through the
CONVERSE box. Checked for every edge (the chosen path is drawn on the same polylines) in many layouts and
sizes, Tk-free. Also: a box text that had to be cut ('…') shows all of it in a tooltip (BBS/FWD error).
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import tkinter as tk
import unittest

from gui.schema import model as m
from gui.schema.canvas import SchemaCanvas, edge_routes, overlaps, segments
from gui.schema.demo import demo_inputs

# canvas sizes: the schema in a 1280x720 / 1536x810 window, the minimum, a big one and the compact drawing
SIZES = ((1240, 560), (1500, 650), (900, 520), (1600, 1000), (700, 420), (620, 380))
PORT_TYPES = ('KISSSER', 'KISSTCP', 'AX25KERNEL', 'AGWPE-TCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL', 'AXIP',
              'TELNET')


def crossings(view, width, height) -> list:
    """ [(edge, box)]: a segment of the edge's line runs through the inside of a box that is not its end """
    boxes = SchemaCanvas._layout(None, view, width, height)
    found = []
    for e, pts, _mid, _side, _k in edge_routes(view, boxes):
        for (x1, y1), (x2, y2) in segments(pts):
            for nid, (bx, by, bw, bh) in boxes.items():
                if nid in (e.a, e.b):
                    continue
                if max(x1, x2) > bx + 1 and min(x1, x2) < bx + bw - 1 and \
                        max(y1, y2) > by + 1 and min(y1, y2) < by + bh - 1:
                    found.append((f'{e.a}-{e.b}', nid))
    return sorted(set(found))


def _ports(types, digi=False):
    return [dict(id=i, typ=t, name=t, running=True, digi=digi, rx_bytes=1, tx_bytes=1) for i, t in enumerate(types)]


def cases() -> dict:
    base = demo_inputs(1000.0, 3)
    out = {'demo': base}
    v = copy.deepcopy(base)
    v['ports'][3]['digi'] = True                     # the user's picture: the digi also on the AXIP port
    out['digi_axip'] = v
    v = copy.deepcopy(base)
    for p in v['ports']:
        p['digi'] = True
    out['digi_all'] = v
    out['all_types'] = dict(base, ports=_ports(PORT_TYPES))
    out['all_types_digi'] = dict(base, ports=_ports(PORT_TYPES, digi=True))
    out['many_radio'] = dict(base, ports=_ports(('KISSSER',) * 5 + ('TNC-EMU-TCP-SRV',) * 3 + ('AXIP',), True))
    out['many_ip'] = dict(base, ports=_ports(('KISSSER',) + ('AXIP',) * 4 + ('TELNET',) * 4, True))
    out['echo'] = dict(base, rx_echo={'on': True, 'rules': [(0, 1, ()), (1, 0, ()), (0, 2, ()), (3, 0, ())]})
    mail = {'pop3': {'running': True, 'tls': True, 'bind': '192.0.2.5', 'port': 10094, 'clients': 1},
            'nntp': {'running': True, 'tls': False, 'bind': '192.0.2.5', 'port': 10095, 'clients': 0}}
    out['mail'] = dict(base, mail=mail)                                         # R63: MAIL box under APRS-IS
    out['mail_many_ip'] = dict(out['many_ip'], mail=mail)
    out['mail_all_types'] = dict(out['all_types_digi'], mail=mail)
    aprs_srv = {'running': True, 'clients': 2, 'exposure': 'public'}
    out['aprs_srv'] = dict(out['mail'], aprs_srv=aprs_srv)                       # R63: line APRS-IS -> security
    out['aprs_srv_many_ip'] = dict(out['mail_many_ip'], aprs_srv=aprs_srv)
    out['no_data'] = {'ts': 1000.0}
    # PRIO 133 (user): the remote GUI box at the top and the service boxes of the IP column ('+n' when too many)
    out['rgui_on'] = dict(out['aprs_srv_many_ip'], web=rgui_web())
    out['all_services'] = all_services()
    out['all_services_few_ports'] = dict(all_services(), ports=_ports(('KISSSER', 'KISSSER', 'KISSSER', 'AXIP'), True))
    return out


def rgui_web(running=True, sessions=2, remote_system=True) -> dict:
    """ schema.state['web'] with the remote GUI listener on (TLS, 2 clients) - no address in the box """
    areas = {'bbs': {'running': True, 'tls': True, 'sessions': 1, 'address': ['192.0.2.5', 10093]},
             'sys': {'running': False, 'problem': 'off'},
             'gui': {'running': running, 'tls': True, 'sessions': sessions, 'loopback': False,
                     'address': ['192.0.2.5', 10094] if running else None, 'problem': '' if running else 'off'}}
    return {'areas': areas, 'sys_available': True,
            'gui_cfg': {'enabled': running, 'port': 10094, 'tls': True, 'loopback': False,
                        'remote_system': remote_system}}


def all_services() -> dict:
    """ PRIO 133 test case all_services: 8 radio and 6 IP ports ('+n' on both sides), every service of the IP
        column mixed (on, warning, fault, off, no data) and the remote GUI on """
    base = cases_base()
    mail = {'pop3': {'running': True, 'tls': True, 'bind': '192.0.2.5', 'port': 10095, 'clients': 1},
            'nntp': {'running': True, 'tls': False, 'bind': '192.0.2.5', 'port': 10096, 'clients': 0}}
    # ids as the demo's security lines know them (3 AXIP, 4 TELNET); the digi on two ports only
    ports = _ports(('AXIP',) * 4 + ('TELNET',) * 2 + ('KISSSER',) * 8)
    for p in ports[5:8]:
        p['digi'] = True
    return dict(base, ports=ports, mail=mail,
                aprs_srv={'running': True, 'clients': 2, 'exposure': 'local'}, web=rgui_web(),
                mqtt={'state': 'auth_failed', 'queued': 3}, ip_srv={'on': 2, 'listening': 1, 'waiting': 1},
                ftp={'running': False, 'problem': 'off'}, prp={'running': True, 'sessions': 1},
                fs={'running': False})


def cases_base() -> dict:
    return demo_inputs(1000.0, 3)


class TestNoLineThroughABox(unittest.TestCase):
    def test_no_line_crosses_a_foreign_box(self):
        bad = []
        for name, inp in cases().items():
            view = m.build_view(inp, None, lambda k: k)
            for width, height in SIZES:
                bad += [(name, width, height, c) for c in crossings(view, width, height)]
        self.assertEqual(bad, [], bad)

    def test_no_shared_segment_in_window_sizes(self):
        """ the moved router and the detours keep GUI-61 (no two lines share a piece) for the usual stations;
            very many ports and the compact drawing may still share pieces (not crossing a box) """
        bad = []
        for name in ('demo', 'digi_axip', 'digi_all', 'all_types', 'all_types_digi', 'many_radio', 'echo',
                     'mail', 'mail_all_types', 'aprs_srv', 'no_data'):
            view = m.build_view(cases()[name], None, lambda k: k)
            for width, height in SIZES[:4]:
                boxes = SchemaCanvas._layout(None, view, width, height)
                bad += [(name, width, height, o) for o in overlaps(edge_routes(view, boxes))]
        self.assertEqual(bad, [], bad)

    def test_no_box_on_another(self):
        """ without port data the 'no data' box held the slot of the web box (both at (4, 0)) """
        for name, inp in cases().items():
            slots = [n.slot for n in m.build_view(inp, None, lambda k: k).nodes.values()]
            self.assertEqual(len(slots), len(set(slots)), name)

    def test_chosen_path_lies_on_drawn_lines(self):
        """ the chosen path is drawn along the edges: every step of a connection path is an edge """
        view = m.build_view(cases()['digi_axip'], None, lambda k: k)
        keys = {(e.a, e.b) for e in view.edges} | {(e.b, e.a) for e in view.edges}
        steps = [(c.uid, a, b) for c in view.conns for a, b in zip(c.path, c.path[1:]) if (a, b) not in keys]
        self.assertEqual(steps, [])

    def test_router_not_beside_digi(self):
        """ the horizontal way DIGI <-> right ports at the digi's height is free: no stage in the digi row """
        row = m.STAGES['digi'][1]
        self.assertEqual([n for n, (col, r) in m.STAGES.items() if r == row and col > m.STAGES['digi'][0]], [])

    def test_crossing_is_found(self):
        """ the check itself: the old slot of the router (2, 0) is found """
        old = dict(m.STAGES)
        try:
            m.STAGES['router'] = (2, 0)
            view = m.build_view(cases()['digi_axip'], None, lambda k: k)
        finally:
            m.STAGES.clear()
            m.STAGES.update(old)
        self.assertIn(('port:3-digi', 'router'), crossings(view, 1240, 560))


class TestBoxText(unittest.TestCase):
    ERR = 'MD2BOX: session error, partner closed the link'

    def test_model_keeps_whole_error(self):
        view = m.build_view(dict(demo_inputs(1000.0, 3), bbs={'active': 0, 'queued': 1, 'held': 0,
                                                               'last_error': self.ERR}), None, lambda k: k)
        self.assertIn(self.ERR, view.nodes['bbs'].lines)

    def test_tooltip_only_for_cut_box(self):
        try:
            root = tk.Tk()
        except tk.TclError as ex:   # no display
            raise unittest.SkipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        canvas = SchemaCanvas(root, lambda k: k)
        canvas.configure(width=1240, height=560)
        view = m.build_view(dict(demo_inputs(1000.0, 3), bbs={'active': 0, 'queued': 1, 'held': 0,
                                                               'last_error': self.ERR}), None, lambda k: k)
        canvas._view = view
        canvas._draw(view, 1240, 560)
        self.assertIn('…', canvas.itemcget(canvas._texts['bbs'], 'text'))
        self.assertIn(self.ERR, canvas.full_text('bbs'))
        self.assertEqual(canvas.full_text('router'), '')
        canvas._box_tip._node = 'bbs'
        self.assertIn(self.ERR, canvas._box_tip.text)
        canvas._draw(view, 620, 380)                    # compact: title only, the tooltip has the lines
        self.assertIn(self.ERR, canvas.full_text('bbs'))


if __name__ == '__main__':
    unittest.main()
