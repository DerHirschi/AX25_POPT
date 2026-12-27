"""R73 (user, 2.127.91): the MAIL box of the system schema showed POP3 and NNTP only - bbs.mailsrv_state has SMTP
too since R70 (bbs/mail_server/manager.SERVERS). Now SMTP has its line (state, clients, TLS / local / plain), its
detail line (address, sessions, TLS) and counts for the mail -> security line (security service 'smtp', the name
the SMTP server reports with). The real LocalClient, a frozen snapshot. RFC 5737 addresses, ports 10093+n."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from bbs import bbs_ui_port_mailsrv  # noqa: F401  (registers bbs.mailsrv_*)
from core.ui_port.plain import freeze, plain
from gui.schema import model as m
from gui.schema import sources as src

try:
    from tests.test_gui_schema_mail_box import StubMgr, server
except ImportError:
    from test_gui_schema_mail_box import StubMgr, server


def view(security=None, **servers):
    mail = {name: servers.get(name) or server(running=False, port=10094 + i)
            for i, name in enumerate(('pop3', 'nntp', 'smtp'))}
    return m.build_view({'ts': 1.0, 'mail': mail, 'security': security, 'ports': []})


class TestSmtpInTheBox(unittest.TestCase):
    def test_the_servers_are_those_of_the_bbs(self):
        from bbs.mail_server.manager import SERVERS
        from bbs.mail_server.smtp_server import SERVICE
        self.assertEqual(m.MAIL_SERVERS, SERVERS)
        self.assertIn(SERVICE, m.MAIL_SERVERS)          # the security service has the server's name

    def test_smtp_alone_makes_the_box(self):
        node = view(smtp=server(tls=True, clients=3, port=10096)).nodes['mail']
        self.assertEqual(node.lines, [f'SMTP ●{m.NBSP}3 · TLS'])
        self.assertEqual(node.state, m.ACTIVE)
        self.assertIn('SMTP: 192.0.2.5:10096', ' '.join(node.notes))

    def test_plain_smtp_warns_and_local_smtp_does_not(self):
        node = view(smtp=server(port=10096)).nodes['mail']
        self.assertEqual(node.state, m.WARN)
        self.assertEqual(len(node.lines), 2)
        self.assertTrue(node.lines[1].startswith('⚠ SMTP'))
        node = view(smtp=server(bind='127.0.0.1', port=10096)).nodes['mail']
        self.assertEqual(len(node.lines), 1)
        self.assertNotEqual(node.state, m.WARN)

    def test_all_three_in_order(self):
        node = view(pop3=server(tls=True), nntp=server(tls=True, port=10095),
                    smtp=server(tls=True, port=10096)).nodes['mail']
        self.assertEqual([line.split(' ')[0] for line in node.lines], ['POP3', 'NNTP', 'SMTP'])

    def test_smtp_counts_for_the_line_to_security(self):
        sec = [{'service': 'pop3', 'port_id': None, 'level': 'full', 'alarm': 'calm', 'sentence': 'p'},
               {'service': 'smtp', 'port_id': None, 'level': 'half', 'alarm': 'calm', 'sentence': 's'}]
        edge = [e for e in view(sec, pop3=server(tls=True), smtp=server(tls=True, port=10096)).edges
                if e.a == 'mail']
        self.assertEqual([(e.sec_level, e.sec_service) for e in edge], [('half', 'smtp')])
        edge = [e for e in view(sec, pop3=server(tls=True)).edges if e.a == 'mail'][0]
        self.assertEqual((edge.sec_level, edge.sec_service), ('full', 'pop3'))     # smtp off: not counted


class TestSmtpThroughTheFacade(unittest.TestCase):
    def test_real_client_frozen_snapshot(self):
        from bbs_facade_world import FacadeWorld
        bbs = mock.MagicMock()
        bbs.mail_servers.return_value = StubMgr(freeze(plain(
            {'pop3': server(running=False), 'nntp': server(running=False, port=10095),
             'smtp': server(tls=True, clients=1, port=10096)})))
        world = FacadeWorld(self, bbs, role='admin')
        mail = src.facade_mail(world.client)
        self.assertEqual(set(mail), {'pop3', 'nntp', 'smtp'})
        self.assertEqual(m.build_view({'ts': 1.0, 'mail': mail}).nodes['mail'].lines, [f'SMTP ●{m.NBSP}1 · TLS'])


if __name__ == '__main__':
    unittest.main()
