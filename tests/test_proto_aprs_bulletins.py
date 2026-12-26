"""
APRS bulletins (doc/protokolle/aprs_bulletins.md, N128), test order §10.2 B1-B19 (B20: Security with the ACHAT fix).
Independent tests of DEV-Testwache, written before the code from the spec only. Fakes and a fake clock; never over
the air, never against APRS-IS.

Not built in R65 (929a91d96): every class skips until its module is there (skipUnless). What runs today: the receive
side of B13 (upsert_bulletin) and the factory values of B18 that already exist.

The spec names the core functions (§7.3), the CLI commands (§6), the config keys (§7.1), but not the names inside
ax25aprs/aprs_bln_tx.py. The names the tests assume are all in the adapter `Bln` below - one place to change if the
builder chose others (DEV-Testwache adapts them, the rules stay):
  aprs_bln_tx.addressee(bln_id, group='') -> 9-character addressee      ValueError(reason) else
  aprs_bln_tx.check_text(text) -> the text as sent                       ValueError(reason) else
  aprs_bln_tx.build_frame(line, port_id, station_call='', aprs_cfg=None) -> {'src', 'dest', 'path', 'info'}
      line: {'id', 'group', 'text', 'call' (user lines only)}
  aprs_bln_tx.BulletinScheduler(cfg, send, clock) - send(port_id, frame) -> bool; .tick(); .add(line) -> key;
      .change(key, text); .stop(key); .delete(key) -> bool; .lines() -> [line with 'active']
  aprs_bln_tx.normalize(cfg) -> cfg                                       the §7.1 keys checked
  core functions §7.3: bln_user_start(call, id, group, text, ports, hours, conn) -> '' or a reason key,
      bln_user_stop(call, id, group, conn), bln_user_delete(call, id, group, conn), bln_user_list(call)
Calls MD<n>xxx only.
"""
import importlib
import unittest
from datetime import datetime, timedelta


def _mod(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


store = _mod('ax25aprs.aprs_msg_store')
tx = _mod('ax25aprs.aprs_bln_tx')
cli_bln = _mod('cli.cli_commands.cli_cmd_aprsBln')
NOT_BUILT = 'ax25aprs/aprs_bln_tx.py not built yet (N128, DEV-Rechte)'
NO_CLI = 'cli/cli_commands/cli_cmd_aprsBln.py (ABLN/ABTX) not built yet'

STATION = 'MD1XYZ-1'
USER = 'MD2ABC'
RF, RF2, INET = 1, 2, 'I-NET'


class Clock:
    def __init__(self, t=1798300000.0):
        self.t = t

    def __call__(self):
        return self.t


class Bln:
    """ the adapter: every name of aprs_bln_tx the tests use """

    @staticmethod
    def addressee(bln_id, group=''):
        return tx.addressee(bln_id, group)

    @staticmethod
    def text(text):
        return tx.check_text(text)

    @staticmethod
    def frame(line, port_id=RF, station_call=STATION, aprs_cfg=None):
        return tx.build_frame(line, port_id, station_call=station_call, aprs_cfg=aprs_cfg)

    @staticmethod
    def scheduler(cfg, clock):
        sent = []

        def send(port_id, frame):
            sent.append((clock(), port_id, frame))
            return True
        return tx.BulletinScheduler(cfg, send, clock), sent

    @staticmethod
    def normalize(cfg):
        return tx.normalize(cfg)


def sysop_cfg(**kw):
    cfg = dict(aprs_bln_tx_active=True, aprs_bln_user_tx=False, aprs_bln_user_ports=[], aprs_bln_user_allow=[],
               aprs_bln_user_block=[], ais_call=STATION, gui_cfg_beacon=True,
               aprs_bln_tx=[dict(id='1', group='', text='Net tonight 20:00', ports=[RF], interval_min=30,
                                 duration_min=240, active=True)])
    cfg.update(kw)
    return cfg


def run_for(sched, clock, secs, step=1.0):
    end = clock.t + secs
    while clock.t < end:
        clock.t += step
        sched.tick()


# ------------------------------------------------------------------------------------------------- B1 addressee
@unittest.skipUnless(tx, NOT_BUILT)
class B01Addressee(unittest.TestCase):
    def test_ids_and_group_padded_to_9(self):
        for i in '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ':
            with self.subTest(i=i):
                a = Bln.addressee(i)
                self.assertEqual((a, len(a)), (('BLN' + i).ljust(9), 9))
        self.assertEqual(Bln.addressee('2', 'CLUB'), 'BLN2CLUB ')
        self.assertEqual(Bln.addressee('2', 'ABCDE'), 'BLN2ABCDE')

    def test_lower_case_upper(self):
        self.assertEqual(Bln.addressee('a'), 'BLNA     ')
        self.assertEqual(Bln.addressee('2', 'club'), 'BLN2CLUB ')

    def test_refused_never_cut(self):
        for bln_id, group in (('', ''), ('10', ''), ('A', '1'), ('A', 'CLUB'), ('2', 'TOOLONG'), ('2', 'C-B'),
                              ('2', 'CÜB'), ('#', ''), (' ', ''), ('2', ' ')):
            with self.subTest(id=bln_id, group=group):
                with self.assertRaises(ValueError):
                    Bln.addressee(bln_id, group)


# ------------------------------------------------------------------------------------------------- B2 text
@unittest.skipUnless(tx, NOT_BUILT)
class B02Text(unittest.TestCase):
    def test_67_taken_umlauts_line_breaks(self):
        self.assertEqual(Bln.text('x' * 67), 'x' * 67)
        self.assertEqual(Bln.text('Grüße aus Köln'), 'Gruesse aus Koeln')
        self.assertEqual(Bln.text('  eins\r\nzwei\tdrei  '), 'eins zwei drei')

    def test_refused_never_cut(self):
        for bad in ('x' * 68, 'a{b', 'a|b', 'a~b', 'a\x07b', '   ', '', 'ä' * 34):
            with self.subTest(bad=bad[:12]):
                with self.assertRaises(ValueError):
                    Bln.text(bad)

    def test_no_message_number_in_frame(self):
        f = Bln.frame(dict(id='3', group='', text='Looking for a yagi'))
        self.assertEqual(f['info'], ':BLN3     :Looking for a yagi')
        self.assertNotRegex(f['info'], r'\{\d*$')
        with self.assertRaises(ValueError):
            Bln.text('ends with {12')


# ------------------------------------------------------------------------------------------------- B3 source
@unittest.skipUnless(tx, NOT_BUILT)
class B03Source(unittest.TestCase):
    def test_sysop_line_from_station_call(self):
        f = Bln.frame(dict(id='1', group='', text='x'), station_call=STATION)
        self.assertEqual((f['src'], f['dest']), (STATION, 'APZPOP'))
        self.assertNotIn(STATION + '*', f['path'])

    def test_user_line_base_call_marked_station_after_cleaned_path(self):
        f = Bln.frame(dict(id='3', group='', text='x', call='MD2ABC-7'), station_call=STATION,
                      aprs_cfg={'msg_default_path': ['WIDE1-1*', 'WIDE2-1']})
        self.assertEqual(f['src'], USER, 'base call, no SSID')
        self.assertEqual(f['path'][0], STATION + '*')
        self.assertEqual([p for p in f['path'][1:] if p.endswith('*')], [], 'the cleaned path has no H-bit')

    def test_nocall_sends_nothing(self):
        clock = Clock()
        sched, sent = Bln.scheduler(sysop_cfg(ais_call='NOCALL'), clock)
        run_for(sched, clock, 900)
        self.assertEqual(sent, [])

    def test_user_cannot_set_another_source(self):
        f = Bln.frame(dict(id='3', group='', text='x', call=USER, src='MD9EVL'), station_call=STATION)
        self.assertEqual(f['src'], USER)


# ------------------------------------------------------------------------------------------------- B4 APRS-IS
@unittest.skipUnless(tx, NOT_BUILT)
class B04NeverAprsIs(unittest.TestCase):
    def test_inet_refused_rf_gets_frame(self):
        clock = Clock()
        cfg = sysop_cfg()
        cfg['aprs_bln_tx'][0]['ports'] = [RF, INET]
        sched, sent = Bln.scheduler(cfg, clock)
        run_for(sched, clock, 900)
        self.assertTrue(sent, 'the RF port gets its frame')
        self.assertEqual({p for _, p, _ in sent}, {RF})
        self.assertNotIn(INET, Bln.normalize(cfg)['aprs_bln_tx'][0]['ports'])


# ------------------------------------------------------------------------------------------------- B5 limits
@unittest.skipUnless(tx, NOT_BUILT)
class B05Limits(unittest.TestCase):
    def line(self, bln_id, interval, duration):
        cfg = sysop_cfg()
        cfg['aprs_bln_tx'] = [dict(id=bln_id, group='', text='x', ports=[RF], interval_min=interval,
                                   duration_min=duration, active=True)]
        return Bln.normalize(cfg)['aprs_bln_tx'][0]

    def test_ends_taken(self):
        for bln_id, iv, du in (('1', 10, 60), ('1', 240, 1440), ('A', 30, 60), ('A', 1440, 5760)):
            with self.subTest(id=bln_id, iv=iv, du=du):
                got = self.line(bln_id, iv, du)
                self.assertEqual((got['interval_min'], got['duration_min']), (iv, du))

    def test_outside_refused_to_factory(self):
        for bln_id, iv, du, fiv, fdu in (('1', 9, 240, 30, 240), ('1', 241, 240, 30, 240), ('1', 30, 59, 30, 240),
                                         ('1', 30, 1441, 30, 240), ('A', 29, 2880, 60, 2880),
                                         ('A', 1441, 2880, 60, 2880), ('A', 60, 5761, 60, 2880)):
            with self.subTest(id=bln_id, iv=iv, du=du):
                got = self.line(bln_id, iv, du)
                self.assertEqual((got['interval_min'], got['duration_min']), (fiv, fdu))


# ------------------------------------------------------------------------------------------------- B6-B10 scheduler
@unittest.skipUnless(tx, NOT_BUILT)
class B06B10Scheduler(unittest.TestCase):
    def two_lines(self, ports_a=(RF,), ports_b=(RF,)):
        cfg = sysop_cfg()
        cfg['aprs_bln_tx'] = [dict(id='1', group='', text='a', ports=list(ports_a), interval_min=30, duration_min=240,
                                   active=True),
                              dict(id='2', group='', text='b', ports=list(ports_b), interval_min=30, duration_min=240,
                                   active=True)]
        return cfg

    def due_together(self, port_b):
        clock = Clock()
        sched, sent = Bln.scheduler(sysop_cfg(aprs_bln_tx=[]), clock)
        run_for(sched, clock, 900)                                      # start hold and spreading are over
        for bid, port in (('1', RF), ('2', port_b)):
            sched.add(dict(id=bid, group='', text='t' + bid, ports=[port], interval_min=30, duration_min=240))
        t0 = clock.t
        run_for(sched, clock, 120)
        return [(ts - t0, port) for ts, port, _ in sent]

    def test_b6_30s_per_port_not_between_ports(self):
        got = self.due_together(RF)
        self.assertEqual(len(got), 2, got)
        self.assertGreaterEqual(got[1][0] - got[0][0], 30, 'second frame on the same port 30 s later')
        got = self.due_together(RF2)
        self.assertEqual(sorted(p for _, p in got), sorted([RF, RF2]), got)
        self.assertLess(abs(got[1][0] - got[0][0]), 30, 'no wait between ports')

    def test_b7_31st_frame_of_an_hour_waits(self):
        clock = Clock()
        cfg = sysop_cfg()
        cfg['aprs_bln_tx'] = [dict(id=str(i % 10), group='G%d' % i if i >= 10 else '', text='t%d' % i, ports=[RF],
                                   interval_min=10, duration_min=240, active=True) for i in range(10)]
        sched, sent = Bln.scheduler(cfg, clock)
        run_for(sched, clock, 7200, step=5.0)
        times = sorted(s[0] for s in sent if s[1] == RF)
        for i in range(len(times) - 30):
            self.assertGreaterEqual(times[i + 30] - times[i], 3600, 'more than 30 frames in a rolling hour')

    def test_b8_not_in_first_120s_spread_over_600s(self):
        clock = Clock()
        cfg = sysop_cfg()
        cfg['aprs_bln_tx'] = [dict(id=str(i), group='', text='t', ports=[RF], interval_min=30, duration_min=240,
                                   active=True) for i in range(4)]
        t0 = clock.t
        sched, sent = Bln.scheduler(cfg, clock)
        run_for(sched, clock, 900)
        firsts = sorted(s[0] - t0 for s in sent)
        self.assertTrue(firsts)
        self.assertGreaterEqual(firsts[0], 120)
        self.assertLessEqual(firsts[-1], 120 + 600 + 30 + 30 * 4)
        self.assertGreater(firsts[-1] - firsts[0], 300, 'spread, not all at once')

    def test_b8_line_ended_while_down_not_sent(self):
        clock = Clock()
        cfg = sysop_cfg()
        cfg['aprs_bln_tx'][0]['started'] = clock.t - 5 * 3600            # 4 h lifetime ended
        sched, sent = Bln.scheduler(cfg, clock)
        run_for(sched, clock, 900)
        self.assertEqual(sent, [])

    def test_b9_no_catch_up(self):
        clock = Clock()
        sched, sent = Bln.scheduler(sysop_cfg(gui_cfg_beacon=False), clock)
        run_for(sched, clock, 300)
        sched.cfg['gui_cfg_beacon'] = True if hasattr(sched, 'cfg') else None
        clock.t += 3 * 1800                                             # three due times missed
        run_for(sched, clock, 900)
        self.assertLessEqual(len(sent), 1)

    def test_b10_beacon_switch_stops_all(self):
        clock = Clock()
        sched, sent = Bln.scheduler(sysop_cfg(gui_cfg_beacon=False), clock)
        run_for(sched, clock, 1200)
        self.assertEqual(sent, [])

    def test_b10_remote_lock_sysop_lines_go_on(self):
        """ Q1 (KOORDINATION, spec 4.2/6.3): cfg['remote_lock'] stops user lines only; aprs_send_lock does not exist """
        clock = Clock()
        sched, sent = Bln.scheduler(sysop_cfg(remote_lock=True), clock)
        run_for(sched, clock, 1200)
        self.assertTrue(sent, 'sysop lines go on under the remote lock')


# ------------------------------------------------------------------------------------------------- B11 B12
@unittest.skipUnless(tx, NOT_BUILT)
class B11B12ChangeStop(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.sched, self.sent = Bln.scheduler(sysop_cfg(aprs_bln_tx=[]), self.clock)
        self.key = self.sched.add(dict(id='4', group='', text='alt', ports=[RF], interval_min=30, duration_min=240))
        run_for(self.sched, self.clock, 900)
        self.n = len(self.sent)

    def test_b11_change_due_at_once_started_kept(self):
        started = [ln for ln in self.sched.lines() if ln.get('id') == '4'][0].get('started')
        self.clock.t += 60
        self.sched.change(self.key, 'neu')
        run_for(self.sched, self.clock, 40)
        self.assertGreater(len(self.sent), self.n)
        self.assertTrue(self.sent[-1][2]['info'].endswith(':neu'))
        self.assertEqual([ln for ln in self.sched.lines() if ln.get('id') == '4'][0].get('started'), started)

    def test_b11_other_id_is_a_new_line(self):
        self.sched.add(dict(id='5', group='', text='andere', ports=[RF], interval_min=30, duration_min=240))
        self.assertEqual(len([ln for ln in self.sched.lines() if ln.get('active')]), 2)

    def test_b12_stop_then_delete(self):
        self.assertFalse(self.sched.delete(self.key), 'delete only after stop')
        self.sched.stop(self.key)
        n = len(self.sent)
        run_for(self.sched, self.clock, 3600, step=10)
        self.assertEqual(len(self.sent), n, 'no frame after stop')
        self.assertTrue(self.sched.delete(self.key))
        self.assertEqual(len(self.sent), n, 'no frame for delete')


# ------------------------------------------------------------------------------------------------- B13 own lines
@unittest.skipUnless(store, 'ax25aprs/aprs_msg_store.py not here')
class B13OwnLinesBoard(unittest.TestCase):
    """ runs today: the board key and 'same' over a digi (upsert_bulletin) """

    def pack(self, src, bln, text, path=()):
        return dict(**{'from': src}, addresse=bln, message_text=text, format='bulletin', path=list(path),
                    rx_time=datetime(2026, 12, 26, 18, 0))

    def test_heard_again_over_digi_same(self):
        board, r = store.upsert_bulletin([], self.pack(STATION, 'BLN1', 'Net tonight'))
        self.assertEqual(r, 'new')
        board, r = store.upsert_bulletin(board, self.pack(STATION, 'BLN1', 'Net tonight', ['MD7DIG*']),
                                         now=datetime(2026, 12, 26, 18, 5))
        self.assertEqual((r, len(board)), ('same', 1))

    def test_foreign_line_with_same_id_is_its_own_line(self):
        board, _ = store.upsert_bulletin([], self.pack(STATION, 'BLN1', 'a'))
        board, r = store.upsert_bulletin(board, self.pack('MD3DEF', 'BLN1', 'b'))
        self.assertEqual((r, len(board)), ('new', 2))

    def test_new_text_same_key_changed(self):
        board, _ = store.upsert_bulletin([], self.pack(STATION, 'BLN1', 'a'))
        board, r = store.upsert_bulletin(board, self.pack(STATION, 'BLN1', 'b'))
        self.assertEqual((r, len(board), board[0]['message_text']), ('changed', 1, 'b'))


# ------------------------------------------------------------------------------------------------- B14-B17 CLI/core
@unittest.skipUnless(cli_bln and tx, NO_CLI)
class B14B17CliCore(unittest.TestCase):
    """ through the core functions of §7.3 (the CLI only calls them; the core checks 6.3/6.4 again) """

    def setUp(self):
        self.core = tx
        self.cfg = sysop_cfg(aprs_bln_user_tx=True, aprs_bln_user_ports=[RF], aprs_bln_tx=[])
        if hasattr(tx, 'set_cfg'):
            tx.set_cfg(self.cfg)

    def conn(self, proven=True, call=USER, port_ok=True):
        class Conn:
            pass
        c = Conn()
        c.to_call_str = call
        c.call_unproven = lambda: not proven
        c.user_may_send = lambda port: port_ok
        return c

    def start(self, call=USER, bln_id='3', group='', text='Suche Yagi', proven=True, port_ok=True):
        return self.core.bln_user_start(call, bln_id, group, text, None, None, self.conn(proven, call, port_ok))

    def test_b15_proven_call_sends(self):
        self.assertEqual(self.start(), '')

    def test_b15_refused(self):
        cases = (dict(proven=False), dict(call='MD1XYZ'), dict(call='NOCALL'), dict(call='BLN1'), dict(call='CQ'))
        for kw in cases:
            with self.subTest(**kw):
                self.assertNotEqual(self.start(**kw), '')
        self.cfg['aprs_bln_user_block'] = [USER]
        self.assertNotEqual(self.start(), '')
        self.cfg['aprs_bln_user_block'] = []
        self.cfg['aprs_bln_user_allow'] = ['MD4OTH']
        self.assertNotEqual(self.start(), '')

    def test_b10_remote_lock_user_start_locked(self):
        self.cfg['remote_lock'] = True
        self.assertEqual(self.start(), 'locked')
        self.cfg['remote_lock'] = False
        self.assertEqual(self.start(), '')

    def test_b16_limits(self):
        self.assertEqual(self.start(bln_id='1'), '')
        self.assertEqual(self.start(bln_id='2'), '')
        self.assertNotEqual(self.start(bln_id='3'), '', '2 active lines per user')
        self.assertEqual(self.start(call='MD2ABC-9', bln_id='2', text='Neu'), '', 'change by another SSID')

    def test_b17_port_not_allowed_refused(self):
        self.assertNotEqual(self.start(port_ok=False), '')


# ------------------------------------------------------------------------------------------------- B18 config
@unittest.skipUnless(tx, NOT_BUILT)
class B18Config(unittest.TestCase):
    def test_factory_all_off(self):
        from cfg import default_config
        names = [n for n in dir(default_config) if n.startswith('getNew') and 'aprs' in n.lower()]
        cfg = {}
        for n in names:
            try:
                got = getattr(default_config, n)()
            except TypeError:
                continue
            if isinstance(got, dict) and 'aprs_bln_keep_days' in got:
                cfg = got
        self.assertTrue(cfg)
        self.assertEqual((cfg.get('aprs_bln_tx_active'), cfg.get('aprs_bln_user_tx'), cfg.get('aprs_bln_user_ports'),
                          cfg.get('aprs_bln_tx')), (False, False, [], []))

    def test_bad_values_to_factory_and_inet_dropped(self):
        cfg = sysop_cfg(aprs_bln_tx_active='ja', aprs_bln_user_ports=[INET, 'x'], aprs_bln_user_block='MD1AAA')
        cfg['aprs_bln_tx'] = [dict(id='1', group='', text='alt', ports=[RF], interval_min=30, duration_min=240,
                                   active=True, inet=True),
                              dict(id='ZZ', group='', text='geheim{', ports=[RF], interval_min=30, duration_min=240,
                                   active=True)]
        with self.assertLogs(level='WARNING') as cm:
            got = Bln.normalize(cfg)
        self.assertNotIn('geheim', '\n'.join(cm.output), 'log without the text')
        self.assertIs(got['aprs_bln_tx_active'], False)
        self.assertEqual(got['aprs_bln_user_ports'], [])
        self.assertEqual([ln['id'] for ln in got['aprs_bln_tx']], ['1'])
        self.assertNotIn('inet', got['aprs_bln_tx'][0])


# ------------------------------------------------------------------------------------------------- B19 log
@unittest.skipUnless(cli_bln and tx, NO_CLI)
class B19Log(unittest.TestCase):
    def test_user_actions_logged_refusal_once_without_text(self):
        logged = []
        if not hasattr(tx, 'log_bln_user'):
            self.skipTest('the log hook name is the builder\'s (spec §8: bulletin log)')
        orig = tx.log_bln_user
        tx.log_bln_user = lambda *a, **k: logged.append((a, k))
        self.addCleanup(setattr, tx, 'log_bln_user', orig)
        conn = B14B17CliCore.conn(None)
        tx.bln_user_start(USER, '3', '', 'Hallo', None, None, conn)
        tx.bln_user_stop(USER, '3', '', conn)
        tx.bln_user_delete(USER, '3', '', conn)
        self.assertGreaterEqual(len(logged), 3)
        self.assertTrue(all(USER in repr(x) and '3' in repr(x) for x in logged))


if __name__ == '__main__':
    unittest.main()
