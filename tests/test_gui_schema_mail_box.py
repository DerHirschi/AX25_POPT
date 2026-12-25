"""R63 (KOORDINATION>GUI-2): MAIL box of the system schema - the mail servers of the BBS (POP3, NNTP) from
bbs.mailsrv_state (DEV-BBS) over the S2 facade: per running server state and protection (TLS / plain / local
only), one line mail -> security with the weaker level, addresses only in the detail panel, no box while no server
runs. The source asks a real LocalClient; the manager hands out a frozen snapshot (Mapping, not dict)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_ui_port_mailsrv  # noqa: F401  (registers bbs.mailsrv_*, as core/ui_port/areas.py)
from core.ui_port.plain import freeze, plain
from gui.schema import model as m
from gui.schema import sources as src

TLS_REASON = 'tls_off'


def server(running=True, clients=0, bind='192.0.2.5', port=10094, tls=False, problem=''):
    return {'running': running, 'problem': problem, 'bind': bind, 'port': port, 'clients': clients,
            'logged_in': clients, 'tls': tls, 'tls_reason': TLS_REASON, 'on': running, 'allow_plain': not tls,
            'security': True}


def view(pop3=None, nntp=None, security=None):
    mail = {'pop3': pop3 or server(running=False), 'nntp': nntp or server(running=False, port=10095)}
    return m.build_view({'ts': 1.0, 'mail': mail, 'security': security, 'ports': []})


class TestMailBox(unittest.TestCase):
    def test_no_box_without_a_running_server(self):
        self.assertNotIn('mail', view().nodes)
        self.assertNotIn('mail', view(pop3=server(running=False, problem='bind')).nodes)
        self.assertNotIn('mail', m.build_view({'ts': 1.0}).nodes)        # not admin: no data, no box
        self.assertFalse([e for e in view().edges if e.a == 'mail'])

    def test_protection_per_server(self):
        for kw, *line in ((dict(tls=True), 'POP3 ● · TLS'), (dict(bind='127.0.0.1'), 'POP3 ● · sy_web_local'),
                          (dict(bind='::1'), 'POP3 ● · sy_web_local'), ({}, 'POP3 ●', '⚠ POP3 sy_web_plain')):
            with self.subTest(kw=kw):
                self.assertEqual(view(pop3=server(**kw)).nodes['mail'].lines, line)
        node = view(pop3=server(tls=True, clients=2), nntp=server(bind='127.0.0.1', port=10095))
        self.assertEqual(node.nodes['mail'].lines, [f'POP3 ●{m.NBSP}2 · TLS', 'NNTP ● · sy_web_local'])
        self.assertEqual(node.nodes['mail'].state, m.ACTIVE)
        self.assertEqual(view(nntp=server()).nodes['mail'].state, m.WARN)
        self.assertNotIn('SMTP', ' '.join(node.nodes['mail'].lines))

    def test_addresses_only_in_the_detail_panel(self):
        node = view(pop3=server(tls=True)).nodes['mail']
        self.assertNotIn('192.0.2.5', ' '.join(node.lines))
        self.assertIn('192.0.2.5:10094', ' '.join(node.notes))

    def test_line_to_security_has_the_weaker_level(self):
        sec = [{'service': 'pop3', 'port_id': None, 'level': 'full', 'alarm': 'calm', 'sentence': 'p'},
               {'service': 'nntp', 'port_id': None, 'level': 'half', 'alarm': 'calm', 'sentence': 'n'}]
        edge = [e for e in view(pop3=server(tls=True), nntp=server(tls=True), security=sec).edges if e.a == 'mail']
        self.assertEqual([(e.b, e.proto, e.sec_level, e.sec_service) for e in edge],
                         [('security', 'TCP', 'half', 'nntp')])
        edge = [e for e in view(pop3=server(tls=True), security=sec).edges if e.a == 'mail'][0]
        self.assertEqual((edge.sec_level, edge.sec_service), ('full', 'pop3'))     # nntp is off: not counted


class TestMailRows(unittest.TestCase):
    def test_many_ip_ports_fold_one_earlier(self):
        """ the MAIL box takes a port row: as many rows as without it (host-router line, R50) """
        ports = [dict(id=i, typ='AXIP', name='AXIP', running=True) for i in range(8)]
        rows = lambda v: max(n.slot[1] for n in v.nodes.values())
        plain_view = m.build_view({'ts': 1.0, 'ports': ports})
        mail_view = m.build_view({'ts': 1.0, 'ports': ports, 'mail': {'pop3': server(tls=True)}})
        self.assertEqual(rows(mail_view), rows(plain_view))
        self.assertEqual((mail_view.nodes['more:ip'].title, mail_view.nodes['more:ip'].slot), ('+4', (4, 4)))
        few = [dict(id=i, typ='AXIP', name='AXIP', running=True) for i in range(5)]
        self.assertNotIn('more:ip', m.build_view({'ts': 1.0, 'ports': few, 'mail': {'pop3': server()}}).nodes)


class StubMgr:
    def __init__(self, state):
        self._state = state

    def state(self):
        return self._state


class TestMailSource(unittest.TestCase):
    def world(self, state, role='admin'):
        from bbs_facade_world import FacadeWorld
        bbs = mock.MagicMock()
        bbs.mail_servers.return_value = StubMgr(freeze(plain(state)))
        return FacadeWorld(self, bbs, role=role)

    def test_real_client_frozen_snapshot(self):
        world = self.world({'pop3': server(tls=True, clients=1), 'nntp': server(running=False)})
        mail = src.facade_mail(world.client)
        self.assertEqual(set(mail), {'pop3', 'nntp'})
        self.assertEqual(set(mail['pop3']), set(src.MAIL_FIELDS))      # tls_reason, allow_plain ... stay out
        self.assertEqual(m.build_view({'ts': 1.0, 'mail': mail}).nodes['mail'].lines, [f'POP3 ●{m.NBSP}1 · TLS'])

    def test_operator_gets_no_box(self):
        world = self.world({'pop3': server(tls=True)}, role='operator')
        self.assertIsNone(src.facade_mail(world.client))

    def test_facade_source_adds_mail(self):
        ui = SimpleNamespace(query=lambda name: {'schema.state': {'ts': 1.0},
                                                 'bbs.mailsrv_state': freeze(plain({'pop3': server()}))}[name])
        self.assertEqual(src.FacadeSource(ui)()['mail']['pop3']['port'], 10094)


if __name__ == '__main__':
    unittest.main()
