"""
Testwache PRIO 147, part statistics: stats.cached (a job query, no size check of its own) with the real providers
filled from the database tables in live form (coordination 28.12.): PortStatistic (PortStatProvider: the view
'ports' - series frames and busy_pct, tables ports/types) and ConnHistory in a real SQLite (Ax25RoutesProvider:
the route audit table 'routes', grouped in the database, E5). The hub answers at once (HubDirect: run_job of the
real StatisticsHub, no hub thread). Blind as part MH: the answer fits into wire.MAX_TEXT_BYTES or is a clean
refusal; over the real listener the port view arrives at x NET_FACTOR.
x1: 3 ports, PortStatistic 51283 minute rows, ConnHistory 120609 entries over 99 stations (live, coordination
28.12.). Factors: ports (series) and stations (routes). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import unittest
from datetime import timedelta
from types import SimpleNamespace

import core.statistics.stats_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from core.statistics import port_provider as pp
from core.statistics.ax25_routes_provider import Ax25RoutesProvider
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import QueryTimeout
from test_mh_conn_hist import _MHCase
from test_tw_load_mh_p147 import LIMIT, _Net, ask, note

END = bl.T0
DAY = (END - timedelta(days=1)).timestamp(), END.timestamp()


def port_hub(ports, minutes):
    mh = bl.PortStatMH(ports, minutes, END)
    names = {p: SimpleNamespace(portname=f'PORT{p}', port_typ='KISSSER') for p in range(ports)}
    prov = pp.PortStatProvider(lambda: mh, lambda: names, get_port_cfgs=lambda: {p: {'parm_baud': 1200}
                                                                                  for p in range(ports)})
    return bl.HubDirect(prov)


def series(metric, start, end, res):
    return dict(kind='series', provider='ports',
                args={'query': {'metric_ids': [metric], 'start': start, 'end': end, 'resolution': res,
                                'entity_ids': None}})


def table(tid, start, end):
    return dict(kind='table', provider='ports', args={'table_id': tid, 'start': start, 'end': end, 'limit': 200})


VIEW_DAY = (('frames minute', series('frames', *DAY, 'minute')), ('busy minute', series('busy_pct', *DAY, 'minute')),
            ('table ports', table('ports', *DAY)), ('table types', table('types', *DAY)))


class _Check(unittest.TestCase):
    def check(self, core, label, kw, factor):
        try:
            value, dt = bl.timed(lambda: ask(core, 'stats.cached', **kw))
        except JobFailed as ex:
            self.assertTrue(str(ex))
            note('stats.cached', label, f'x{factor}', 'refused', ex)
            return None
        self.assertIsNotNone(value['value'], f'{label}: the provider answered')
        size = bl.wire_size(value)
        note('stats.cached', label, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
        # R76 (coordination): a local answer is not cut on purpose (no wire) - the size bound holds for the network
        # client only (OverTheLine); here the size is noted
        return value


class PortView(_Check):
    def test_day_view_fits_or_is_refused(self):
        for factor in bl.FACTORS:
            core = SimpleNamespace(get_statistics=lambda h=port_hub(bl.BASE['stat_ports'] * factor, 1440): h)
            for label, kw in VIEW_DAY:
                with self.subTest(factor=factor, request=label):
                    self.check(core, label, kw, factor)

    def test_x1_whole_table_hour_view(self):
        """ the 51283 live rows (17094 minutes a port) as one hour view over their range """
        minutes = bl.BASE['portstat_rows'] // bl.BASE['stat_ports']
        hub = port_hub(bl.BASE['stat_ports'], minutes)
        core = SimpleNamespace(get_statistics=lambda: hub)
        start = (END - timedelta(minutes=minutes)).timestamp()
        got = self.check(core, 'frames hour (all rows)', series('frames', start, END.timestamp(), 'hour'), 1)
        if got is not None:
            self.assertEqual(len(got['value']['series']), bl.BASE['stat_ports'])


class Routes(_MHCase, _Check):
    """ the route audit table from a real ConnHistory in SQLite """
    def setUp(self):
        super().setUp()
        self.sql.check_tables_exists('conn_hist')

    def test_routes_fit_or_are_refused(self):
        for factor in bl.FACTORS:
            with self.subTest(factor=factor):
                self.sql.conn_hist_delete_all()
                entries = bl.conn_hist_entries(bl.BASE['conn_hist'], bl.BASE['conn_targets'] * factor)
                _n, dt_in = bl.timed(lambda: self.sql.conn_hist_import(entries))
                mh = self.make_mh([])
                hub = bl.HubDirect(Ax25RoutesProvider(lambda: mh))
                core = SimpleNamespace(get_statistics=lambda: hub)
                start = (bl.T0 - timedelta(days=400)).timestamp()
                end = (bl.T0 + timedelta(days=400)).timestamp()
                note('conn_hist import', f'x{factor}', f'{dt_in:.2f} s')
                got = self.check(core, 'routes', dict(kind='routes', provider='ax25_routes',
                                                      args={'start': start, 'end': end}), factor)
                if got is not None and factor == 1:
                    self.assertGreaterEqual(len(got['value']['rows']), bl.BASE['conn_targets'])


class OverTheLine(_Net):
    def test_port_view_arrives(self):
        hub = port_hub(bl.BASE['stat_ports'] * bl.NET_FACTOR, 1440)
        self.env.core.get_statistics = lambda: hub
        for _label, kw in VIEW_DAY:             # the hub thread built them before (cache), as in the real hub
            ask(SimpleNamespace(get_statistics=lambda: hub), 'stats.cached', **kw)
        for label, kw in VIEW_DAY:
            with self.subTest(request=label):
                c = self.client()
                try:
                    try:
                        got = c.query('stats.cached', **kw)
                    except QueryTimeout:
                        # KOORDINATION 29.12. (R79 x20, also on R78): the GUI asks again at its next tick - so does
                        # the test, once, with the same 0.5 s; a second timeout is red
                        got = c.query('stats.cached', **kw)
                except Exception as ex:     # noqa: BLE001
                    self.fail(f'stats.cached {label} at x{bl.NET_FACTOR} over the line: {type(ex).__name__}: {ex} '
                              f'(client {c.state}, asked twice)')
                self.assertIsNotNone(got['value'])
                self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
