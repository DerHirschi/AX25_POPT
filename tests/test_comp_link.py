""" ax25_comp.comp_link: switching of the online compression (SP //COMP, TOP #HUF#), no codec """
import unittest

from ax25.ax25_comp.comp_link import CompLink, Out, sid_family, FAMILY_SP, FAMILY_TOP, ASK_TIMEOUT, LINE_MAX


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def pair(family, ready=True):
    clock = Clock()
    return CompLink(family, ready, clock), CompLink(family, ready, clock), clock


def deliver(outs, to):
    """ the lines of one side arrive at the other; returns its answers. A packed line must meet an rx that is on,
        a plain one an rx that is off: otherwise the receiver could not read it. """
    answers = []
    for out in outs:
        assert out.packed == to.rx, (out, to.state())
        answers += to.feed(out.text)
    return answers


class TestSp(unittest.TestCase):

    def test_on_and_off(self):
        a, b, _ = pair(FAMILY_SP)
        req = a.start()
        self.assertEqual(req, [Out(b'//COMP 1\r', False)])
        self.assertEqual(a.state(), 'ask')
        ans = deliver(req, b)
        self.assertEqual(ans, [Out(b'//COMP 1\r', False)])
        self.assertEqual(b.state(), 'on')
        self.assertEqual(deliver(ans, a), [])                   # the answer is not answered again
        self.assertEqual(a.state(), 'on')
        self.assertTrue(a.peer_can and b.peer_can)
        req = a.stop()
        self.assertEqual(req, [Out(b'//COMP 0\r', True)])
        self.assertEqual(a.state(), 'ask')
        ans = deliver(req, b)
        self.assertEqual(b.state(), 'off')
        self.assertEqual(deliver(ans, a), [])
        self.assertEqual(a.state(), 'off')

    def test_no_second_switch_while_one_is_under_way(self):
        a, _, _ = pair(FAMILY_SP)
        a.start()
        self.assertEqual(a.start(), [])
        self.assertEqual(a.stop(), [])
        self.assertEqual(a.state(), 'err')

    def test_both_start_at_once(self):
        a, b, _ = pair(FAMILY_SP)
        ra, rb = a.start(), b.start()
        self.assertEqual(deliver(ra, b), [])
        self.assertEqual(deliver(rb, a), [])
        self.assertEqual((a.state(), b.state()), ('on', 'on'))

    def test_timeout(self):
        a, _, clock = pair(FAMILY_SP)
        a.start()
        clock.t += ASK_TIMEOUT - 1
        a.check()
        self.assertEqual(a.state(), 'ask')
        clock.t += 2
        a.check()
        self.assertEqual(a.state(), 'err')
        self.assertFalse(a.tx or a.rx)
        self.assertEqual(len(a.start()), 1)                     # a new try clears the error


class TestTop(unittest.TestCase):

    def test_on_and_off(self):
        a, b, _ = pair(FAMILY_TOP)
        req = a.start()
        self.assertEqual(req, [Out(b'\r#HUF:ON#\r', False)])
        self.assertEqual((a.state(), a.tx, a.rx), ('ask', True, False))     # TOP: TX at once, RX after the answer
        ans = deliver(req, b)
        self.assertEqual(ans, [Out(b'\r#HUF:1#\r', False)])
        self.assertEqual(b.state(), 'on')
        deliver(ans, a)
        self.assertEqual(a.state(), 'on')
        req = a.stop()
        self.assertEqual(req, [Out(b'\r#HUF:OFF#\r', True)])    # still packed
        self.assertEqual(a.state(), 'ask')
        ans = deliver(req, b)
        self.assertEqual(ans, [Out(b'\r#HUF:0#\r', True)])      # answered still packed
        self.assertEqual(b.state(), 'off')
        deliver(ans, a)
        self.assertEqual(a.state(), 'off')

    def test_no_before_disconnect(self):
        a, b, _ = pair(FAMILY_TOP)
        deliver(deliver(a.start(), b), a)
        req = a.stop(before_disconnect=True)
        self.assertEqual(req, [Out(b'\r#HUF:NO#\r', True)])
        self.assertEqual(a.state(), 'off')
        self.assertEqual(deliver(req, b), [])
        self.assertEqual(b.state(), 'off')

    def test_split_over_frames(self):
        _, b, _ = pair(FAMILY_TOP)
        out = []
        for piece in (b'Hallo\r#H', b'UF:', b'ON', b'#', b'\r'):
            out += b.feed(piece)
        self.assertEqual(out, [Out(b'\r#HUF:1#\r', False)])
        self.assertEqual(b.state(), 'on')

    def test_only_whole_lines(self):
        _, b, _ = pair(FAMILY_TOP)
        for text in (b'see #HUF:ON# here\r', b'#HUF:ON#x\r', b'#huf:on#\r', b'x' * 100 + b'#HUF:ON#\r'):
            self.assertEqual(b.feed(text), [], text)
        self.assertEqual(b.state(), 'off')

    def test_one_direction(self):
        a, _, _ = pair(FAMILY_TOP)
        a.set(tx=True, rx=False)
        self.assertEqual(a.state(), 'tx')
        a.set(tx=False, rx=True)
        self.assertEqual(a.state(), 'rx')


class TestWithoutCodec(unittest.TestCase):
    """ fail-closed: no codec, nothing is switched on, no answer that would make the peer pack """

    def test_refused(self):
        for family, req in ((FAMILY_SP, b'//COMP 1\r'), (FAMILY_TOP, b'\r#HUF:ON#\r')):
            a = CompLink(family, codec_ready=False)
            self.assertEqual(a.start(), [], family)
            self.assertEqual(a.feed(req), [], family)
            self.assertFalse(a.tx or a.rx, family)
            self.assertEqual(a.state(), 'err', family)
            self.assertTrue(a.peer_can, family)                 # but we know now that the peer can
            a.set(True, True)
            self.assertFalse(a.tx or a.rx, family)

    def test_unknown_family(self):
        with self.assertRaises(ValueError):
            CompLink('lzw')


class TestFeedLimits(unittest.TestCase):

    def test_long_input_keeps_little(self):
        a = CompLink(FAMILY_SP, True)
        a.feed(b'x' * 100000)
        self.assertLessEqual(len(a._buf), LINE_MAX + 1)
        self.assertEqual(a.feed(b'\r//COMP 1\r'), [Out(b'//COMP 1\r', False)])

    def test_any_bytes(self):
        a = CompLink(FAMILY_TOP, True)
        a.feed(bytes(range(256)) * 20)
        self.assertEqual(a.state(), 'off')


class TestSid(unittest.TestCase):

    def test_families(self):
        self.assertEqual(sid_family('[SP-9.75-C$]'), FAMILY_SP)
        self.assertEqual(sid_family(b'[LinKT-1.2-AC$]'), FAMILY_SP)
        self.assertEqual(sid_family('[TOP-1.70-H$]'), FAMILY_TOP)
        self.assertEqual(sid_family('[FBB-7.00-ABFHM$]'), '')      # FBB: H = hierarchical addresses
        self.assertEqual(sid_family('[OpenBCM-1.07-AB1FHMRX$]'), '')
        self.assertEqual(sid_family('no sid'), '')
        self.assertEqual(sid_family(None), '')

    def test_peer_offers(self):
        a = CompLink(FAMILY_SP)
        a.peer_offers('[TOP-1.70-H$]')
        self.assertFalse(a.peer_can)
        a.peer_offers('[SP-9.75-C$]')
        self.assertTrue(a.peer_can)


class TestSnapshot(unittest.TestCase):

    def test_keys_and_percent(self):
        a = CompLink(FAMILY_SP, True)
        snap = a.snapshot()
        self.assertEqual(set(snap), {'state', 'family', 'peer_can', 'error', 'saved_pct',
                                     'tx_raw', 'tx_comp', 'rx_raw', 'rx_comp'})
        self.assertEqual(snap['saved_pct'], 0)
        a.count(1000, 600, tx=True)
        a.count(1000, 400, tx=False)
        self.assertEqual(a.snapshot()['saved_pct'], 50)
        a.count(-5, -5, tx=True)
        self.assertEqual(a.snapshot()['tx_raw'], 1000)


if __name__ == '__main__':
    unittest.main()
