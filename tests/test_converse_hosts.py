"""Tests of the converse host links (Ping-Pong, TNN conversd protocol): two or three engines
joined in memory, no transport, no network. Host names and callsigns are invented (MD<n>xxx)."""
import unittest
from collections import deque

from converse.engine import ConverseEngine
from converse import hostproto as hp

TS = r'\*\*\* \([ \d]\d:\d\d\) '


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class User:
    def __init__(self, engine, call, channel=0, sysop=False):
        self.engine = engine
        self.sent = []
        self.ok = engine.login(self, call, self.sent.append, channel=channel, sysop=sysop)

    def say(self, line: str) -> bool:
        return self.engine.on_line(self, line.encode('UTF-8'))

    def out(self, clear=True) -> str:
        data = b''.join(self.sent).decode('UTF-8', 'replace')
        if clear:
            self.sent.clear()
        return data


class Net:
    """ Links between engines in memory. Output is queued and pumped, so the order of
    delivery is the one of a real link (no recursion between engines). """

    def __init__(self):
        self.q = deque()
        self.closed = []        # (engine, link_id, reason) of engine-side disconnects
        self.wire = []          # (from host, bytes) of everything sent on links

    def link(self, a: ConverseEngine, b: ConverseEngine):
        """ a connects to b """
        id_a, id_b = f"to-{b.hostname}", f"from-{a.hostname}"

        def sink_a(data, src=a):
            self.wire.append((src.hostname, data))
            self.q.append((b, id_b, data))

        def sink_b(data, src=b):
            self.wire.append((src.hostname, data))
            self.q.append((a, id_a, data))

        def closer_a(reason):
            self.closed.append((a, id_a, reason))
            self.q.append(('close', b, id_b))

        def closer_b(reason):
            self.closed.append((b, id_b, reason))
            self.q.append(('close', a, id_a))

        self.assert_true(b.link_open(id_b, sink_b, closer_b, peer=a.hostname, outgoing=False))
        self.assert_true(a.link_open(id_a, sink_a, closer_a, peer=b.hostname, outgoing=True))
        self.pump()
        return id_a, id_b

    @staticmethod
    def assert_true(v):
        if not v:
            raise AssertionError('link_open refused')

    def pump(self, limit=10000):
        n = 0
        while self.q and n < limit:
            item = self.q.popleft()
            n += 1
            if item[0] == 'close':
                item[1].link_close(item[2], 'peer closed')
                continue
            eng, link_id, data = item
            for line in data.replace(b'\n', b'\r').split(b'\r'):
                if line:
                    eng.link_input(link_id, line)
        if self.q:
            raise AssertionError('link traffic does not settle')

    def wire_text(self) -> str:
        return b''.join(d for _h, d in self.wire).decode('latin-1')


def engine(name, clock, **limits):
    return ConverseEngine(hostname=name, version='9.9', clock=clock, limits=limits or None)


class _Two(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.net = Net()
        self.A = engine('md1nod', self.clock)
        self.B = engine('md2nod', self.clock)


class TestProto(unittest.TestCase):

    def test_split_and_abbreviation(self):
        self.assertEqual(hp.split_command('/\xff\x80USER a b'), ('user', 'a b'))
        self.assertEqual(hp.split_command('/\xff\x80us a'), ('user', 'a'))       # first match
        self.assertEqual(hp.split_command('/\xff\x80u x'), ('uadd', 'x'))
        self.assertEqual(hp.split_command('/\xff\x80SYSI a'), (None, 'sysi'))

    def test_args_keep_nick_case(self):
        a = hp.Args('MD1AAA:Fritz  -1 7 rest of  text')
        self.assertEqual(a.lc(), 'md1aaa:Fritz')
        self.assertEqual(a.num(), -1)
        self.assertEqual(a.num(), 7)
        self.assertEqual(a.all(), 'rest of  text')

    def test_host_ok(self):
        self.assertTrue(hp.host_ok('md1nod'))
        self.assertTrue(hp.host_ok('md9'))      # TNN wants 4, but real TNN hosts have 3 (21.12.)
        self.assertTrue(hp.host_ok('x'))
        self.assertFalse(hp.host_ok(''))
        self.assertFalse(hp.host_ok('1234'))
        self.assertFalse(hp.host_ok('a' * 16))
        self.assertFalse(hp.host_ok('md1 nod'))

    def test_fmt(self):
        self.assertEqual(hp.fmt('ping'), '/\xff\x80PING\r')
        self.assertEqual(hp.fmt('cmsg', 'md1aaa', 5, 'hi'), '/\xff\x80CMSG md1aaa 5 hi\r')


class TestHandshake(_Two):

    def test_host_lines_on_the_wire(self):
        self.net.link(self.A, self.B)
        wire = self.net.wire
        self.assertEqual(wire[0], ('md1nod', b'/\xff\x80HOST md1nod PoPT-cv2 Admpun\r'))
        self.assertTrue(wire[1][1].startswith(b'/\xff\x80HOST md2nod PoPT-cv2 Admpun\r'))
        self.assertEqual([l['state'] for l in self.A.link_items()], ['host'])
        self.assertEqual([l['host'] for l in self.B.link_items()], ['md1nod'])
        self.assertEqual([(d['name'], d['rtt']) for d in self.A.dest_items()], [('md2nod', 1)])

    def test_text_before_host_is_ignored(self):
        self.B.link_open('x', lambda d: None, peer='md1nod')
        self.B.link_input('x', b'md2nod:MD2NOD-1} Welcome to the node')
        self.B.link_input('x', b'/who')
        self.assertEqual(self.B.link_items()[0]['state'], 'unknown')

    def test_dump_carries_existing_users_topic_and_modes(self):
        a = User(self.A, 'MD1AAA', channel=7)
        a.say('/topic Test topic')
        a.say('/mode +t')
        b = User(self.B, 'MD2BBB', channel=7)
        self.net.link(self.A, self.B)
        snap = self.B.snapshot()
        self.assertEqual([(r['name'], r['host'], r['channels']) for r in snap['remote_users']],
                         [('md1aaa', 'md1nod', [7])])
        b.out()
        b.say('/topic')
        self.assertIn('Test topic', b.out())
        self.assertEqual([c['flags'] for c in snap['channels'] if c['number'] == 7], ['t'])

    def test_partner_restart_on_the_same_session(self):
        """ AXIP hunt R42: the dialing partner restarted at once; our L2 took its SABM as a reset, so its
        new 'convers' and HOST arrive on the established link. Before: ignored, the partner waited for
        PING or its HOST timeout. Now: its old users leave, we answer HOST and dump our state at once. """
        ida, idb = self.net.link(self.A, self.B)
        a = User(self.A, 'MD1AAA', channel=7)
        b = User(self.B, 'MD2BBB', channel=7)
        self.net.pump()
        b.out()
        self.net.wire.clear()
        self.B.link_input(idb, b'/\xff\x80HOST md1nod PoPT-cv2 Admpun')   # duplicate right after: ignored
        self.assertEqual(self.net.wire, [])
        self.assertNotIn('left', b.out())
        self.clock.t += 31                                           # the restart takes its time
        self.B.link_input(idb, b'/\xff\x80HOST')                    # no name: changes nothing
        self.assertEqual(self.net.wire, [])
        self.assertEqual([(l['state'], l['host']) for l in self.B.link_items()], [('host', 'md1nod')])
        with self.assertLogs('', 'INFO') as logs:
            self.B.link_input(idb, b'convers')                       # a node command: ignored
            self.B.link_input(idb, b'/\xff\x80HOST md1nod PoPT-cv2 Admpun')
        self.assertIn('HOST again, the partner restarted', '\n'.join(logs.output))
        self.assertIn('md1aaa@md1nod left channel 7 (md2nod<>md1nod broken)', b.out())
        sent = b''.join(d for h, d in self.net.wire if h == 'md2nod')
        self.assertTrue(sent.startswith(b'/\xff\x80HOST md2nod '), sent[:60])
        self.assertIn(b'md2bbb', sent)                               # our users in the dump
        self.assertEqual([(l['state'], l['host']) for l in self.B.link_items()], [('host', 'md1nod')])
        self.assertEqual(self.B.snapshot()['remote_users'], [])
        # the restarted partner announces its users again: they are back
        self.B.link_input(idb, b'/\xff\x80USER md1aaa md1nod 0 -1 7')
        self.assertIn('md1aaa@md1nod joined channel 7', b.out())
        # a HOST on our own outgoing link stays ignored (the partner never re-handshakes there)
        self.net.wire.clear()
        self.A.link_input(ida, b'/\xff\x80HOST md2nod PoPT-cv2 Admpun')
        self.assertEqual(self.net.wire, [])
        a.out()

    def test_unknown_host_times_out(self):
        closed = []
        self.B.link_open('x', lambda d: None, closed.append, peer='md1nod')
        self.clock.t += 61
        self.B.tick()
        self.assertEqual(closed, ['timeout'])
        self.assertEqual(self.B.link_items(), [])

    def test_link_table_full(self):
        B = engine('md2nod', self.clock, links_max=1)
        self.assertTrue(B.link_open('x', lambda d: None))
        self.assertFalse(B.link_open('y', lambda d: None))


class TestTraffic(_Two):

    def setUp(self):
        super().setUp()
        self.net.link(self.A, self.B)
        self.a = User(self.A, 'MD1AAA-3')
        self.b = User(self.B, 'MD2BBB')
        self.net.pump()
        self.a.out(), self.b.out()

    def test_join_notice_from_remote(self):
        c = User(self.A, 'MD1CCC')
        self.net.pump()
        self.assertRegex(self.b.out(), TS + r'md1ccc@md1nod joined channel 0\r')
        c.say('/q')
        self.net.pump()
        self.assertRegex(self.b.out(), TS + r'md1ccc@md1nod left channel 0 \(/quit\)\.\r')

    def test_channel_message_both_ways(self):
        self.a.say('hello there')
        self.net.pump()
        self.assertEqual(self.b.out(), '<md1aaa>: hello there\r')
        self.b.say('hi back')
        self.net.pump()
        self.assertEqual(self.a.out(), '<md2bbb>: hi back\r')

    def test_action(self):
        self.a.say('/me waves')
        self.net.pump()
        self.assertEqual(self.b.out(), '*** md1aaa@md1nod waves\r')

    def test_private_message(self):
        self.a.say('/m md2bbb psst')
        self.net.pump()
        self.assertEqual(self.b.out(), '<*md1aaa*>: psst\r')
        self.assertIn('/\xff\x80UMSG md1aaa md2bbb psst\r', self.net.wire_text())

    def test_private_message_filtered(self):
        self.b.say('/filter md1aaa')
        self.b.out()
        self.a.say('/m md2bbb psst')
        self.net.pump()
        self.assertEqual(self.b.out(), '')
        self.assertRegex(self.a.out(), TS + r'Your messages are ignored by md2bbb\r')

    def test_who_lists_remote_user(self):
        self.b.say('/who')
        out = self.b.out()
        self.assertIn('md1aaa', out)
        self.assertIn('md2bbb', out)

    def test_local_channel_is_not_forwarded(self):
        self.a.say('/channel 5')
        self.b.say('/channel 5')
        self.a.say('/mode +l')
        self.net.pump()
        self.b.out()
        self.a.say('stays here')
        self.net.pump()
        self.assertEqual(self.b.out(), '')

    def test_nick_goes_to_nick_hosts(self):
        self.a.say('/nick Fritz')
        self.net.pump()
        self.assertEqual([r['nick'] for r in self.B.snapshot()['remote_users']], ['Fritz'])
        self.a.say('moin')
        self.net.pump()
        self.assertEqual(self.b.out(), '<md1aaa:Fritz>: moin\r')

    def test_topic_and_mode(self):
        self.a.say('/topic Antennas')
        self.net.pump()
        self.assertRegex(self.b.out(), TS + r'md1aaa@md1nod set the topic of channel 0:\r    Antennas\r')
        self.a.say('/channel 5')
        self.b.say('/channel 5')
        self.a.say('/mode 5 +m')
        self.net.pump()
        self.assertIn('/\xff\x80MODE 5 -sptiml+M\r', self.net.wire_text())
        self.assertEqual([c['flags'] for c in self.B.snapshot()['channels'] if c['number'] == 5], ['m'])

    def test_away(self):
        self.a.say('/away lunch')
        self.net.pump()
        self.assertRegex(self.b.out(), TS + r'md1aaa@md1nod has gone away:\r    lunch\r')

    def test_double_login_over_the_network(self):
        sent = []
        self.assertFalse(self.B.login(object(), 'MD1AAA-5', sent.append))
        self.assertIn(b'call md1aaa is logged in at the host md1nod!', b''.join(sent))

    def test_invite_remote(self):
        self.a.say('/channel 9')
        self.a.out()
        self.a.say('/invite md2bbb 9')
        self.net.pump()
        self.assertIn('Please join convers channel 9.', self.b.out())

    def test_link_loss_removes_users(self):
        self.B.link_close('from-md1nod')
        self.assertRegex(self.b.out(), TS + r'md1aaa@md1nod left channel 0 \(md2nod<>md1nod broken\)\.\r')
        self.assertEqual(self.B.snapshot()['remote_users'], [])
        self.assertEqual([(d['name'], d['rtt']) for d in self.B.dest_items()], [('md1nod', 0)])

    def test_remote_oper_gives_no_local_rights(self):
        self.B.link_input('from-md1nod', b'/\xff\x80OPER md1nod -1 md2bbb')
        self.assertFalse(self.B.get_user(self.b).sysop)
        self.B.link_input('from-md1nod', b'/\xff\x80OPER md1nod 0 md2bbb')
        self.assertTrue(self.B.get_user(self.b).is_op(0))       # channel level is allowed

    def test_control_characters_from_link_are_removed(self):
        self.B.link_input('from-md1nod', b'/\xff\x80CMSG md1aaa 0 bad\x07\x1b[2Jtext')
        self.assertEqual(self.b.out(), '<md1aaa>: bad[2Jtext\r')

    def test_tnn_sender_with_nickname_and_blanks(self):
        """ TestBBS r37 (TNN TEST02): TNN sends 'call:Nick' unquoted, the nickname may contain blanks:
        CMSG md5gst:MD5GST Testnutze 0 text / UMSG md5gst:MD5GST Testnutze md2bbb text. Both arrive. """
        self.B.link_input('from-md1nod', b'/\xff\x80CMSG md5gst:MD5GST Testnutze 0 Testtext 4 im Kanal 0')
        self.assertIn('Testtext 4 im Kanal 0', self.b.out())
        self.B.link_input('from-md1nod', b'/\xff\x80UMSG md5gst:MD5GST Testnutze md2bbb Testtext 5 privat')
        out = self.b.out()
        self.assertIn('Testtext 5 privat', out)
        self.assertIn('md5gst', out)
        # without blanks and without a nickname unchanged
        self.B.link_input('from-md1nod', b'/\xff\x80CMSG md5gst:Max 0 eins')
        self.assertIn('eins', self.b.out())
        self.B.link_input('from-md1nod', b'/\xff\x80UMSG md5gsv md2bbb zwei')
        self.assertIn('zwei', self.b.out())

    def test_message_that_reaches_nobody_is_logged(self):
        """ never silent, but without the text (user data) """
        with self.assertLogs('', level='WARNING') as logs:
            self.B.link_input('from-md1nod', b'/\xff\x80UMSG md5gst:Max md9xxx geheim')
        self.assertIn('umsg from md5gst:max', ' '.join(logs.output).lower())
        self.assertNotIn('geheim', ' '.join(logs.output))
        self.assertEqual(self.b.out(), '')

    def test_latin1_on_the_wire(self):
        self.a.say('Grüße')
        self.net.pump()
        self.assertIn('CMSG md1aaa 0 Grüße\r', self.net.wire_text())
        self.assertEqual(self.b.out(), '<md1aaa>: Grüße\r')
        self.a.say('snow ☃')
        self.net.pump()
        self.assertEqual(self.b.out(), '<md1aaa>: snow ?\r')

    def test_ping_pong(self):
        self.clock.t += 61
        self.A.tick()
        self.clock.t += 2
        self.net.pump()
        link = self.A.link_items()[0]
        self.assertEqual(link['txtime'], 2)
        self.assertIn('/\xff\x80PING\r', self.net.wire_text())


class TestTree(unittest.TestCase):

    def setUp(self):
        self.clock = Clock()
        self.net = Net()
        self.A = engine('md1nod', self.clock)
        self.B = engine('md2nod', self.clock)
        self.C = engine('md3nod', self.clock)
        self.net.link(self.A, self.B)
        self.net.link(self.B, self.C)
        self.a = User(self.A, 'MD1AAA')
        self.c = User(self.C, 'MD3CCC')
        self.net.pump()
        self.a.out(), self.c.out()

    def _side_link(self, name='md5nod'):
        """ A second, unconfigured-peer link into A, handshaken as host 'name' """
        out, closed = [], []
        self.assertTrue(self.A.link_open('side', out.append, closed.append, peer='', outgoing=False))
        self.A.link_input('side', f'/\xff\x80HOST {name} 9.9 Admpun'.encode('latin-1'))
        self.assertEqual([l['state'] for l in self.A.link_items()], ['host', 'host'])
        return out, closed

    def test_mode_minus_o_sends_no_oper(self):
        """ Review V2a (a): OPER only for '+o' """
        self.c.say('/j 5')
        self.net.pump()
        self.net.wire.clear()
        self.B.link_input('from-md1nod', b'/\xff\x80MODE 5 -o md3ccc')
        self.net.pump()
        self.assertNotIn('OPER', self.net.wire_text())
        self.B.link_input('from-md1nod', b'/\xff\x80MODE 5 +o md3ccc')
        self.net.pump()
        self.assertIn('/\xff\x80OPER md1nod 5 md3ccc\r', self.net.wire_text())

    def test_configured_peer_must_announce_its_name(self):
        """ Review V2a (b): with a fixed name, another name is refused and named in the reason """
        closed, learned = [], []
        self.A.host_learned = lambda peer, host: learned.append((peer, host))
        self.assertTrue(self.A.link_open('x', lambda d: None, closed.append, peer='md4nod', outgoing=False,
                                         expect='md4nod'))
        self.A.link_input('x', b'/\xff\x80HOST md9xyz 9.9 Admpun')
        self.assertEqual(closed, ['wrong host: md9xyz'])
        self.assertEqual(learned, [])
        self.assertNotIn('md9xyz', [d['name'] for d in self.A.dest_items()])

    def test_partner_name_is_learned(self):
        """ KOORDINATION>CONVERSE-21: without a fixed name the announced one is taken (like TNN cname),
        also with 3 characters """
        closed, learned = [], []
        self.A.host_learned = lambda peer, host: learned.append((peer, host))
        self.assertTrue(self.A.link_open('x', lambda d: None, closed.append, peer='md4nod', outgoing=False))
        self.A.link_input('x', b'/\xff\x80HOST md9 PP-3.14t Admpun')
        self.assertEqual((closed, learned), ([], [('md4nod', 'md9')]))
        self.assertEqual([l['host'] for l in self.A.link_items() if l['id'] == 'x'], ['md9'])
        self.A.link_input('x', b'/\xff\x80USER md9tnn md9 1800000000 -1 0 Hi')
        self.assertIsNotNone(self.A._remote_find('md9tnn', 'md9'))           # users of a 3-char host

    def test_pingpong_partner_with_a_place_name(self):
        """ Live 21.12. (KOORDINATION>CONVERSE-22): ping-pong conversd 3.14t announces a free name
        with a capital letter; taken (lower case, as names are compared), its users are kept """
        closed, learned = [], []
        self.A.host_learned = lambda peer, host: learned.append((peer, host))
        self.assertTrue(self.A.link_open('x', lambda d: None, closed.append, peer='md9nod', outgoing=False))
        self.A.link_input('x', b'/\xff\x80HOST Musterstadt PP-3.14t Admpun')
        self.assertEqual((closed, learned), ([], [('md9nod', 'musterstadt')]))
        link = [l for l in self.A.link_items() if l['id'] == 'x'][0]
        self.assertEqual((link['host'], link['rev'], link['features'], link['state']),
                         ('musterstadt', 'PP-3.14t', 'Admpun', 'host'))
        self.A.link_input('x', b'/\xff\x80USER md9abc Musterstadt 1800000000 -1 0 Hallo')
        self.assertIsNotNone(self.A._remote_find('md9abc', 'musterstadt'))

    def test_learned_name_of_another_link_is_refused(self):
        closed = []
        self.assertTrue(self.A.link_open('x', lambda d: None, closed.append, peer='md4nod'))
        self.A.link_input('x', b'/\xff\x80HOST md9 PP-3.14t Admpun')
        self.assertTrue(self.A.link_open('y', lambda d: None, closed.append, peer='md5nod'))
        self.A.link_input('y', b'/\xff\x80HOST md9 PP-3.14t Admpun')
        self.assertEqual(closed, ['host in use: md9'])

    def test_away_only_from_the_link_of_the_user(self):
        """ Review V2a (c): a user is changed only by the link it came from """
        self._side_link()
        when = int(self.clock()) + 5
        self.A.link_input('side', f'/\xff\x80AWAY md3ccc md3nod {when} gone fishing'.encode('latin-1'))
        self.net.pump()
        self.assertEqual(self.a.out(), '')
        ru = self.A._remote_find('md3ccc', 'md3nod')
        self.assertEqual(ru.away, '')

    def test_hosts_all_with_link(self):
        """ V2c: /hosts # lists every destination with rtt and the link it is reached by """
        self.a.say('/hosts #')
        out = self.a.out()
        self.assertRegex(out, r'md2nod +\(PoPT-cv2\) +\d+ ->md2nod')
        self.assertRegex(out, r'md3nod +\(popt-cv2\) +\d+ ->md2nod')      # TNN: DEST rev lower case

    def test_hosts_route_to_a_destination(self):
        """ V2c: /hosts <dest> shows the first hop and asks the hosts on the way (ROUT) """
        self.net.wire.clear()
        self.a.say('/hosts md3nod')
        self.net.pump()
        out = self.a.out()
        self.assertRegex(out, r'\*\*\* Host : md3nod \(popt-cv2\) T=\d+s\r'
                              r'\*\*\* route: md1nod \(\d+\) md2nod -> md3nod\r')
        self.assertIn('/\xff\x80ROUT md3nod md1aaa 99\r', self.net.wire_text())
        self.assertIn('*** route: md2nod (', out)                  # answer of the middle host
        self.net.wire.clear()
        self.a.say('/hosts md2nod')
        self.net.pump()
        self.assertNotIn('ROUT', self.net.wire_text())            # direct neighbour: no request
        self.a.out()
        self.a.say('/hosts md9xyz')
        self.assertEqual(self.a.out(), '*** no route to md9xyz\r')

    def test_links_remote_query(self):
        """ V2c: /links @host asks that host, its table comes back as conversd notices """
        self.a.say('/links @md3nod')
        self.net.pump()
        out = self.a.out()
        self.assertTrue(out.startswith('*** Request sent to md3nod.\r'))
        self.assertIn('*** Links at md3nod', out)
        self.a.say('/links @md1nod')
        self.assertIn('md2nod', self.a.out())                     # own name: the local table
        self.a.say('/links md5nod MD5NOD 0')
        self.assertEqual(self.a.out(), 'You must be an operator to set up new links\r')

    def _flood_user(self):
        """ A on a tight flood limit: 2 lines in 10 s """
        self.A.limits['rate_lines'], self.A.limits['rate_window'] = 2, 10
        self.net.pump()
        self.net.wire.clear()

    def test_remote_queries_are_rate_limited(self):
        """ Review R17: /hosts <dest> and /links @host go through the user flood limit """
        self._flood_user()
        for _ in range(5):
            self.a.say('/hosts md3nod')
            self.net.pump()
        self.assertEqual(self.net.wire_text().count('ROUT md3nod md1aaa'), 2)
        self.assertIn('Too many lines', self.a.out())
        self.clock.t += 11
        self.net.wire.clear()
        for _ in range(5):
            self.a.say('/links @md3nod')
            self.net.pump()
        from_a = b''.join(d for h, d in self.net.wire if h == 'md1nod')
        self.assertEqual(from_a.count(b'/\xff\x80LINK md1aaa md3nod'), 2)

    def test_remote_queries_check_the_host_name(self):
        """ Review R17: nothing is flooded for an invalid host name """
        self.net.wire.clear()
        self.a.say('/links @x!y')
        self.a.say('/hosts 12')
        self.net.pump()
        self.assertEqual(self.net.wire_text(), '')
        out = self.a.out()
        self.assertEqual(out, '*** no such host\r*** no such host\r')

    def test_destinations_through_the_middle(self):
        self.assertEqual(sorted(d['name'] for d in self.A.dest_items()), ['md2nod', 'md3nod'])
        self.assertEqual(sorted(d['name'] for d in self.C.dest_items()), ['md1nod', 'md2nod'])

    def test_messages_over_two_links(self):
        self.a.say('far away')
        self.net.pump()
        self.assertEqual(self.c.out(), '<md1aaa>: far away\r')
        self.c.say('/m md1aaa direct')
        self.net.pump()
        self.assertEqual(self.a.out(), '<*md3ccc*>: direct\r')

    def test_each_event_once(self):
        b = User(self.B, 'MD2BBB')
        self.net.pump()
        self.a.out(), self.c.out(), b.out()
        self.a.say('once')
        self.net.pump()
        self.assertEqual(b.out(), '<md1aaa>: once\r')
        self.assertEqual(self.c.out(), '<md1aaa>: once\r')

    def test_loop_is_dropped(self):
        self.net.link(self.C, self.A)
        reasons = [r for _e, _i, r in self.net.closed]
        self.assertIn('loop detect', reasons)
        # still a tree afterwards: traffic settles and arrives once
        self.a.say('after loop')
        self.net.pump()
        self.assertEqual(self.c.out().count('<md1aaa>: after loop\r'), 1)

    def test_middle_link_loss(self):
        self.B.link_close('from-md1nod')
        self.net.pump()
        self.assertRegex(self.c.out(), TS + r'md1aaa@md1nod left channel 0 \(md2nod<>md1nod broken\)\.\r')
        self.assertEqual([(d['name'], d['rtt']) for d in self.C.dest_items() if d['name'] == 'md1nod'],
                         [('md1nod', 0)])

    def test_unknown_command_is_passed_on(self):
        self.B.link_input('from-md1nod', b'/\xff\x80SYSI md2bbb all')
        self.net.pump()
        # passed on unchanged (spec; TNN lower-cases the command word)
        self.assertIn('/\xff\x80SYSI md2bbb all\r', self.net.wire_text())

    def test_route(self):
        self.B.link_input('from-md1nod', b'/\xff\x80ROUT md3nod md1aaa 99')
        self.net.pump()
        self.assertEqual(self.a.out(), '*** route: md2nod (0) md3nod -> md3nod\r')


class TestWebUsers(_Two):
    """ PRIO 42: a web user ('(web)' in /who) that stays on this host (local_only) """

    def web(self, engine, call, local_only=True, channel=0):
        u = User.__new__(User)
        u.engine, u.sent = engine, []
        u.ok = engine.login(u, call, u.sent.append, channel=channel, tag='web', local_only=local_only)
        return u

    def setUp(self):
        super().setUp()
        self.net.link(self.A, self.B)
        self.b = User(self.B, 'MD2BBB')
        self.net.pump()

    def test_web_user_stays_on_this_host(self):
        w = self.web(self.A, 'MD1WEB-1')
        a = User(self.A, 'MD1AAA')
        self.net.pump()
        self.wire_before = len(self.net.wire)
        self.assertTrue(w.ok)
        w.say('hello from the web')
        w.say('/join 5')
        w.say('/msg md2bbb private')
        w.say('/away gone')
        w.say('/quit')
        self.net.pump()
        sent = b''.join(d for _h, d in self.net.wire[self.wire_before:])
        self.assertNotIn(b'md1web', sent)
        self.assertNotIn('md1web', self.b.out())
        self.assertIn('hello from the web', a.out())      # local users see him
        self.assertIn('md2bbb@md2nod is not reachable from here (local only)', w.out())

    def test_web_user_reaches_local_users_privately(self):
        w = self.web(self.A, 'MD1WEB')
        a = User(self.A, 'MD1AAA')
        w.say('/msg md1aaa hi local')
        self.assertIn('hi local', a.out())
        w.say('/invite md2bbb')
        self.assertIn('not reachable from here (local only)', w.out())
        w.say('/invite md9zzz')
        self.assertIn('No such user: md9zzz', w.out())
        self.net.pump()
        self.assertNotIn('md1web', self.b.out())
        self.assertGreater(self.A.stats['local_only'], 0)

    def test_web_tag_in_who_only_on_this_host(self):
        w = self.web(self.A, 'MD1WEB', local_only=False)
        self.net.pump()
        a = User(self.A, 'MD1AAA')
        a.say('/who')
        self.assertIn('md1web(web)', a.out())
        self.assertIn('md1web(web)', self.A.online_text())
        self.b.out()
        self.b.say('/who')
        who_b = self.b.out()
        self.assertIn('md1web', who_b)                       # visible, the sysop allowed it
        self.assertNotIn('(web)', who_b)                     # the tag never travels
        w.say('/quit')

    def test_inventory_of_a_new_link_leaves_the_web_user_out(self):
        self.web(self.A, 'MD1WEB')
        C = engine('md3nod', self.clock)
        start = len(self.net.wire)
        self.net.link(C, self.A)
        self.net.pump()
        sent = b''.join(d for _h, d in self.net.wire[start:])
        self.assertIn(b'md2bbb', sent)
        self.assertNotIn(b'md1web', sent)

    def test_channel_rows(self):
        w = self.web(self.A, 'MD1WEB')
        self.b.say('/join 7')
        self.b.say('/topic hello 7')
        self.net.pump()
        rows = {r['channel']: r for r in self.A.channel_rows()}
        self.assertEqual(rows[0]['users'], 2)               # web user and md2bbb (/join keeps 0)
        self.assertEqual((rows[7]['users'], rows[7]['topic']), (1, 'hello 7'))
        w.say('/join 9')
        w.say('/mode 9 +s')
        self.assertNotIn(9, [r['channel'] for r in self.A.channel_rows()])
        self.assertIn(9, [r['channel'] for r in self.A.channel_rows(w)])


class TestTnnCommands(_Two):
    """ PRIO 9 TNN comparison: /cstat, /online, /sysinfo, /hostname (cvs_cmds.h cmdtable) """

    def setUp(self):
        super().setUp()
        self.net.link(self.A, self.B)
        self.a = User(self.A, 'MD1AAA')
        self.s = User(self.A, 'MD1SYS', sysop=True)
        self.net.pump()
        self.a.out(), self.s.out()

    def test_order_keeps_old_abbreviations(self):
        from converse.commands import ConverseCommands
        resolve = lambda w: ConverseCommands.resolve(w)[0]
        self.assertEqual([resolve(w) for w in ('c', 'cs', 'h', 'ho', 'hosts', 'n', 'ni', 'o', 's', 'sy')],
                         ['channel', 'cstat', 'help', 'hostname', 'hosts', 'name', 'nickname', 'online',
                          'send', 'sysinfo'])

    def test_cstat_is_links_and_hosts(self):
        self.a.say('/links')
        self.a.say('/hosts')
        both = self.a.out()
        self.a.say('/cstat')
        self.assertEqual(self.a.out(), both)
        self.a.say('/hosts #')
        only = self.a.out()
        self.a.say('/cstat #')
        self.assertEqual(self.a.out(), only)
        self.assertIn('md2nod', only)

    def test_online_is_who(self):
        self.a.say('/who')
        who = self.a.out()
        self.a.say('/online')
        self.assertEqual(self.a.out(), who)
        self.assertIn('md1aaa', who.lower())

    def test_name_only_changes_the_channel(self):
        """ /name of conversd clients: the name is ignored, the channel joined like /join """
        self.a.say('/name md1zzz 7')
        self.a.out()
        self.a.say('/channel')
        out = self.a.out()
        self.assertIn('channel 7', out)
        self.a.say('/who')
        who = self.a.out().lower()
        self.assertIn('md1aaa', who)
        self.assertNotIn('md1zzz', who)
        self.a.say('/name md1zzz')
        self.assertIn('channel 7', self.a.out())

    def test_sysinfo(self):
        asked = []
        self.A.help_provider = lambda topic, user: asked.append(topic) or 'Our node: test text\r'
        self.a.say('/sysinfo')
        out = self.a.out()
        self.assertEqual(asked, ['sysinfo'])
        self.assertTrue(out.startswith('*** PoPT-Converse'))
        self.assertIn('Our node: test text\r', out)
        self.assertIn('is up for', out)
        self.A.help_provider = None                     # no help files: version and run time
        self.a.say('/sysinfo')
        self.assertEqual(self.a.out().count('\r'), 2)

    def test_hostname_shown_to_all_changed_only_by_the_sysop(self):
        calls = []

        def hook(name):
            calls.append(name)
            if name == 'md1new':
                self.A.hostname = name
                return True, name
            return False, {'x': 'bad name', 'md1old': 'links open'}.get(name, '?')
        self.A.hostname_hook = hook
        self.a.say('/hostname')
        self.assertEqual(self.a.out(), '*** Hostname is md1nod.\r')
        self.a.say('/hostname md1new')
        self.assertEqual((self.a.out(), calls), ('*** You must be an operator!\r', []))
        self.s.say('/hostname x')
        self.assertIn('4 to 9 characters', self.s.out())
        self.s.say('/hostname md1old')
        self.assertIn('Not while host links are open', self.s.out())
        self.s.say('/hostname md1new  extra')
        self.assertEqual(self.s.out(), '*** Convers hostname changed to md1new.\r')
        self.assertEqual(calls, ['x', 'md1old', 'md1new'])
        self.A.hostname_hook = None
        self.s.say('/hostname md1xyz')
        self.assertIn('cannot be changed here', self.s.out())


class TestLimits(_Two):

    def test_link_flood_is_dropped(self):
        B = engine('md2nod', self.clock, link_rate_lines=5)
        self.net.link(self.A, B)
        b = User(B, 'MD2BBB')
        a = User(self.A, 'MD1AAA')
        self.net.pump()
        b.out()
        self.clock.t += 11                                      # the handshake used the window
        for i in range(10):
            B.link_input('from-md1nod', f'/\xff\x80CMSG md1aaa 0 line {i}'.encode('latin-1'))
        self.assertEqual(b.out().count('<md1aaa>'), 5)
        self.assertTrue(a.ok)

    def test_long_unknown_command_not_passed_on(self):
        C = engine('md3nod', self.clock)
        self.net.link(self.A, self.B)
        self.net.link(self.B, C)
        before = len(self.net.wire)
        self.B.link_input('from-md1nod', b'/\xff\x80XXXX ' + b'a' * 300)
        self.net.pump()
        self.assertEqual(len(self.net.wire), before)

    def test_queue_overflow_drops_the_link(self):
        A = engine('md1nod', self.clock, link_queue=300)
        for i in range(15):
            User(A, f'MD1A{i:02d}')
        self.net.link(A, self.B)
        self.assertIn('queue overflow', [r for _e, _i, r in self.net.closed])
        self.assertEqual(A.link_items(), [])

    def test_remote_user_limit(self):
        B = engine('md2nod', self.clock, remote_users_max=3)
        for i in range(6):
            User(self.A, f'MD1A{i:02d}')
        self.net.link(self.A, B)
        self.assertEqual(len(B.snapshot()['remote_users']), 3)


class TestLongRun(_Two):
    """ Long-run review DEV-Cleanup L3: one bad link or user must not stop the others """

    def test_error_on_one_link_keeps_ping_on_the_others(self):
        C = engine('md3nod', self.clock)
        self.net.link(self.A, self.B)
        self.net.link(self.A, C)
        broken = self.A._links['to-md2nod']
        broken.test_next = None                     # comparing it raises TypeError
        self.net.wire.clear()
        self.clock.t += 61
        with self.assertLogs('PoPT', level='ERROR') as cm:
            self.A.tick()
        self.assertTrue(any('md2nod' in r or 'to-md2nod' in r for r in cm.output))
        self.net.pump()
        self.assertIn('/\xff\x80PING\r', b''.join(d for h, d in self.net.wire if h == 'md1nod').decode('latin-1'))

    def test_unknown_encoding_falls_back_to_latin1(self):
        a = User(self.A, 'MD1AAA')
        sent = []
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertTrue(self.A.login(object(), 'MD1BBB', sent.append, encoding='no-such-codec'))
        self.assertTrue(any('no-such-codec' in r for r in cm.output))
        self.assertIn(b'PoPT-Converse', b''.join(sent))                # the welcome got through
        sent.clear()
        a.say('Grüße')
        self.assertIn('Grüße'.encode('latin-1'), b''.join(sent))


class TestTrace(_Two):

    def test_trace_off_by_default(self):
        t = User(self.B, 'MD2TTT', channel=32767)
        self.net.link(self.A, self.B)
        t.out()
        User(self.A, 'MD1AAA')
        self.net.pump()
        self.assertNotIn('RX md1nod', t.out())

    def test_trace_on(self):
        B = engine('md2nod', self.clock, trace=True)
        t = User(B, 'MD2TTT', channel=32767)
        self.net.link(self.A, B)
        out = t.out()
        self.assertIn('RX md1nod: /..HOST md1nod PoPT-cv2 Admpun', out)
        self.assertIn('TX md1nod: /..HOST md2nod', out)


if __name__ == '__main__':
    unittest.main()
