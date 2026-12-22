"""Charset at the edge to local users (interop with TNN conversd, which passes bytes through).
Found in the R42 interop run against TNN TEST03: UTF-8 umlauts of a TNN user reached PoPT users
as latin-1 mojibake, UTF-8 typed at a CP437 station reached TNN as '?'. Host links stay
latin-1 and byte-transparent. Callsigns and host names are invented (MD<n>xxx)."""
import unittest

from converse import charset
from test_converse_hosts import Clock, Net, engine

UML = 'äöüß'


class RawUser:
    def __init__(self, eng, call, encoding, channel=0):
        self.eng = eng
        self.encoding = encoding
        self.sent = []
        assert eng.login(self, call, self.sent.append, encoding=encoding, channel=channel)

    def send(self, raw: bytes):
        return self.eng.on_line(self, raw)

    def out(self) -> bytes:
        data = b''.join(self.sent)
        self.sent.clear()
        return data


PREFIX = '/\xff\x80'


class EncNet(Net):
    """ Net whose link a -> b carries the text of side a as UTF-8 bytes. A TNN host passes the
    bytes of its users through, so this stands for TNN users typing UTF-8. The protocol prefix
    stays as it is. """

    def link_utf8(self, a, b):
        id_a, id_b = f"to-{b.hostname}", f"from-{a.hostname}"

        def sink_a(data, src=a):
            data = data.decode('latin-1').encode('utf-8').replace(PREFIX.encode('utf-8'), PREFIX.encode('latin-1'))
            self.wire.append((src.hostname, data))
            self.q.append((b, id_b, data))

        def sink_b(data, src=b):
            self.wire.append((src.hostname, data))
            self.q.append((a, id_a, data))

        self.assert_true(b.link_open(id_b, sink_b, None, peer=a.hostname, outgoing=False))
        self.assert_true(a.link_open(id_a, sink_a, None, peer=b.hostname, outgoing=True))
        self.pump()


class TestHelpers(unittest.TestCase):

    def test_decode_input(self):
        self.assertEqual(charset.decode_input(UML.encode('utf-8'), 'cp437'), UML)
        self.assertEqual(charset.decode_input(UML.encode('cp437'), 'cp437'), UML)
        self.assertEqual(charset.decode_input(UML.encode('latin-1'), 'UTF-8'), UML)
        self.assertEqual(charset.decode_input(b'plain', 'cp437'), 'plain')
        self.assertEqual(charset.decode_input(b'\xe4', 'no-such-codec'), 'ä')

    def test_repair_output(self):
        mojibake = UML.encode('utf-8').decode('latin-1')
        self.assertEqual(charset.repair_output(f'<a>: {mojibake}\r<b>: {UML}\r'), f'<a>: {UML}\r<b>: {UML}\r')
        self.assertEqual(charset.repair_output('€ ä'), '€ ä')           # real unicode stays
        self.assertEqual(charset.repair_output('ascii\r'), 'ascii\r')


class TestThroughLinks(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.net = EncNet()
        self.tnn = engine('md9tnn', self.clock)
        self.pop = engine('md1pop', self.clock)
        self.far = engine('md2far', self.clock)
        self.net.link_utf8(self.tnn, self.pop)            # TNN side: users type UTF-8
        self.net.link(self.pop, self.far)
        self.t = RawUser(self.tnn, 'MD9AAA', 'latin-1')
        self.p437 = RawUser(self.pop, 'MD1BBB', 'cp437')
        self.p8 = RawUser(self.pop, 'MD1CCC', 'UTF-8')
        self.f = RawUser(self.far, 'MD2DDD', 'latin-1')   # channel 0 must have a user behind the link
        self.net.pump()
        for u in (self.t, self.p437, self.p8, self.f):
            u.out()
        self.net.wire.clear()

    def test_utf8_from_tnn_reaches_local_users_in_their_charset(self):
        self.t.send(f'tnn {UML}'.encode('latin-1'))
        self.net.pump()
        self.assertIn(f'tnn {UML}'.encode('cp437'), self.p437.out())
        self.assertIn(f'tnn {UML}'.encode('utf-8'), self.p8.out())

    def test_transit_stays_byte_transparent(self):
        self.t.send(f'tnn {UML}'.encode('latin-1'))
        self.net.pump()
        from_pop = b''.join(d for h, d in self.net.wire if h == 'md1pop')
        self.assertIn(f'tnn {UML}'.encode('utf-8'), from_pop)

    def test_utf8_typed_at_cp437_station_goes_out_as_text(self):
        self.p437.send(f'popt {UML}'.encode('utf-8'))
        self.net.pump()
        from_pop = b''.join(d for h, d in self.net.wire if h == 'md1pop')
        self.assertIn(f'popt {UML}'.encode('latin-1'), from_pop)
        self.assertNotIn(b'?', from_pop.split(b'popt ', 1)[1][:4])
        self.assertIn(f'popt {UML}'.encode('utf-8'), self.p8.out())


if __name__ == '__main__':
    unittest.main()
