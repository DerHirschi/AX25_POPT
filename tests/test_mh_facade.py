"""FacadeMH (gui/guiMH/mh_facade.py, Fern-S2 order 8): the MH window's MH list over mh.* - pages, AXIP only with
admin, alarm settings set at once and undone on a refusal, the connect history stream, resets, refusals. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import datetime
import unittest

from core.ui_port.streams import pack
from fake_ui_client import FakeUiClient
from gui.guiMH import mh_facade as fm


def row(i, port=0, **kw):
    out = {'call': f'MD{i % 10}X{chr(65 + i // 10 % 26)}', 'port_id': port, 'port': 'VHF', 'locator': 'JO40AB',
           'distance': 12.5, 'qth': '', 'typ': 'NODE', 'aprs_symbol': ['/', 'r'], 'pac_n': i, 'rej_n': 0,
           'proto': 'AX25', 'route': ['MD9DIG'], 'first_seen': 1700000000.0, 'last_seen': 1700000100.0,
           'dx_alarm': i == 1}
    out.update(kw)
    return out


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class TestFacadeMH(unittest.TestCase):

    def setUp(self):
        self.rows = [row(i) for i in range(2500)]
        self.cfg = {'parm_lastseen_alarm': 30, 'parm_alarm_ports': [0, 1], 'parm_new_call_alarm': True}
        self.hist = []
        self.gen = 1
        self.ui = FakeUiClient(queries={
            'mh.list': self._list,
            'mh.axip': [{'call': self.rows[0]['call'], 'port_id': 0, 'addr': ['192.0.2.7', 10093], 'fail': 2}],
            'mh.alarm_cfg': lambda: dict(self.cfg),
            'mh.conn_hist': self._hist,
            'mh.dx_alarm_history': lambda: [pack({'key': 'k1', 'call_str': 'MD1XA', 'port_id': 0,
                                                  'ts': datetime.datetime(2026, 12, 24, 12, 0)})],
            'mh.station': lambda call, port_id=-1: row(1) if call == 'MD1XA' else None,
            'mh.by_port': lambda port_id, offset=0, limit=500: {'total': 1, 'offset': 0, 'rows': [
                row(3, port_id, last_dest='MD7DST', lat=50.1, lon=8.6,
                    to_calls={'MD7DST': {'MD9DIG': 1700000200.0, '': 1700000300.0}, 'MD8BAD': 'odd'})]},
            'mh.netplan': {'0': {'MD5NOD': [['MD9DIG', 'MD5NOD']]}},
            'mh.paths': lambda offset=0, limit=500: {'total': 1, 'offset': 0,
                                                     'rows': [{'call': 'MD1XA', 'port_id': 2, 'route': ['MD9DIG']}]},
        })
        self.clock = Clock()
        self.mh = fm.FacadeMH(self.ui, clock=self.clock)

    def _list(self, sort='last', reverse=False, port_id=-1, offset=0, limit=500):
        return {'total': len(self.rows), 'offset': offset, 'rows': self.rows[offset:offset + limit]}

    def _hist(self, since=0):
        part = self.hist[since:since + 2]
        return {'gen': self.gen, 'seq': since + len(part), 'entries': [pack(e) for e in part],
                'more': since + len(part) < len(self.hist), 'store': {'in_db': False, 'limit': 9, 'dropped': 0}}

    def test_list_in_pages_with_axip_and_times(self):
        ents = list(self.mh.get_sort_mh_entry('call', True).values())
        self.assertEqual(len(ents), 2500)
        last = (2500 - 1) // fm.LIST_MAX * fm.LIST_MAX           # the last page (F6: pages of 250, was 1000)
        self.assertEqual([a for n, a in self.ui.asked if n == 'mh.list'][-1]['offset'], last)
        first = ents[0]
        self.assertEqual((first.axip_add, first.axip_fail), (('192.0.2.7', 10093), 2))
        self.assertEqual(ents[1].axip_add, ('', 0))
        self.assertEqual(first.last_seen, datetime.datetime.fromtimestamp(1700000100.0))
        self.assertEqual((first.locator, first.distance, first.typ, first.aprs_symbol), ('JO40AB', 12.5, 'NODE',
                                                                                         ('/', 'r')))
        self.assertTrue(self.mh.is_dx_alarm_f_call(ents[1].own_call))
        self.assertEqual(self.mh.proto_label(first), 'AX25')

    def test_cached_for_one_refresh(self):
        self.mh.get_sort_mh_entry()
        n = len(self.ui.asked)
        self.mh.get_sort_mh_entry()
        self.assertEqual(len(self.ui.asked), n)
        self.clock.t += fm.CACHE_S
        self.mh.get_sort_mh_entry()
        self.assertGreater(len(self.ui.asked), n)

    def test_no_admin_axip_empty(self):
        del self.ui.queries['mh.axip']
        with self.assertLogs('PoPT', 'WARNING'):
            ents = list(self.mh.get_sort_mh_entry().values())
        self.assertEqual(ents[0].axip_add, ('', 0))

    def test_alarm_cfg_set_and_undone_on_refusal(self):
        self.assertEqual(self.mh.parm_lastseen_alarm, 30)
        self.assertTrue(hasattr(self.mh, 'parm_alarm_ports'))
        self.assertFalse(hasattr(self.mh, 'parm_unknown_key'))
        self.assertEqual(self.mh.parm_alarm_flood_h, fm.ALARM_DEFAULTS['parm_alarm_flood_h'])   # not sent: default
        refused = []
        self.mh.on_refused = lambda: refused.append(1)
        self.assertTrue(self.mh.set_alarm_cfg({'parm_lastseen_alarm': 99}))
        self.assertEqual(self.mh.parm_lastseen_alarm, 99)                  # shown at once
        job = self.ui.calls[-1][2]
        self.ui.finish(ok=False, error='invalid alarm settings', job_id=job)
        with self.assertLogs('PoPT', 'WARNING'):
            self.mh.drain()
        self.assertEqual(self.mh.parm_lastseen_alarm, 30)
        self.assertEqual(refused, [1])
        self.ui.refuse.add('mh.set_alarm_cfg')                              # no admin: refused at once
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(self.mh.set_alarm_cfg({'parm_lastseen_alarm': 5}))
        self.assertEqual(self.mh.parm_lastseen_alarm, 30)

    def test_conn_hist_stream(self):
        self.hist = [{'own_call': f'MD{i}XA', 'time': datetime.datetime(2026, 12, 24, 12, i)} for i in range(5)]
        gen, seq, entries = self.mh.get_conn_hist_seq(0)
        self.assertEqual((gen, seq, len(entries)), (1, 5, 5))               # read until 'more' is False
        self.assertIsInstance(entries[0]['time'], datetime.datetime)
        self.assertEqual(self.mh.conn_hist_store_state(), {'in_db': False, 'limit': 9, 'dropped': 0})
        self.assertEqual(self.mh.get_conn_hist_seq(5)[2], [])

    def test_dx_history_station_paths_netplan(self):
        his = self.mh.get_dx_alarm_perma_his()
        self.assertEqual(list(his), ['k1'])
        self.assertIsInstance(his['k1']['ts'], datetime.datetime)
        self.assertEqual(self.mh.mh_get_data_fm_call('MD1XA').pac_n, 1)
        self.assertIsNone(self.mh.mh_get_data_fm_call('MD7NIX'))
        self.assertEqual(list(self.mh.MH_db), [2])
        self.assertEqual(self.mh.MH_db[2]['MD1XA'].route, ['MD9DIG'])
        self.assertEqual(self.mh.get_netplan_data(), {0: {'MD5NOD': [['MD9DIG', 'MD5NOD']]}})

    def test_by_port_routes_and_position(self):
        """ STATISTIK>GUI-2-7: mh.by_port brings last_dest and to_calls with routes; rows carry lat/lon """
        db = self.mh.get_mh_db_by_port(2)
        ent = db[row(3)['call']]
        self.assertEqual(ent.last_dest, 'MD7DST')
        self.assertEqual(ent.to_calls, {'MD7DST': {'MD9DIG': datetime.datetime.fromtimestamp(1700000200.0),
                                                   '': datetime.datetime.fromtimestamp(1700000300.0)}})
        self.assertEqual((ent.lat, ent.lon), (50.1, 8.6))
        self.assertEqual(self.ui.asked[-1][1]['port_id'], 2)
        self.assertEqual(fm.MHEnt(row(1)).lat, None)                        # unknown position

    def test_resets(self):
        self.assertTrue(self.mh.reset_mainMH())
        self.assertTrue(self.mh.reset_conn_hist())
        self.assertEqual(self.ui.calls_named('mh.reset'), [{'what': 'main'}, {'what': 'conn_hist'}])
        self.ui.refuse.add('mh.reset')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(self.mh.reset_dxHistory())

    def test_no_core(self):
        mh = fm.FacadeMH(None)
        self.assertEqual(mh.parm_lastseen_alarm, 1)                         # the window can still be built
        self.assertEqual(mh.get_sort_mh_entry(), {})
        self.assertFalse(mh.set_alarm_cfg({'parm_lastseen_alarm': 1}))
        self.assertEqual(mh.get_conn_hist_seq(0), (0, 0, []))


if __name__ == '__main__':
    unittest.main()
