"""PRIO 133 (user, R75): the remote GUI visible in the Security Center and in the system schema; the further IP
services in boxes of their own.
(a) Security Center > situation > watched services: the remote GUI listener with address, port, TLS and state, also
    while it is off (then the address and port that are set).
(b) system schema: a flat box REMOTE GUI at the top (a band under the header, over SECURITY and the IP column, so
    the lines of row 0 run below it): state, port, TLS, logged-in clients; a line to SECURITY with its security
    circle (line_states of the service 'gui'), dashed while off. The box displaces nothing: the nine rows stay.
IP column: web, mcast, aprsis, mail, ftp, ip_srv, mqtt, prp, fs in this fixed order; too many for the rows left
under the ports: the disturbed and active ones first, the quiet ones folded into one '+n' box.
Core: schema.state['web']['gui_cfg'] (no address), 'mqtt' and 'ip_srv' - only states and numbers.
Calls MD<n>xxx, ports from 10093, addresses RFC 5737."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.schema import model as m
from gui.schema.canvas import LEGEND_H, TEXT_Y, SchemaCanvas, edge_routes
from gui.security import model as sm
from test_gui_schema_no_box_crossing import cases, crossings, rgui_web
from test_gui_schema_r50_layout import CANVAS_SIZES

TR = lambda k: k        # noqa: E731


def view_of(name, **changes):
    return m.build_view(dict(cases()[name], **changes), None, TR)


class TestRguiBox(unittest.TestCase):
    def test_on_with_port_tls_clients_no_address(self):
        node = view_of('rgui_on').nodes['rgui']
        text = ' '.join(node.lines)
        self.assertIn('sy_rgui_clients 2', text)
        self.assertIn('sy_rgui_port 10094', text)
        self.assertIn('TLS', text)
        self.assertNotIn('192.0.2.5', text)                 # the address only in the detail panel
        self.assertIn('192.0.2.5:10094', ' '.join(node.notes))
        self.assertIn('⚠ sy_rgui_system', node.lines)       # system access over the net: warned
        self.assertEqual(node.state, m.WARN)

    def test_on_without_system_access(self):
        node = view_of('rgui_on', web=rgui_web(remote_system=False)).nodes['rgui']
        self.assertEqual(node.state, m.ACTIVE)
        node = view_of('rgui_on', web=rgui_web(sessions=0, remote_system=False)).nodes['rgui']
        self.assertEqual(node.state, m.OK)

    def test_always_there(self):
        off = view_of('rgui_on', web=rgui_web(running=False)).nodes['rgui']
        self.assertEqual(off.state, m.OFF)
        self.assertTrue(off.lines[0].startswith('○ sy_off'))
        self.assertIn('sy_rgui_port 10094', ' '.join(off.lines))      # what is set
        never = view_of('demo', web={'areas': {'bbs': {'running': False}}}).nodes['rgui']
        self.assertEqual(never.state, m.OFF)                # not configured: off, no port
        nodata = m.build_view({'ts': 1.0}, None, TR).nodes['rgui']
        self.assertEqual(nodata.state, m.NODATA)

    def test_fault_without_security(self):
        view = view_of('rgui_on', web=rgui_web(remote_system=False), security_state=('down', 'down'))
        self.assertEqual(view.nodes['rgui'].state, m.FAULT)

    def test_line_to_security_with_its_circle(self):
        lines = [{'service': 'gui', 'port_id': None, 'level': 'half', 'alarm': 'calm', 'sentence': 'watched'}]
        view = view_of('rgui_on', security=lines)
        edge = view.edge('rgui', 'security')
        self.assertIsNotNone(edge)
        self.assertEqual((edge.proto, edge.sec_level, edge.sec_text), ('TCP', 'half', 'watched'))
        off = view_of('rgui_on', web=rgui_web(running=False)).edge('rgui', 'security')
        self.assertEqual(off.state, m.OFF)                  # dashed, as a port that is off


class TestStripLayout(unittest.TestCase):
    def test_band_at_the_top_nothing_displaced(self):
        for name in ('rgui_on', 'all_services', 'aprs_srv_many_ip'):
            view = view_of(name)
            for width, height in CANVAS_SIZES:
                boxes = SchemaCanvas._layout(None, view, width, height)
                sx, sy, sw, sh = boxes['rgui']
                others = [b for k, b in boxes.items() if k != 'rgui']
                self.assertLess(sy + sh, min(b[1] for b in others), (name, width))      # above every box
                self.assertGreaterEqual(sx, boxes['security'][0] - 1)
                self.assertLessEqual(sx + sw, width)
                self.assertLessEqual(max(b[1] + b[3] for b in others), height - LEGEND_H, (name, width))   # no scroll
                for k, (_x, _y, _w, h) in boxes.items():
                    if k != 'rgui' and k != 'router':
                        self.assertGreaterEqual(h, TEXT_Y + 15, (name, width, k))     # a text line of 15 px fits
                self.assertEqual(crossings(view, width, height), [], (name, width))

    def test_line_goes_straight_down(self):
        view = view_of('rgui_on')
        for width, height in CANVAS_SIZES:
            boxes = SchemaCanvas._layout(None, view, width, height)
            pts = next(p for e, p, *_r in edge_routes(view, boxes) if e.a == 'rgui')
            xs = {round(pts[i], 1) for i in range(0, len(pts), 2)}
            self.assertEqual(len(xs), 1)                    # one vertical line into SECURITY's top
            self.assertAlmostEqual(pts[-1], boxes['security'][1], places=3)


class TestServiceColumn(unittest.TestCase):
    def test_all_services_disturbed_first_fixed_order(self):
        view = view_of('all_services')
        shown = [n.id for n in sorted(view.nodes.values(), key=lambda n: n.slot) if n.id in m.SERVICE_ORDER]
        self.assertEqual(shown, [s for s in m.SERVICE_ORDER if s in shown])           # the fixed order
        self.assertIn('mail', shown)                        # warning (NNTP plain)
        self.assertIn('mqtt', shown)                        # fault (login refused)
        more = view.nodes[m.SVC_MORE]
        self.assertEqual(more.title, f'+{9 - len(shown)}')
        self.assertIn('FTP', more.lines[0])
        rows = [n.slot[1] for n in view.nodes.values() if n.slot[0] == 4]
        self.assertLessEqual(max(rows) + 1, m.MAX_IP_ROWS)
        self.assertEqual(more.slot[1], max(rows))           # '+n' is the last row
        slots = [n.slot for n in view.nodes.values()]
        self.assertEqual(len(slots), len(set(slots)))

    def test_a_disturbed_one_always_comes_in(self):
        """ a service with a problem takes the place of an active one; the ones shown keep their order """
        order = lambda v: [s for s in m.SERVICE_ORDER if s in v.nodes]     # noqa: E731
        calm = view_of('all_services')
        self.assertEqual(order(calm), ['web', 'mail', 'mqtt'])
        bad = view_of('all_services', prp={'running': False, 'problem': 'bind'})
        self.assertEqual(order(bad), ['mail', 'mqtt', 'prp'])
        self.assertIn('WEB', bad.nodes[m.SVC_MORE].lines[0])
        roomy = view_of('all_services_few_ports')       # one IP port: eight rows - only the quiet ones folded
        self.assertEqual(order(roomy), ['web', 'mcast', 'aprsis', 'mail', 'ip_srv', 'mqtt', 'prp'])
        self.assertEqual(roomy.nodes[m.SVC_MORE].lines, ['FTP, FS/PACSAT'])
        self.assertEqual(roomy.nodes[m.SVC_MORE].state, m.OFF)

    def test_everything_fits_without_fold(self):
        view = view_of('demo', mqtt={'state': 'connected'}, ip_srv={'on': 0})
        self.assertNotIn(m.SVC_MORE, view.nodes)
        for sid in ('web', 'mcast', 'aprsis', 'mqtt', 'ip_srv'):
            self.assertIn(sid, view.nodes)
        self.assertEqual(view.nodes['mqtt'].state, m.ACTIVE)
        self.assertEqual(view.nodes['ip_srv'].state, m.OFF)
        self.assertIsNotNone(view.edge('mqtt', 'security'))

    def test_without_source_no_box(self):
        view = view_of('demo')
        for sid in ('mqtt', 'ip_srv', 'ftp', 'prp', 'fs'):
            self.assertNotIn(sid, view.nodes)

    def test_redacted_source_is_a_box_without_data(self):
        """ R78 (KOORDINATION>GUI-2-98): every box looks the same for an odd part - MQTT, the IP servers, FTP: a
            box with state unknown ('***' masked: 'hidden' with its hint; another form: no data); no exception """
        for odd, line in (('***', 'sy_masked'), (['***'], 'sy_no_data'), (5, 'sy_no_data')):
            for sid in ('mqtt', 'ip_srv', 'ftp'):
                with self.subTest(odd=odd, sid=sid):
                    nodes = view_of('demo', **{sid: odd}).nodes
                    self.assertEqual(nodes[sid].state, m.NODATA)
                    self.assertEqual(nodes[sid].lines, [line])
                    self.assertEqual('sy_masked_hint' in nodes[sid].notes, odd == '***')

    def test_old_cases_unchanged(self):
        """ before PRIO 133 the column held web, mcast, aprsis (+ mail): those cases fold nothing """
        for name in ('demo', 'mail', 'many_ip', 'mail_many_ip', 'aprs_srv_many_ip'):
            self.assertNotIn(m.SVC_MORE, view_of(name).nodes, name)

    def test_ip_srv_and_mqtt_states(self):
        nodes = view_of('demo', ip_srv={'on': 2, 'listening': 0, 'waiting': 2}, mqtt={'state': 'waiting'}).nodes
        self.assertEqual(nodes['ip_srv'].state, m.WARN)
        self.assertEqual(nodes['mqtt'].state, m.WARN)
        nodes = view_of('demo', ip_srv={'on': 1, 'listening': 0, 'error': 1}).nodes
        self.assertEqual(nodes['ip_srv'].state, m.WARN)


class TestSecurityCenter(unittest.TestCase):
    S = staticmethod(lambda k: k)

    def test_running(self):
        line = sm.rgui_line({'running': True, 'address': ['192.0.2.5', 10094], 'tls': True, 'sessions': 2},
                            {'port': 10094}, self.S)
        self.assertEqual(line, 'gui sec_rgui_name TCP 192.0.2.5:10094 · sec_rgui_tls · sec_rgui_on')

    def test_off_shows_what_is_set(self):
        line = sm.rgui_line(None, {'host': '127.0.0.1', 'port': 10094, 'tls_cert': '', 'tls_key': ''}, self.S)
        self.assertEqual(line, 'gui sec_rgui_name TCP 127.0.0.1:10094 · sec_rgui_no_tls · sec_rgui_off')

    def test_problem_and_unknown(self):
        line = sm.rgui_line({'running': False, 'problem': 'bind'}, {'port': 10094}, self.S)
        self.assertTrue(line.endswith('sec_rgui_problem'))
        self.assertEqual(sm.rgui_line(None, None, self.S), '')

    def test_redacted_host_is_hidden_not_guessed(self):
        """ SECURITY-8: a redacted or empty host never falls back to 127.0.0.1 """
        for host in ('***', '', None, ['***'], 5):
            with self.subTest(host=host):
                line = sm.rgui_line(None, {'host': host, 'port': 10094}, self.S)
                self.assertIn('TCP sec_rgui_hidden:10094', line)
                self.assertNotIn('127.0.0.1', line)
        line = sm.rgui_line({'running': True, 'address': ['***', 10094]}, {'port': 10094}, self.S)
        self.assertIn('TCP sec_rgui_hidden:10094', line)
        line = sm.rgui_line(None, {'port': 10094}, self.S)          # key host not there: the default
        self.assertIn('TCP 127.0.0.1:10094', line)

    def test_texts_in_every_language(self):
        from cfg.string_tab_mon import STR_TABLE_MON
        from cfg.string_tab_security import STR_TABLE_SECURITY
        for table, keys in ((STR_TABLE_SECURITY, ('sec_rgui_name', 'sec_rgui_on', 'sec_rgui_off', 'sec_rgui_problem',
                                                  'sec_rgui_no_tls', 'sec_rgui_hidden')),
                            (STR_TABLE_MON, ('sy_rgui', 'sy_rgui_clients', 'sy_rgui_no_tls', 'sy_rgui_system',
                                             'sy_mqtt_auth_failed', 'sy_ip_srv', 'sy_ip_listening'))):
            for key in keys:
                self.assertEqual(len(table[key]), 11, key)


class TestCoreSources(unittest.TestCase):
    def test_gui_cfg_without_address(self):
        from core import schema_sources as ss
        cfg = {'gui': {'enabled': True, 'host': '192.0.2.5', 'port': 10094, 'tls_cert': 'c.pem', 'tls_key': 'k.pem',
                       'remote_system': True}}
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', return_value=cfg):
            facts = ss.gui_cfg_facts()
        self.assertEqual(facts, {'enabled': True, 'port': 10094, 'tls': True, 'loopback': False,
                                 'remote_system': True})
        self.assertNotIn('192.0.2.5', repr(facts))
        self.assertNotIn('pem', repr(facts))

    def test_ip_srv_counts_only(self):
        from core import schema_sources as ss
        from core.routing.ip import ip_servers
        st = {'kernel_enabled': True, 'kernel_ip': '192.0.2.9', 'servers': {'bbs': {'on': True}, 'web': {'on': False}},
              'listeners': [{'name': 'bbs', 'state': ip_servers.LISTENING, 'port': 10093}]}
        with mock.patch.object(ip_servers, 'state', return_value=st):
            got = ss.SchemaSources._ip_srv()
        self.assertEqual(got, {'on': 1, 'listening': 1, 'waiting': 0, 'error': 0, 'kernel': True})

    def test_mqtt_never_the_broker(self):
        from core import schema_sources as ss
        src = ss.SchemaSources.__new__(ss.SchemaSources)
        svc = mock.Mock()
        svc.status.return_value = {'state': 'connected', 'broker': 'b***', 'sent': 4, 'dropped': 0, 'queued': 1}
        src._core = mock.Mock(_mqtt=svc)
        self.assertEqual(src._mqtt(), {'state': 'connected', 'sent': 4, 'dropped': 0, 'queued': 1})


if __name__ == '__main__':
    unittest.main()
