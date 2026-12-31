""" KOORDINATION R83 point 6 (host masking): the hosts plain where the local user interface shows them, masked
where they leave it - for a remote client without standing (admin on TLS / loopback, secret_gate.standing) and
in every export. Statistics (security, mcast: the providers give them plain, stats.cached masks the address
columns), the audit export and the CSV of the event list (audit.export_event), netrep / bbs.mailsrv_state
(masked_for), routing.link_addresses (the free texts). Inventions only: calls MD<n>xxx, addresses RFC 5737. """
import threading
import unittest
from types import SimpleNamespace

import core.statistics.stats_ui_port as su
from cfg.log_helpers import mask_host
from core.statistics import audit, audit_export
from core.statistics.types import ColumnDef, Event, Table, TableDef
from core.ui_port import leaks
from core.ui_port.clients import registry
from test_ui_port_s2_facade import cid, fake_core

IP_A, IP_B = '192.0.2.41', '198.51.100.42'


class HostHub:
    """ one provider 'sec' with the table 'top' (host in column 0) and 'plain' (no address column) """

    def describe(self, provider):
        if provider != 'sec':
            return None
        tables = [TableDef('top', 't', [ColumnDef('host', 'c'), ColumnDef('n', 'c', 'count')]),
                  TableDef('plain', 't', [ColumnDef('call', 'c'), ColumnDef('n', 'c', 'count')])]
        return {'id': 'sec', 'tables': [t.to_dict() for t in tables]}

    def _cache_key(self, kind, provider, args):
        return repr((kind, provider, sorted(args.items())))

    def lookup(self, kind, provider, callback=None, max_age=30.0, **args):
        if args.get('table_id') == 'top':
            return Table('top', [[IP_A, 5], [IP_B, 4], ['', 1]], total=['Total', 10]), False
        return Table('plain', [['MD2ABC', 3]]), False


class StatsTable(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_statistics = lambda: HostHub()

    def ask(self, client, table_id='top'):
        return su._cached(self.core, kind='table', provider='sec', args={'table_id': table_id}, max_age=30.0,
                          offset=0, client=client)

    def net(self, role='admin', plain=False):
        client = cid(self.core, 'net', role)
        registry(self.core).get(client).plain = plain
        return client

    def test_local_plain(self):
        rows = self.ask(cid(self.core, 'local', 'admin'))['value']['rows']
        self.assertEqual([r[0] for r in rows], [IP_A, IP_B, ''])

    def test_net_without_standing_masked(self):
        for role in ('operator', 'admin'):
            with self.subTest(role=role):
                got = self.ask(self.net(role))['value']
                self.assertEqual([r[0] for r in got['rows']], ['***', '***', ''])     # empty stays 'no host'
                self.assertEqual([r[1] for r in got['rows']], [5, 4, 1])
                self.assertEqual(got['total'], ['Total', 10])
                self.assertNotIn(IP_A, str(got))

    def test_net_admin_with_standing_plain(self):
        rows = self.ask(self.net('admin', plain=True))['value']['rows']
        self.assertEqual([r[0] for r in rows], [IP_A, IP_B, ''])

    def test_operator_plain_transport_still_masked(self):
        rows = self.ask(self.net('operator', plain=True))['value']['rows']
        self.assertEqual(rows[0][0], '***')

    def test_table_without_address_column_unchanged(self):
        self.assertEqual(self.ask(self.net(), 'plain')['value']['rows'], [['MD2ABC', 3]])

    def test_memo_not_changed(self):
        """ the masked answer builds new rows; the local one asked afterwards is still plain """
        self.ask(self.net())
        self.assertEqual(self.ask(cid(self.core, 'local', 'admin'))['value']['rows'][0][0], IP_A)


def _event(host=IP_A):
    return Event(100.0, 'ban', 'k', {'host': host, 'rule': 'r1', 'service': 'axip'}, 'axip', 'alarm')


class Exports(unittest.TestCase):
    def tr(self, key):
        return 'ban {host} rule {rule}' if key == 'k' else key

    def test_export_event_masks_host(self):
        ev = _event()
        out = audit.export_event(ev)
        self.assertEqual(out.args['host'], mask_host(IP_A))
        self.assertEqual(ev.args['host'], IP_A)                       # the original stays plain
        bare = Event(1.0, 'x', 'k', {'rule': 'r'})
        self.assertIs(audit.export_event(bare), bare)

    def test_csv_table_masked(self):
        table = audit.to_table([('security', _event())], self.tr)
        self.assertNotIn(IP_A, str(table.rows))
        self.assertIn(mask_host(IP_A), table.rows[0][3])

    def test_audit_line_masks_host_name(self):
        """ scrub alone masks only addresses; a host name in the argument is masked by export_event """
        line = audit_export.event_line('security', _event('box.example.org'), self.tr)
        self.assertNotIn('box.example.org', line)
        self.assertIn(mask_host('box.example.org'), line)

    def test_net_answer_event_args_redacted(self):
        """ an event over the net: 'host' is an address key - the answer's redaction masks it """
        self.assertEqual(leaks.redact_result(su.to_plain([_event()]))[0]['args']['host'], '***')


class Providers(unittest.TestCase):
    def test_security_provider_plain(self):
        """ behaviour in test_security_stat_provider; the mcast rows in test_mcast_snapshot """
        from core.security import stat_provider
        self.assertNotIn('mask_host', vars(stat_provider))



class Telnet(unittest.TestCase):
    def test_access_log_plain_net_redacted(self):
        import core.telnet_ui_port as tp
        entry = {'t': 1.0, 'k': 'connect', 'p': 3, 'ip': IP_A, 'c': 'MD2ABC', 'd': {}}
        out = tp._masked(entry)
        self.assertEqual(out['ip'], IP_A)
        self.assertEqual(leaks.redact_result(out)['ip'], '***')


class Netrep(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_masked_for(self):
        from core.netrep.ui_port import masked_for
        data = {'via': IP_A, 'call': 'MD2BBS'}
        self.assertEqual(masked_for(self.core, cid(self.core, 'local', 'admin'), data), data)
        net = cid(self.core, 'net', 'admin')
        self.assertEqual(masked_for(self.core, net, data)['via'], '***')
        registry(self.core).get(net).plain = True
        self.assertEqual(masked_for(self.core, net, data), data)
        self.assertEqual(masked_for(self.core, 'no-such-client', data)['via'], '***')


class Routing(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        peers = [{'call': 'MD2NOD', 'port_id': 1, 'axip': (IP_A, 10093), 'info': f'via {IP_B}',
                  'last_error': 'timeout box.example.org'}]
        engine = SimpleNamespace(want_snapshot=lambda *a: None, latest_snapshot=lambda: {'peers': peers})
        self.core.get_routing_engine = lambda: engine

    def ask(self, client):
        from core.routing import routing_ui_port as ru
        return ru._link_addresses(self.core, client=client)['MD2NOD|1']

    def test_local_plain(self):
        rec = self.ask(cid(self.core, 'local', 'admin'))
        self.assertEqual((rec['host'], rec['info'], rec['last_error']),
                         (IP_A, f'via {IP_B}', 'timeout box.example.org'))

    def test_net_without_standing_texts_masked(self):
        rec = self.ask(cid(self.core, 'net', 'admin'))
        self.assertNotIn(IP_B, rec['info'])
        self.assertNotIn('box.example.org', rec['last_error'])
        self.assertEqual(leaks.redact_result(rec)['host'], '***')

    def test_net_with_standing_plain(self):
        net = cid(self.core, 'net', 'admin')
        registry(self.core).get(net).plain = True
        self.assertEqual(self.ask(net)['info'], f'via {IP_B}')


if __name__ == '__main__':
    unittest.main()
