"""PRIO 71 A3: events of the own providers from their hourly rings (audit.ring_events) - BBS forward, file
transfer, external programs, automation, APRS. Stand-in owners with invented partners/calls (MD<n>xxx)."""
import unittest
from datetime import datetime
from types import SimpleNamespace

from core.statistics import audit
from core.statistics.aprs_provider import APRSTrafficProvider
from core.statistics.automation_provider import AutomationStatProvider
from core.statistics.bbs_provider import BbsStatProvider
from core.statistics.extproc_provider import ExtProcStatProvider
from core.statistics.ft_provider import FtStatProvider
from core.statistics.hourly import HourlyCounters, hour_start
from core.statistics.types import Event

NOW = datetime(2026, 12, 21, 12, 30).timestamp()
H_NOW = hour_start(NOW)
H_OLD = H_NOW - 3 * 3600


def ring(entries):
    """ entries: [(hour, key, n)] """
    clock = [NOW]
    counters = HourlyCounters(clock=lambda: clock[0])
    for hour, key, n in entries:
        clock[0] = hour + 60
        counters.add(key, n)
    clock[0] = NOW
    return counters


class TestRingEvents(unittest.TestCase):
    SPEC = (('crash', None, 'k_crash', 't_crash', 'alarm'),
            ('dec', ('ig_rate',), 'k_rate', 't_rate', 'warn'))

    def test_spec_range_and_order(self):
        hours = [(H_OLD, {'crash:MDPROG': 2, 'dec:ig_rate': 1, 'dec:ig_dupe': 7, 'start:MDPROG': 1}),
                 (H_NOW, {'crash:MDPROG': 1, 'crash:MDZERO': 0})]
        evs = audit.ring_events(hours, H_OLD + 1800, NOW, self.SPEC)
        self.assertEqual([(e.kind, e.entity_id, e.args['n']) for e in evs],
                         [('k_crash', 'MDPROG', 2), ('k_rate', 'ig_rate', 1), ('k_crash', 'MDPROG', 1)])
        self.assertEqual(evs[0].ts, H_OLD + 1800)              # clamped to the range start
        self.assertEqual(evs[2].ts, H_NOW)
        self.assertEqual(evs[0].severity, 'alarm')
        self.assertEqual(audit.ring_events(hours, H_NOW + 4000, H_NOW + 5000, self.SPEC), [])
        self.assertEqual(audit.ring_events(hours, H_OLD - 7200, H_OLD, self.SPEC), [])
        self.assertEqual(audit.ring_events(None, 0, NOW, self.SPEC), [])


class TestProviders(unittest.TestCase):
    def kinds(self, evs):
        return sorted((e.kind, e.entity_id, e.args['n'], e.severity) for e in evs)

    def test_bbs(self):
        r = ring([(H_OLD, 'connect_e:MD1BBS', 2), (H_OLD, 'connect_fail:MD2BBS', 1),
                  (H_NOW, 'mail_tx_error:MD1BBS', 1), (H_NOW, 'mail_rx_rej:MD2BBS', 3),
                  (H_NOW, 'mail_pn_tx:MD1BBS', 9)])
        prov = BbsStatProvider(lambda: SimpleNamespace(fwd_hourly=r), clock=lambda: NOW)
        self.assertEqual(self.kinds(prov.events(NOW - 86400, NOW)),
                         [('fwd_abort', 'MD1BBS', 2, 'warn'), ('fwd_connect_fail', 'MD2BBS', 1, 'warn'),
                          ('fwd_error', 'MD1BBS', 1, 'warn'), ('fwd_rej', 'MD2BBS', 3, 'info')])
        self.assertEqual([e.kind for e in prov.events(NOW - 86400, NOW, ['fwd_rej'])], ['fwd_rej'])
        self.assertEqual(BbsStatProvider(lambda: SimpleNamespace()).events(0, NOW), [])

    def test_filetransfer(self):
        r = ring([(H_NOW, 'abort:YAPP', 1), (H_NOW, 'error:AutoBin', 2), (H_NOW, 'done:YAPP', 5)])
        prov = FtStatProvider(SimpleNamespace(hourly=r), clock=lambda: NOW)
        self.assertEqual(self.kinds(prov.events(NOW - 3600, NOW)),
                         [('ft_abort', 'YAPP', 1, 'warn'), ('ft_error', 'AutoBin', 2, 'warn')])

    def test_extproc(self):
        r = ring([(H_OLD, 'crash:mdmodem', 1), (H_NOW, 'fail:mdmodem', 2), (H_NOW, 'restart:mdmodem', 1),
                  (H_NOW, 'start:mdmodem', 3)])
        prov = ExtProcStatProvider(lambda: SimpleNamespace(stat_hourly=r), clock=lambda: NOW)
        self.assertEqual(self.kinds(prov.events(NOW - 86400, NOW)),
                         [('ext_crash', 'mdmodem', 1, 'alarm'), ('ext_fail', 'mdmodem', 2, 'alarm'),
                          ('ext_restart', 'mdmodem', 1, 'info')])

    def test_automation(self):
        r = ring([(H_NOW, 'brake:7', 4), (H_NOW, 'action_error:send_text', 1), (H_NOW, 'fired:7', 9)])
        prov = AutomationStatProvider(lambda: SimpleNamespace(stat_hourly=r), clock=lambda: NOW)
        self.assertEqual(self.kinds(prov.events(NOW - 3600, NOW)),
                         [('auto_action_error', 'send_text', 1, 'warn'), ('auto_brake', '7', 4, 'warn')])

    def test_aprs_counts_only_never_the_packet(self):
        r = ring([(H_NOW, 'dec:ig_rate', 2), (H_NOW, 'dec:digi_loop', 1), (H_NOW, 'dec:ig_dupe', 5)])
        errors = [{'time': NOW - 100, 'port_id': '1', 'raw': 'MD1AAA>APRS:secret text', 'error': 'bad MD1AAA'},
                  {'time': NOW - 50, 'port_id': '1', 'raw': 'x', 'error': 'y'},
                  {'time': NOW - 9 * 3600, 'port_id': '2', 'raw': 'old', 'error': 'old'}]
        stats = SimpleNamespace(hourly=r, snapshot=lambda window='10m': {}, parse_errors=lambda: list(errors),
                                started=NOW - 86400)
        prov = APRSTrafficProvider(get_mon_stats=lambda: stats, clock=lambda: NOW)
        evs = prov.events(NOW - 3600, NOW)
        self.assertEqual(self.kinds(evs), [('digi_loop', 'digi_loop', 1, 'info'),
                                           ('igate_rate', 'ig_rate', 2, 'warn'),
                                           ('parse_error', '1', 2, 'info')])
        self.assertNotIn('secret', repr(evs))
        self.assertNotIn('MD1AAA', repr(evs))
        self.assertEqual(evs, sorted(evs, key=lambda e: e.ts))


class TestTexts(unittest.TestCase):
    def test_every_event_title_in_all_languages(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        keys = set()
        for prov in (BbsStatProvider, FtStatProvider, ExtProcStatProvider, AutomationStatProvider,
                     APRSTrafficProvider):
            keys.update(spec[3] for spec in prov.EVENT_SPEC)
        keys.add('stat_e_aprs_parse_error')
        self.assertEqual(len(keys), 14)
        for key in sorted(keys):
            texts = STR_TABLE_STAT[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                out = audit.event_text(Event(NOW, 'x', key, {'n': 3, 'entity': 'MD1AAA'}), lambda k, t=text: t)
                self.assertIn('3', out, (key, text))
                self.assertNotIn('{', out, (key, text))


if __name__ == '__main__':
    unittest.main()
