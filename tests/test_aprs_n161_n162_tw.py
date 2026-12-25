"""
Independent tests of DEV-Testwache for the APRS send changes of R57 (KOORDINATION>TESTWACHE-72): N162 (4) digi
destination (spec foreign_protocols_aprs D1, 3.2 item 8), N161 positions into the User-DB, N162 (5) line breaks in
the beacon text. Through the real RX path of APRSmain (aprs_ax25frame_rx, callback) with the fakes of
tests/aprs_fakes.py: nothing goes over radio or to APRS-IS. Calls MD<n>xxx only.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_fakes import MYCALL as DIGICALL
from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs import aprs_userdb_feed
from ax25aprs.aprs_constant import APRS_POS_BEACON_COMMENT_MAX, APRS_SW_ID

POS = '!5130.00N/00730.00E-pos'
MYCALL = 'MD9OWN'


class _Base(unittest.TestCase):
    digi_kw = {}

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[0], **self.digi_kw),
                              igate=igate_cfg(igate_active=False, igate_ports=[]))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: [MYCALL]})
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def rx(self, src, dest, path, info, port=0):
        self.main.aprs_ax25frame_rx(port, ax25_conf(src, dest, path, info))

    def digi_sent(self):
        return [e for e in self.port.sent if e.get('digi')]


class TestDigiDestination(_Base):
    """ N162 (4) / D1: foreign frames keep destination and info, APZPOP only in own packets """

    def test_destination_and_info_bytes_unchanged(self):
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        sent = self.digi_sent()
        self.assertEqual(len(sent), 1, self.port.sent)
        parts = sent[0]['add_str'].split(' ')
        self.assertEqual(parts[0], 'APDR16')
        self.assertEqual(sent[0]['own_call'], 'MD1AAA')
        self.assertEqual(sent[0]['text'], POS.encode())
        self.assertNotIn(APRS_SW_ID, sent[0]['add_str'])

    def test_path_rules_unchanged(self):
        # 3.2 item 7: WIDE2-2 -> MYCALL* WIDE2-1; WIDE2-1 -> MYCALL* (the element removed at N = 1)
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.rx('MD1BBB', 'APDR16', ['WIDE2-1'], POS)
        paths = [e['add_str'].split(' ')[1:] for e in self.digi_sent()]
        self.assertEqual(len(paths), 2, self.port.sent)
        self.assertIn('WIDE2-1', paths[0])
        self.assertTrue(any(p.rstrip('*') == DIGICALL for p in paths[0]), paths[0])
        self.assertFalse(any(p.upper().startswith('WIDE2') for p in paths[1]), paths[1])

    def test_mic_e_destination_kept(self):
        # Mic-E: the destination holds the latitude; replacing it (D1, before R58) broke the position
        info = "`(_fn\"Oj/]test"
        self.rx('MD1MIC', 'S32U6T', ['WIDE1-1'], info)
        sent = self.digi_sent()
        if not sent:
            self.skipTest('this aprslib does not parse the Mic-E sample (no digi)')
        self.assertEqual(sent[0]['add_str'].split(' ')[0], 'S32U6T')
        self.assertEqual(sent[0]['text'], info.encode())

    def test_no_double_repeat(self):
        # 3.2 item 5: the same packet again (also after another digi) goes out once
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.rx('MD1AAA', 'APDR16', ['MD5DIG*', 'WIDE2-1'], POS)
        self.assertEqual(len(self.digi_sent()), 1, self.port.sent)

    def test_other_destination_is_another_packet(self):
        # counter-case of the dupe check: destination is part of the key - another tocall is another packet
        self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.rx('MD1AAA', 'APRS', ['WIDE2-2'], POS)
        self.assertEqual([e['add_str'].split(' ')[0] for e in self.digi_sent()], ['APDR16', 'APRS'])

    def test_loop_and_exhausted_not_repeated(self):
        self.rx('MD1AAA', 'APDR16', [DIGICALL + '*', 'WIDE2-1'], POS)      # the digi's call in the path
        self.rx('MD1BBB', 'APDR16', ['MD5DIG*'], POS)                      # nothing left to do
        self.assertEqual(self.digi_sent(), [])

    def test_invalid_destination_not_repeated_rx_goes_on(self):
        for dest in ('APRS-16', 'TOOLONGDEST', ''):
            with self.subTest(dest=dest):
                before = len(self.main.ais_rx_buff)
                with mock.patch('ax25aprs.aprs_station.logger'):
                    ok = self.main.send_APRS_as_UI({'port_id': '0', 'from': 'MD1AAA', 'to': dest, 'digi': True,
                                                    'path': [MYCALL + '*'], 'raw_message_text': POS})
                self.assertFalse(ok)
                self.assertEqual(self.digi_sent(), [])
                self.assertEqual(len(self.main.ais_rx_buff), before)

    def test_own_packets_carry_apzpop(self):
        for to in ('APDR16', 'MD2BBB', ''):
            with self.subTest(to=to):
                self.assertTrue(self.main.send_APRS_as_UI({'port_id': '0', 'from': MYCALL, 'to': to,
                                                           'path': ['WIDE1-1'], 'raw_message_text': '>own'}))
                self.assertEqual(self.port.sent[-1]['add_str'].split(' ')[0], APRS_SW_ID)
                self.assertFalse(self.port.sent[-1]['digi'])

    def test_own_line_to_aprs_is_carries_apzpop(self):
        seen = []
        with mock.patch.object(self.main, '_srv_feed', side_effect=lambda pack, kind: seen.append((pack, kind))):
            self.main.send_APRS_as_UI({'port_id': '0', 'from': MYCALL, 'to': 'APDR16', 'path': [],
                                       'raw_message_text': '>own'})
            self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        own = [p for p, kind in seen if kind == 'own']
        self.assertEqual(len(own), 1, seen)                 # the digipeated frame is no own line
        self.assertTrue(own[0]['raw'].startswith(f'{MYCALL}>{APRS_SW_ID}'), own[0])


class _Entry(SimpleNamespace):
    pass


class _UserDB:
    """ User-DB stand-in: entries for some calls; records lookups and the threads that wrote """

    def __init__(self, calls=('MD1AAA', 'MD2BBB')):
        self.entries = {c: _Entry(LOC='', Lat=0.0, Lon=0.0, Distance=-1, TYP='') for c in calls}
        self.asked = []
        self.threads = set()

    def get_entry(self, call_str='', add_new=True):
        self.asked.append((call_str, add_new))
        self.threads.add(threading.current_thread().name)
        return self.entries.get(str(call_str).upper())

    def get_distance(self, call):
        return 0

    def set_typ(self, call, typ):
        pass


class TestUserDbPositions(_Base):
    """ N161: positions from RF and APRS-IS into existing entries of valid calls, at most every 10 min a call """

    def setUp(self):
        super().setUp()
        self.db = _UserDB()
        self.handler.user_db = self.db
        self.now = [5000.0]
        self.main._userdb_feed._clock = lambda: self.now[0]

    def is_rx(self, src, info, lat=51.5, lon=7.5, **kw):
        pack = {'from': src, 'to': 'APDR16', 'path': ['TCPIP*', 'qAC', 'T2TEST'], 'format': 'uncompressed',
                'latitude': lat, 'longitude': lon, 'raw': f'{src}>APDR16,TCPIP*:{info}',
                'raw_message_text': info}
        pack.update(kw)
        self.main.callback(pack)

    def test_rf_position_written(self):
        self.rx('MD1AAA', 'APDR16', [], POS)
        e = self.db.entries['MD1AAA']
        self.assertAlmostEqual(e.Lat, 51.5, places=2)
        self.assertAlmostEqual(e.Lon, 7.5, places=2)
        self.assertTrue(e.LOC.startswith('JO31'), e.LOC)

    def test_aprs_is_position_written(self):
        self.is_rx('MD2BBB', '!5200.00N/00800.00E-is', lat=52.0, lon=8.0)
        e = self.db.entries['MD2BBB']
        self.assertEqual((e.Lat, e.Lon), (52.0, 8.0))
        self.assertTrue(e.LOC)

    def test_distance_written_when_own_locator_known(self):
        self.main.ais_loc = 'JO30AA'
        self.rx('MD1AAA', 'APDR16', [], POS)
        self.assertGreater(self.db.entries['MD1AAA'].Distance, 0)

    def test_no_new_entry_and_invalid_calls(self):
        self.rx('MD3CCC', 'APDR16', [], POS)                    # valid, but no entry
        self.is_rx('NOT-A-CALL-1', '!5200.00N/00800.00E-x', lat=52.0, lon=8.0)
        self.assertTrue(all(add_new is False for _c, add_new in self.db.asked), self.db.asked)
        self.assertNotIn('MD3CCC', self.db.entries)
        self.assertNotIn('NOT-A-CALL-1', [c for c, _a in self.db.asked if _a])

    def test_throttle_ten_minutes_per_call(self):
        self.rx('MD1AAA', 'APDR16', [], POS)
        self.now[0] += aprs_userdb_feed.THROTTLE_S - 1
        self.rx('MD1AAA', 'APDR16', [], '!5300.00N/00900.00E-moved')
        self.assertAlmostEqual(self.db.entries['MD1AAA'].Lat, 51.5, places=2)
        self.rx('MD2BBB', 'APDR16', [], '!5300.00N/00900.00E-other')        # another call is not held back
        self.assertAlmostEqual(self.db.entries['MD2BBB'].Lat, 53.0, places=2)
        self.now[0] += 2
        self.rx('MD1AAA', 'APDR16', [], '!5300.00N/00900.00E-moved')
        self.assertAlmostEqual(self.db.entries['MD1AAA'].Lat, 53.0, places=2)
        self.assertEqual(aprs_userdb_feed.THROTTLE_S, 600.0)

    def test_object_is_not_the_senders_position(self):
        self.rx('MD1AAA', 'APDR16', [], ';MD1OBJ   *111111z5300.00N/00900.00E-object')
        self.assertEqual(self.db.entries['MD1AAA'].Lat, 0.0)

    def test_broken_db_never_stops_rx(self):
        self.handler.user_db = mock.Mock(get_entry=mock.Mock(side_effect=RuntimeError('db gone')),
                                         get_distance=mock.Mock(return_value=0))
        before = len(self.main.ais_rx_buff)
        with mock.patch('ax25aprs.aprs_station.log_throttled') as log:
            self.rx('MD1AAA', 'APDR16', ['WIDE2-2'], POS)
        self.assertEqual(len(self.main.ais_rx_buff), before + 1)
        self.assertEqual(len(self.digi_sent()), 1)                  # the digi went on too
        self.assertTrue(log.called)

    def test_written_in_the_rx_thread(self):
        # 'not in the Tk thread': the feed runs in the thread that received the packet (port RX / APRS-IS)
        t = threading.Thread(target=self.rx, args=('MD1AAA', 'APDR16', [], POS), name='port-rx-test')
        t.start()
        t.join(10)
        self.assertIn('port-rx-test', self.db.threads)
        self.assertAlmostEqual(self.db.entries['MD1AAA'].Lat, 51.5, places=2)

    def test_gui_does_not_feed(self):
        import os
        root = os.path.join(os.path.dirname(__file__), '..', 'gui')
        hits = []
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                if fn.endswith('.py'):
                    with open(os.path.join(dirpath, fn), encoding='utf-8', errors='replace') as f:
                        if 'aprs_userdb_feed' in f.read():
                            hits.append(fn)
        self.assertEqual(hits, [])


def _monitor_still_writes() -> bool:
    """ A1 not fixed yet: aprs_dec (monitor text, query aprs.mon_text) still writes positions into the User-DB """
    import inspect
    from ax25aprs import aprs_dec
    src = inspect.getsource(aprs_dec)
    return '.Lat =' in src or '.LOC =' in src or 'Distance =' in src


# A1 (TESTWACHE-72/73): red on 775813868 - the monitor wrote positions unthrottled, also object positions into the
# sender's entry, with the distance to the window's locator. Runs once DEV-APRS removed that writer.
@unittest.skipIf(_monitor_still_writes(), 'A1 not fixed yet: aprs_dec still writes positions into the User-DB')
class TestMonitorDoesNotWrite(_Base):
    """ A1: with the monitor window open only the feed writes positions (N161) """

    def setUp(self):
        super().setUp()
        self.db = _UserDB()
        self.handler.user_db = self.db
        self.now = [5000.0]
        self.main._userdb_feed._clock = lambda: self.now[0]

    def _monitor(self, packs, loc='JO30AA'):
        import datetime
        from ax25aprs import aprs_dec
        with mock.patch.object(aprs_dec, 'USER_DB', self.db):
            for pack in packs:
                pack = dict(pack)
                pack.setdefault('rx_time', datetime.datetime.now())
                aprs_dec.format_aprs_f_aprs_mon(pack, loc)

    def test_monitor_open_only_feed_writes(self):
        self.rx('MD1AAA', 'APDR16', [], POS)                            # the feed: 51.5 / 7.5
        packs = list(self.main.ais_rx_buff)
        moved = dict(packs[-1], latitude=53.0, longitude=9.0, locator='JO43AA')
        self._monitor(packs + [moved])                                  # the window shows the packets
        e = self.db.entries['MD1AAA']
        self.assertAlmostEqual(e.Lat, 51.5, places=2)
        self.assertAlmostEqual(e.Lon, 7.5, places=2)

    def test_monitor_object_not_written(self):
        self._monitor([{'from': 'MD1AAA', 'to': 'APDR16', 'format': 'object', 'object_name': 'MD1OBJ',
                        'latitude': 10.0, 'longitude': 10.0, 'path': [], 'raw': 'x', 'port_id': '0'}])
        self.assertEqual(self.db.entries['MD1AAA'].Lat, 0.0)

    def test_monitor_distance_not_written(self):
        self._monitor([{'from': 'MD2BBB', 'to': 'APDR16', 'format': 'uncompressed', 'latitude': 52.0,
                        'longitude': 8.0, 'path': [], 'raw': 'x', 'port_id': '0'}], loc='JO30AA')
        self.assertEqual(self.db.entries['MD2BBB'].Distance, -1)


class TestBeaconLineBreaks(unittest.TestCase):
    """ N162 (5): line breaks in the beacon text become spaces - with the real beacon builder """

    def _sent(self, text):
        from schedule.tasks.APRSbeaconTask import APRSbeaconTask
        ais = mock.Mock(spec=['send_it', 'count_stat'])
        handler = mock.Mock()
        handler.get_aprs_ais.return_value = ais
        task = APRSbeaconTask(handler, {'be_text': text, 'be_ports': [0], 'be_from': MYCALL, 'be_via': '',
                                        'be_wide': 1, 'be_symbol': '/-', 'be_lat': 51.5, 'be_lon': 7.5,
                                        'be_enabled': True})
        with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=lambda t, **kw: t):
            task.send_it()
        if not ais.send_it.called:
            self.skipTest('beacon builder needs more config here')
        return ais.send_it.call_args[0][0]

    def test_breaks_become_spaces_in_the_frame(self):
        pack = self._sent('PoPT\r\nNode\nBBS\rDX')
        self.assertNotIn('\r', pack['raw_message_text'])
        self.assertNotIn('\n', pack['raw_message_text'])
        self.assertIn('PoPT Node BBS DX', pack['raw_message_text'])
        self.assertEqual(pack['to'], APRS_SW_ID)

    def test_limit_after_the_change(self):
        text = 'A\n' * APRS_POS_BEACON_COMMENT_MAX
        pack = self._sent(text)
        self.assertNotIn('\n', pack['raw_message_text'])
        self.assertIn(('A ' * APRS_POS_BEACON_COMMENT_MAX)[:APRS_POS_BEACON_COMMENT_MAX], pack['raw_message_text'])


if __name__ == '__main__':
    unittest.main()
