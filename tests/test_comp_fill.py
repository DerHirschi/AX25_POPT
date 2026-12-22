"""
COMP-FILL (DEV-Koordination after the sketch berichte/COMP_FUELLEN_SKIZZE.md, PLAN-PROTOKOLL>FILETRANSFER-5):
one whole unit per frame with as many plain bytes (up to 255) as fit packed in PACLEN, the rest carried as plain
text. Checked against the test oracle of DEV-Testwache (tests/comp_ref.py, written from the clean-room text).
Call signs MD<n>xxx, no data/, no ports.
"""
import random
import unittest

from ax25.ax25_comp import huff_comp
from ax25.ax25_comp.conn_comp import ConnComp, FILL_MAX

try:
    from tests import comp_ref
    from tests.test_conn_comp import Station, run
except ImportError:         # discover with tests/ as top level
    import comp_ref
    from test_conn_comp import Station, run

_rnd = random.Random(2212)
_WORDS = ('der die das und ist nicht ein eine mit von zu auf fuer Station Rufzeichen Packet Radio Mailbox '
          'Nachricht heute morgen Wetter Funk Antenne 73 de MD1AAA MD2BBB QRV Digipeater Knoten').split()
PACKET = b''.join((' '.join(_rnd.choice(_WORDS) for _ in range(_rnd.randint(4, 12))) + '\r').encode()
                  for _ in range(120))
RANDOM = bytes(_rnd.getrandbits(8) for _ in range(3000))
MIXED = PACKET[:1500] + RANDOM[:600] + PACKET[1500:2500]


def split(family, data, paclen):
    """ the info fields fill_frame makes of data """
    out = []
    while data:
        frame, n = huff_comp.fill_frame(family, data, paclen)
        assert n > 0
        out.append((frame, n))
        data = data[n:]
    return out


class TestCodec(unittest.TestCase):
    """ SOLL 3: whole info field <= PACLEN, lossless after the oracle, one whole unit per frame """

    def test_every_paclen(self):
        for family, low in (('sp', huff_comp.SP_PACLEN_MIN), ('top', huff_comp.TOP_PACLEN_MIN)):
            for paclen in range(low, 257):
                for name, data in (('packet', PACKET[:700]), ('random', RANDOM[:500]), ('mixed', MIXED[:900])):
                    with self.subTest(family=family, paclen=paclen, text=name):
                        got = b''
                        for frame, n in split(family, data, paclen):
                            self.assertLessEqual(len(frame), paclen)
                            self.assertLessEqual(n, FILL_MAX)
                            if family == 'sp':
                                text = comp_ref.sp_unpack(frame)
                            else:
                                text = comp_ref.TopDecoder().feed(frame)    # a fresh decoder: a whole unit
                            self.assertEqual(text, data[len(got):len(got) + n])
                            got += text
                        self.assertEqual(got, data)

    def test_fills_more_than_before(self):
        for family, old in (('sp', 127), ('top', 125)):
            frames = split(family, PACKET, 128)
            self.assertLess(len(frames), len(PACKET) / old * 0.75, family)
            self.assertTrue(all(n > old for _f, n in frames[:-1]), family)

    def test_raw_takes_what_fits_raw(self):
        """ 8 bit data: the raw form as before, PACLEN-1 (SP) / PACLEN-3 (TOP) bytes, not fewer """
        data = bytes(range(128, 256)) * 3
        self.assertEqual(huff_comp.fill_frame('sp', data, 128)[1], 127)
        self.assertEqual(huff_comp.fill_frame('top', data, 128)[1], 125)
        self.assertEqual(huff_comp.fill_frame('sp', data, 256)[1], 255)
        self.assertEqual(huff_comp.fill_frame('top', data, 255)[1], 252)


def on(family='sp'):
    """ two stations with compression on both ways """
    a, b = Station(family), Station(family)
    a.comp.start()
    run(a, b)
    b.text = b''
    return a, b


class TestCarry(unittest.TestCase):

    def test_short_line_goes_at_once(self):
        """ SOLL 2: what is there goes now, the frame is not held back for more text """
        for family in ('sp', 'top'):
            a, b = on(family)
            a.send(b'73\r')
            frame = a.comp.payload(128, a._read)
            self.assertTrue(frame, family)
            self.assertFalse(a.comp.tx_waiting(), family)
            b.text += b.comp.rx(frame)
            self.assertEqual(b.text, b'73\r', family)

    def test_fewer_frames_whole_text(self):
        for family in ('sp', 'top'):
            a, b = on(family)
            a.send(PACKET)
            air = run(a, b)
            self.assertEqual(b.text, PACKET, family)
            self.assertLess(len(air), len(PACKET) / 125 * 0.75, family)

    def test_carry_counts_as_waiting(self):
        a, b = on()
        a.send(PACKET[:250])
        a.comp.payload(128, a._read)
        self.assertTrue(a.comp._carry)
        self.assertFalse(a.tx_buf)                      # read into the carry
        self.assertTrue(a.comp.tx_waiting())
        self.assertEqual(a.comp.pending_bytes(), len(a.comp._carry))
        a.comp.clear()
        self.assertFalse(a.comp.tx_waiting())

    def test_no_carry_while_the_request_runs(self):
        """ SOLL 1: TOP asks, the text waits (also past ASK_TIMEOUT); the user gives up: the packed #HUF:NO#,
            then the text plain and whole, no carry is left """
        now = [0.0]
        a = Station('top')
        a.comp = ConnComp(notice=a.notes.append, family_default='top', clock=lambda: now[0])
        a.comp.start()
        a.send(PACKET[:400])
        self.assertEqual(a.frames(128), [b'\r#HUF:ON#\r'])
        now[0] = 61.0
        self.assertEqual(a.frames(128), [])
        a.comp.stop()
        frames = a.frames(128)
        self.assertEqual(huff_comp.TopDecoder().feed(frames[0]), b"\r#HUF:NO#\r")
        frames = frames[1:]
        self.assertEqual(b''.join(frames), PACKET[:400])
        self.assertTrue(all(len(f) <= 128 for f in frames))
        self.assertFalse(a.comp._carry)

    def _off(self, family, off, **kw):
        """ (b): the carry packed in its own frames, then the off line alone, then the rest of the buffer plain """
        a, b = on(family)
        a.send(PACKET[:900])
        b.text += b.comp.rx(a.comp.payload(128, a._read))
        carry, rest = bytes(a.comp._carry), bytes(a.tx_buf)
        self.assertTrue(carry and rest, family)
        a.comp.stop(**kw)
        frames = a.frames(128)
        got = [b.comp.rx(f) for f in frames]
        k = got.index(off)                              # alone in its frame (LineScanner of the peer)
        self.assertEqual(b''.join(got[:k]), carry, family)
        self.assertTrue(all(f != g for f, g in zip(frames[:k], got[:k])), family)     # packed on air
        self.assertEqual(b''.join(frames[k + 1:]), rest, family)                       # plain after it
        self.assertEqual(b''.join(got[k + 1:]), rest, family)
        self.assertEqual(b.comp.snapshot()['state'], 'off', family)
        self.assertFalse(a.comp._carry)

    def test_own_off_sends_the_carry_packed_first(self):
        self._off('sp', b'\r//COMP 0\r')             # the carry ends inside a line: a CR first
        self._off('top', b'\r#HUF:OFF#\r')

    def test_disconnect_sends_the_carry_first(self):
        self._off('top', b'\r#HUF:NO#\r', before_disconnect=True)
        self._off('sp', b'\r//COMP 0\r', before_disconnect=True)

    def test_peer_switches_our_tx_off(self):
        """ SOLL 1: the peer ends our packed TX, the carry goes plain (its RX is off), nothing is lost """
        a, b = on('sp')
        a.send(PACKET[:900])
        b.text += b.comp.rx(a.comp.payload(128, a._read))
        self.assertTrue(a.comp._carry)
        b.comp.stop()
        for f in b.frames(128):
            a.comp.rx(f)
        self.assertFalse(a.comp.links['sp'].tx)
        frames = a.frames(128)
        self.assertEqual(b.text + b''.join(b.comp.rx(f) for f in frames), PACKET[:900])
        self.assertEqual(b''.join(frames), PACKET[len(b.text):900])     # plain on air
        self.assertFalse(a.comp._carry)


class TestSpLineStart(unittest.TestCase):
    """ found with COMP-FILL, older than it: the peer joins lines over frames (COMP_REINRAUM.md 2.8); //COMP 0/1 right
        after a frame that ended inside a line was the end of that line and not seen """

    def test_on_after_half_a_line(self):
        a, b = Station(), Station()
        a.send(b'Hallo MD2BBB, ich schalte gleich')
        run(a, b)
        a.comp.start()
        a.send(b' ein.\r')
        run(a, b)
        self.assertEqual(b.comp.snapshot()['state'], 'on')
        self.assertEqual(b.text, b'Hallo MD2BBB, ich schalte gleich\r//COMP 1\r ein.\r')

    def test_off_after_half_a_line(self):
        a, b = on('sp')
        a.send(b'73 und tsch')
        run(a, b)
        a.comp.stop()
        a.send(b'uess\r')
        run(a, b)
        self.assertEqual(b.comp.snapshot()['state'], 'off')
        self.assertEqual(b.text, b'73 und tsch\r//COMP 0\ruess\r')

    def test_no_cr_after_a_whole_line(self):
        a, b = on('sp')
        a.send(b'73\r')
        run(a, b)
        a.comp.stop()
        self.assertEqual([b.comp.rx(f) for f in a.frames(128)], [b'//COMP 0\r'])


if __name__ == '__main__':
    unittest.main()
