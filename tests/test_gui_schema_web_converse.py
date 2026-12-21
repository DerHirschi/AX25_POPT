import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""System schema SW1 / SC1: service box 'WEB' (DEV-Web status()) with its line to security, stage 'CONVERSE'
(DEV-Converse host_status()) - states as in DEV-GUI/berichte/SKIZZE_SCHEMA_WEB_CONVERSE.md."""
import unittest
from unittest import mock

from gui.schema import model as m
from gui.schema import sources as src
from gui.schema.demo import demo_inputs

TS = 10000.0


def area(running=True, sessions=0, problem='', tls=True, loopback=False, proxy=False):
    return {'running': running, 'address': ['192.0.2.10', 8080] if running else None, 'sessions': sessions,
            'problem': 'off' if not running and not problem else problem, 'tls': running and tls,
            'loopback': running and loopback, 'proxy': running and proxy}


def web(bbs=None, sys=None, sys_available=False):
    return {'areas': {'bbs': bbs or area(running=False), 'sys': sys or area(running=False)},
            'sys_available': sys_available}


def conv(state='up', up=2, active=2, locked=0, since=None, reason='', participants=None):
    out = {'state': state, 'up': up, 'active': active, 'links': active, 'locked': locked, 'reason': reason,
           'since': since, 'enabled': state != 'off', 'hostname': 'TEST01', 'ssid': 0, 'trace': False}
    if participants is not None:
        out['participants'] = participants
    return out


def view(**changes):
    inputs = demo_inputs(TS, 1)
    inputs.update(changes)
    return m.build_view(inputs)


class TestWebBox(unittest.TestCase):
    def test_place_and_line(self):
        v = view()
        node = v.nodes['web']
        self.assertEqual((node.kind, node.side), ('service', 'ip'))
        ip_ports = sum(1 for n in v.nodes.values() if n.kind == 'port' and n.side == 'ip')
        self.assertEqual(node.slot, (4, ip_ports))                  # under the IP ports, before MCAST
        self.assertEqual(v.nodes['mcast'].slot, (4, ip_ports + 1))
        self.assertEqual(v.nodes['aprsis'].slot, (4, ip_ports + 2))
        self.assertEqual(v.edge('web', 'security').proto, 'TCP')

    def test_never_switched_on_is_off(self):
        node = view(web=web()).nodes['web']
        self.assertEqual((node.state, node.lines), (m.OFF, ['sy_off']))

    def test_running_idle_ok_with_sessions_active(self):
        self.assertEqual(view(web=web(bbs=area())).nodes['web'].state, m.OK)
        node = view(web=web(bbs=area(sessions=2))).nodes['web']
        self.assertEqual(node.state, m.ACTIVE)
        # PRIO 48: protection, converse over the web (demo: 1), both areas
        self.assertEqual(node.lines, [f'BBS ●{m.NBSP}2 · TLS', '↳ Converse 1', 'SYS ○'])

    def test_switched_on_but_not_started_warns(self):
        node = view(web=web(bbs=area(running=False, problem='port in use'))).nodes['web']
        self.assertEqual(node.state, m.WARN)
        self.assertEqual(node.lines, ['BBS ✖ sy_web_no_start', 'SYS ○'])
        self.assertIn('BBS: port in use', node.notes)

    def test_unencrypted_on_the_network_warns(self):
        node = view(web=web(bbs=area(tls=False))).nodes['web']
        self.assertEqual(node.state, m.WARN)
        self.assertIn('⚠ BBS sy_web_plain', node.lines)
        for safe in (dict(tls=True), dict(tls=False, loopback=True), dict(tls=False, proxy=True)):
            self.assertEqual(view(web=web(bbs=area(**safe))).nodes['web'].state, m.OK, safe)
        self.assertFalse(m.web_plain(area(running=False, tls=False)))

    def test_address_only_in_the_detail_panel(self):
        node = view(web=web(bbs=area(sessions=1))).nodes['web']
        self.assertFalse(any('192.0.2.10' in line for line in node.lines))
        self.assertTrue(any('192.0.2.10:8080' in note for note in node.notes))

    def test_sys_not_available_is_a_note_only(self):
        node = view(web=web(bbs=area(), sys_available=False)).nodes['web']
        self.assertEqual(node.state, m.OK)
        self.assertIn('sy_web_sys_na', node.notes)
        self.assertNotIn('sy_web_sys_na', view(web=web(bbs=area(), sys_available=True)).nodes['web'].notes)

    def test_no_data(self):
        v = view(web=None)
        self.assertEqual(v.nodes['web'].state, m.NODATA)
        self.assertEqual(v.sources['web'], 'none')

    def test_line_shows_the_weaker_protection_of_running_areas(self):
        lines = [{'service': 'web_bbs', 'port_id': None, 'level': 'full', 'alarm': 'calm', 'sentence': 'bbs'},
                 {'service': 'web_sys', 'port_id': None, 'level': 'half', 'alarm': 'calm', 'sentence': 'sys'}]
        e = view(web=web(bbs=area()), security=lines).edge('web', 'security')
        self.assertEqual((e.sec_level, e.sec_service), ('full', 'web_bbs'))     # sys does not run
        e = view(web=web(bbs=area(), sys=area()), security=lines).edge('web', 'security')
        self.assertEqual((e.sec_level, e.sec_service), ('half', 'web_sys'))
        e = view(web=web(), security=lines).edge('web', 'security')
        self.assertEqual(e.sec_text, 'sy_not_watched')                        # nothing runs
        self.assertEqual(e.state, m.OFF)


class TestConverseStage(unittest.TestCase):
    def test_place_and_line(self):
        v = view()
        self.assertEqual(v.nodes['converse'].slot, m.STAGES['converse'])
        self.assertIsNotNone(v.edge('host', 'converse'))       # short line beside the host: no label
        self.assertEqual(len({n.slot for n in v.nodes.values()}), len(v.nodes))     # no two boxes on one slot

    def test_off_and_no_partner(self):
        self.assertEqual((view(converse=conv('off')).nodes['converse'].state,
                          view(converse=conv('off')).nodes['converse'].lines), (m.OFF, ['sy_off']))
        node = view(converse=conv('none', up=0, active=0)).nodes['converse']
        self.assertEqual((node.state, node.lines), (m.OFF, ['sy_conv_none']))

    def test_up_is_active(self):
        node = view(converse=conv('up', participants=5)).nodes['converse']
        self.assertEqual(node.state, m.ACTIVE)
        self.assertEqual(node.lines, ['Links 2/2', 'sy_users 5'])

    def test_connecting_warns_only_after_60_s(self):
        node = view(converse=conv('connecting', up=1, since=TS - 30)).nodes['converse']
        self.assertEqual(node.state, m.OK)
        self.assertEqual(node.lines, ['sy_igate_connecting 1/2'])
        self.assertEqual(view(converse=conv('connecting', up=1, since=TS - 90)).nodes['converse'].state, m.WARN)

    def test_error_warns_with_the_reason_in_the_detail_panel(self):
        node = view(converse=conv('error', up=1, reason='MD2XYZ refused. Try later.')).nodes['converse']
        self.assertEqual(node.state, m.WARN)
        self.assertEqual(node.lines[0], '⚠ Links 1/2')
        self.assertIn('MD2XYZ refused.', node.notes)

    def test_locked_partners_warn(self):
        node = view(converse=conv('up', locked=1)).nodes['converse']
        self.assertEqual(node.state, m.WARN)
        self.assertIn('sy_locked 1', node.lines)

    def test_host_name_only_in_the_detail_panel(self):
        node = view(converse=conv('up')).nodes['converse']
        self.assertFalse(any('TEST01' in line for line in node.lines))
        self.assertIn('Host TEST01', node.notes)

    def test_no_data(self):
        self.assertEqual(view(converse=None).nodes['converse'].state, m.NODATA)


class _Svc:
    def __init__(self, status):
        self._status = status

    def status(self):
        return self._status


class TestSources(unittest.TestCase):
    def test_web_not_started_is_off_not_no_data(self):
        with mock.patch('web.service.get_web_service', return_value=None):
            got = src.SchemaSources._web()
        self.assertEqual(got['areas']['bbs'], {'running': False, 'problem': 'off'})
        self.assertIn('sys_available', got)

    def test_web_status_is_copied(self):
        status = {'bbs': area(sessions=1), 'sys': area(running=False)}
        with mock.patch('web.service.get_web_service', return_value=_Svc(status)):
            got = src.SchemaSources._web()
        self.assertEqual(got['areas']['bbs']['sessions'], 1)
        got['areas']['bbs']['sessions'] = 9
        self.assertEqual(status['bbs']['sessions'], 1)

    def test_converse_host_status_and_participants(self):
        lc = mock.Mock()
        lc.host_status.return_value = conv('up')
        lc.get_participant_count.return_value = 4
        core = mock.Mock()
        core.get_loConverse.return_value = lc
        got = src.SchemaSources(core, start=lambda target: None)._converse()
        self.assertEqual((got['state'], got['participants']), ('up', 4))
        core.get_loConverse.return_value = None
        self.assertIsNone(src.SchemaSources(core, start=lambda target: None)._converse())

    def test_converse_runs_in_its_own_thread(self):
        runs = []
        core = mock.Mock()
        sources = src.SchemaSources(core, start=lambda target: runs.append(target))
        with mock.patch.object(src.SchemaSources, '_web', return_value=None):
            sources.collect()
        self.assertEqual(len(runs), 2)          # conns and converse, never in the Tk thread


if __name__ == '__main__':
    unittest.main()
