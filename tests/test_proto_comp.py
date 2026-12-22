"""Protocol tests: online compression SP //COMP and TOP #HUF# (KOORDINATION 22.12., clean-room description
DEV-Koordination/berichte/COMP_REINRAUM.md, codec of DEV-FileTransfer on feature/comp).

Three layers:
- TestOracle: the test vectors of section 5 against the oracle tests/comp_ref.py (written from the description
  only). Always runs: it keeps the oracle honest.
- TestCodec*: the PoPT codec against the vectors and the oracle (round trip, damaged frames, padding, PACLEN).
  Skipped until the codec exists; the adapter _codec() names the expected entry points.
- TestHandshake*: ax25.ax25_comp.comp_link.CompLink on two simulated stations whose links pack and unpack with
  the oracle; also both sides switching at the same moment. Skipped without comp_link.
Calls MD<n>xxx.
"""
import importlib
import unittest

from tests import comp_ref as ref
from tests.proto_helpers import rng, mutate, FUZZ_CASES

L255 = (b'abcdefghijklmnopqrstuvwxyz ' * 10)[:254] + b'\r'
T300 = (b'73 de MD1ABC, Test der Framegrenze. ' * 9)[:299] + b'\r'
H = bytes.fromhex
S13 = H('FE A0 D3 39 03 5F CC 74 7E 96 C8 B4 43 E9 72 5D 0F BD 47 DF 98 FF 50 69 9C 81 AF E6 3A 3F 4B 64 5A 21 F4 B9 '
        '2E 87 DE A3 EF CC 7F A8 34 CE 40 D7 F3 1D 1F A5 B2 2D 10 FA 5C 97 43 EF 51 F7 E6 3F D4 1A 67 20 6B F9 8E 8F '
        'D2 D9 16 88 7D 2E 4B A1 F7 A8 FB F3 1F EA 0D 33 90 35 FC C7 47 E9 6C 8B 44 3E 97 25 D0 FB D4 7D F9 8F F5 06 '
        '99 C8 1A FE 63 A3 F4 B6 45 A2 1F 4B 92 E8 7D EA 3E FC C7 FA 83 4C E4 0D 7F 31 D1 FA 5B 22 D1 0F A5 C9 74 3E '
        'F5 1F 7E 63 FD 41 A6 72 06 BF 98 E8 FD 2D 91 68 87 D2 E4 BA 1F 7A 8F BF 31 FE A0 D3 39 03 5F CC 74 7E 96 C8 '
        'B4 43 E9 72 5D 0F BD 47 DF 98 FF 50 69 9C 81 AF E6 3A 3F 7D 00')
S15A = H('FE AA 4F 33 96 35 FF D8 E3 C9 C2 71 B5 2E E7 2E 6B CE 52 C5 5F 14 3F 57 6A A4 F3 39 63 5F FD 8E 3C 9C 27 1B '
         '52 EE 72 E6 BC E5 2C 55 F1 43 F5 76 AA 4F 33 96 35 FF D8 E3 C9 C2 71 B5 2E E7 2E 6B CE 52 C5 5F 14 3F 57 6A '
         'A4 F3 39 63 5F FD 8E 3C 9C 27 1B 52 EE 72 E6 BC E5 2C 55 F1 43 F5 76 AA 4F 33 96 35 FF D8 E3 C9 C2 71 B5 2E '
         'E7 2E 6B CE 52 C5 5F 14 3F 57 6A A4 F3 39 63 5F FD 8E 3C 9C 27 1B 52 EE 72 E6 BC E5 2C 55 F1 43 F5 76 AA 4F '
         '33 96 35 FF D8 E3 C9 C2 71 B5 2E E7 2E 6B CE 52 C5 5F 14 3F 57 6A A4 F3 00')
S15B = H('2C 72 C6 BF FB 1C 79 38 4E 36 A5 DC E5 CD 79 CA 58 AB E2 87 EA ED 54 9E 67 2C 6B FF B1 C7 9E 80')

# 5.1 SP encoder: (name, plain text, frame; None = no frame)
SP_VECTORS = [
    ('S1', b'', None),
    ('S2', b'e', H('FF 65')),
    ('S3', b'ee', H('FF 65 65')),
    ('S4', b'eee', H('FF 65 65 65')),
    ('S5', b'eeee', H('03 49 20')),
    ('S6', b'\r', H('FF 0D')),
    ('S7', b'Hallo MD1ABC\r', H('0C 01 A1 4B 6E 35 FF D8 E3 C9 DE 80')),
    ('S8', b'73 de MD1ABC 145.300\r', H('14 AA 4F 33 96 35 FF D8 E3 C9 DB DA F6 F9 BA 78 44 8F A0')),
    ('S9', b'Gr\x81\xe1e \x84\x94\x81\r', H('FF 47 72 81 E1 65 20 84 94 81 0D')),
    ('S10', b'Gr\xfc\xdfe \xe4\xf6\xfc\r', H('FF 47 72 FC DF 65 20 E4 F6 FC 0D')),
    ('S11', b'ok\r\n', H('FF 6F 6B 0D 0A')),
    ('S12', b'\0\0\0\0', H('FF 00 00 00 00')),
    ('S13', L255, S13),
    ('S14', b'\0' * 255, b'\xff' + b'\0' * 255),
    ('S15a', T300[:255], S15A),
    ('S15b', T300[255:], S15B),
]
# 5.1 SP decoder errors: frame -> text, None = invalid (taken unchanged)
SP_DECODE = [
    ('SD1', H('03 49 20'), b'eeee'),
    ('SD2', H('03 49 21'), None),
    ('SD3', H('03 49 20 00'), None),
    ('SD4', H('04 49 20'), None),
    ('SD5', H('02 49 20'), None),
    ('SD6', H('03'), None),
    ('SD7', H('FF'), None),
    ('SD8', H('FF 41'), b'A'),
]
# 5.2 TOP encoder per unit
TOP_VECTORS = [
    ('T1', b'', H('9F E4 00')),
    ('T2', b'e', H('9F E4 01 65')),
    ('T3', b'ee', H('9F E4 02 65 65')),
    ('T4', b'eee', H('49 55 62')),
    ('T5', b'eeee', H('49 2A AC 40')),
    ('T6', b'\r', H('9F E4 01 0D')),
    ('T7', b'Hallo MD1ABC\r', H('01 A1 4B 6E 35 FF D8 E3 C9 DE AA B1 00')),
    ('T8', b'73 de MD1ABC 145.300\r', H('AA 4F 33 96 35 FF D8 E3 C9 DB DA F6 F9 BA 78 44 8F AA AC 40')),
    ('T9', b'Gr\x81\xe1e \x84\x94\x81\r', H('9F E4 0A 47 72 81 E1 65 20 84 94 81 0D')),
    ('T10', b'Gr\xfc\xdfe \xe4\xf6\xfc\r', H('9F E4 0A 47 72 FC DF 65 20 E4 F6 FC 0D')),
    ('T11', b'ok\r\n', H('9F E4 04 6F 6B 0D 0A')),
    ('T12', b'\0\0\0\0', H('9F E4 04 00 00 00 00')),
    ('T13', L255, S13[1:-2] + H('7D 55 62')),
    ('T14', b'\0' * 255, H('9F E4 FF') + b'\0' * 255),
    ('T15a', T300[:255], S15A[1:-2] + H('F3 55 62')),
    ('T15b', T300[255:], H('72 C6 BF FB 1C 79 38 4E 36 A5 DC E5 CD 79 CA 58 AB E2 87 EA ED 54 9E 67 2C 6B FF B1 C7 9E '
                           'AA B1 00')),
]
# 5.2 TOP decoder with state: frames -> output per frame
TOP_DECODE = [
    ('TD1', [H('49 55 62 9F E4 01 65')], [b'eeee']),
    ('TD2', [H('01 A1 4B 6E 35'), H('FF D8 E3 C9 DE AA B1 00')], [b'Hallo M', b'D1ABC\r']),
    ('TD3', [H('9F E4 02'), H('84 94')], [b'', b'\x84\x94']),
    ('TD4', [H('AA C4')], [b'']),
]


class TestOracle(unittest.TestCase):
    """ the description's vectors against the oracle (and the table's own properties) """

    def test_table(self):
        self.assertEqual(len(ref.CODES), 258)
        self.assertEqual(sum(2 ** (16 - n) for _v, n in ref.CODES), 2 ** 16)       # Kraft sum 1
        self.assertTrue(all(3 <= n <= 15 for _v, n in ref.CODES))
        self.assertEqual(ref.CODES[ord('e')], (0b010, 3))
        self.assertEqual(ref._bits([ref.END]), H('AA C4'))
        self.assertEqual(ref._bits([ref.RAW]), H('9F E4'))

    def test_vectors(self):
        self.assertEqual((len(L255), len(T300)), (255, 300))
        self.assertEqual(T300[255:], b'de MD1ABC, Test der Framegrenze. 73 de MD1AB\r')
        for name, text, frame in SP_VECTORS:
            self.assertEqual(ref.sp_pack(text), frame or b'', name)
            if frame:
                self.assertEqual(ref.sp_unpack(frame), text, name)
        for name, frame, text in SP_DECODE:
            self.assertEqual(ref.sp_unpack(frame), text, name)
        for name, text, unit in TOP_VECTORS:
            self.assertEqual(ref.top_pack(text), unit, name)
            self.assertEqual(ref.TopDecoder().feed(unit), text, name)
        for name, frames, outs in TOP_DECODE:
            dec = ref.TopDecoder()
            self.assertEqual([dec.feed(f) for f in frames], outs, name)


# ---------------------------------------------------------------------------------------------- codec adapter
def _codec():
    """ the PoPT codec as (sp_pack, sp_unpack, top_pack, top_decoder_factory), None if it is not there.
        Expected names (COMP_ANALYSE.md: module huff_comp, pack/unpack per frame); adjust when the codec lands. """
    for mod_name in ('ax25.ax25_comp.huff_comp', 'fnc.huff_comp', 'ax25.ax25_comp.comp_codec'):
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        names = ('sp_pack', 'sp_unpack', 'top_pack', 'TopDecoder')
        if all(hasattr(mod, n) for n in names):
            return tuple(getattr(mod, n) for n in names)
    return None


CODEC = _codec()


@unittest.skipIf(CODEC is None, 'no COMP codec yet (feature/comp, DEV-FileTransfer)')
class TestCodecVectors(unittest.TestCase):

    def test_sp(self):
        sp_pack, sp_unpack = CODEC[0], CODEC[1]
        for name, text, frame in SP_VECTORS:
            if text:
                self.assertEqual(sp_pack(text), frame, name)
        for name, frame, text in SP_DECODE:
            self.assertEqual(sp_unpack(frame), text, name)

    def test_top(self):
        top_pack, dec = CODEC[2], CODEC[3]
        for name, text, unit in TOP_VECTORS:
            if name != 'T14':           # 258 bytes: PoPT may refuse it (PACLEN - 3, 3.5)
                self.assertEqual(top_pack(text), unit, name)
        for name, frames, outs in TOP_DECODE:
            d = dec()
            self.assertEqual([d.feed(f) for f in frames], outs, name)


@unittest.skipIf(CODEC is None, 'no COMP codec yet (feature/comp, DEV-FileTransfer)')
class TestCodecHard(unittest.TestCase):

    def test_round_trip_fuzz(self):
        r = rng('comp-rt')
        sp_pack, sp_unpack, top_pack, dec = CODEC
        for _ in range(FUZZ_CASES * 5):
            n = r.choice((1, 2, 3, 4, 5, 254, 255, r.randint(1, 255)))
            src = r.choice((b'abcdefgh ernst\r', bytes(range(256)), b'\0\xff'))
            text = bytes(r.choice(src) for _ in range(n))
            frame = sp_pack(text)
            self.assertEqual(frame, ref.sp_pack(text))
            self.assertLessEqual(len(frame), 256)
            self.assertEqual(sp_unpack(frame), text)
            unit = top_pack(text)
            self.assertEqual(unit, ref.top_pack(text))
            self.assertEqual(dec().feed(unit), text)

    def test_sp_damaged_frames_like_oracle(self):
        """ damaged, cut, length byte 0, padding bits != 0, extra bytes: same verdict as the oracle """
        r = rng('comp-sp-bad')
        sp_unpack = CODEC[1]
        for _ in range(FUZZ_CASES * 10):
            frame = ref.sp_pack(bytes(r.choice(b'etaoin shrdlu\r') for _ in range(r.randint(4, 255))))
            kind = r.randrange(5)
            if kind == 0:
                frame = mutate(r, frame)
            elif kind == 1:
                frame = frame[:r.randrange(len(frame) + 1)]
            elif kind == 2:
                frame = b'\x00' + frame[1:]
            elif kind == 3:
                frame = frame[:-1] + bytes([frame[-1] | 1])
            else:
                frame += bytes([r.randrange(256)])
            self.assertEqual(sp_unpack(frame), ref.sp_unpack(frame), frame.hex())

    def test_top_stream_split_anywhere(self):
        """ the same units, cut into frames at any byte: the same text (3.6, TOP lines over frames) """
        r = rng('comp-top-split')
        top_pack, dec = CODEC[2], CODEC[3]
        for _ in range(FUZZ_CASES):
            texts = [bytes(r.choice(bytes(range(256)) if r.random() < .2 else b'hello MD2ABC\r')
                           for _ in range(r.randint(1, 120))) for _ in range(r.randint(1, 5))]
            stream = b''.join(top_pack(t) for t in texts)
            cuts = sorted(r.sample(range(len(stream) + 1), min(len(stream), r.randint(0, 6))))
            d = dec()
            out = b''.join(d.feed(stream[a:b]) for a, b in zip([0] + cuts, cuts + [len(stream)]))
            self.assertEqual(out, b''.join(texts))

    def test_top_length_byte_zero(self):
        """ RAW with length 0: no raw bytes, the next unit is read again (recommendation 3.6, not LinKT's 256) """
        d = CODEC[3]()
        self.assertEqual(d.feed(H('9F E4 00') + H('49 55 62')), b'eee')

    def test_top_garbage_never_raises(self):
        r = rng('comp-top-bad')
        d = CODEC[3]()
        for _ in range(FUZZ_CASES * 10):
            out = d.feed(bytes(r.randrange(256) for _ in range(r.randint(0, 300))))
            self.assertIsInstance(out, (bytes, bytearray))

    def test_paclen_limits(self):
        """ SP: text per frame at most min(PACLEN - 1, 255); TOP: at most PACLEN - 3; the frame then fits """
        sp_pack, top_pack = CODEC[0], CODEC[2]
        for paclen in (32, 64, 128, 255, 256):
            sp_n, top_n = min(paclen - 1, 255), min(paclen - 3, 255)
            self.assertLessEqual(len(sp_pack(bytes(range(sp_n)))), paclen)
            self.assertLessEqual(len(top_pack(bytes(range(256))[:top_n])), paclen)


# ---------------------------------------------------------------------------------------------- handshake
try:
    from ax25.ax25_comp.comp_link import CompLink, FAMILY_SP, FAMILY_TOP
except ImportError:
    CompLink = None


class Station:
    """ one side: CompLink + a link that packs/unpacks with the oracle (SP per frame, TOP stream) """

    def __init__(self, family, name):
        self.name = name
        self.c = CompLink(family, codec_ready=True, clock=lambda: 0.0)
        self.family = family
        self.dec = ref.TopDecoder()
        self.got = b''                  # user text that arrived

    def frames(self, outs):
        """ Out list -> frames on air """
        res = []
        for out in outs:
            if out.packed:
                res.append(ref.sp_pack(out.text) if self.family == FAMILY_SP else ref.top_pack(out.text))
            else:
                res.append(out.text)
        return res

    def user(self, text):
        return self.frames([type('O', (), {'text': text, 'packed': self.c.tx})()])

    def rx(self, frame):
        """ a frame from the peer -> answer frames """
        if self.c.rx:
            if self.family == FAMILY_SP:
                text = ref.sp_unpack(frame)
                text = frame if text is None else text
            else:
                text = self.dec.feed(frame)
        else:
            text = frame
        self.got += text
        return self.frames(self.c.feed(text))


def _run(a, b, a_frames=(), b_frames=()):
    """ deliver frames both ways until quiet; frames cross on the air (both lists go out before any reply) """
    to_b, to_a = list(a_frames), list(b_frames)
    for _ in range(20):
        if not to_a and not to_b:
            return
        nb, na = [], []
        for f in to_b:
            na += b.rx(f)
        for f in to_a:
            nb += a.rx(f)
        to_b, to_a = nb, na


@unittest.skipIf(CompLink is None, 'no comp_link (feature/comp)')
class TestHandshakeTop(unittest.TestCase):

    def test_on_text_off(self):
        a, b = Station(FAMILY_TOP, 'A'), Station(FAMILY_TOP, 'B')
        _run(a, b, a.frames(a.c.start()))
        self.assertEqual((a.c.state(), b.c.state()), ('on', 'on'))
        _run(a, b, a.user(b'Hallo MD2ABC\r'), b.user(b'73 MD1ABC\r'))
        self.assertTrue(b.got.endswith(b'Hallo MD2ABC\r'))
        self.assertTrue(a.got.endswith(b'73 MD1ABC\r'))
        _run(a, b, a.frames(a.c.stop()))
        self.assertEqual((a.c.state(), b.c.state()), ('off', 'off'))
        _run(a, b, a.user(b'plain\r'))
        self.assertTrue(b.got.endswith(b'plain\r'))

    @unittest.expectedFailure   # TESTWACHE 22.12. (COMP-H1): both send #HUF:ON# at once -> garbled text
    def test_both_switch_on_at_once(self):
        """ the plain '#HUF:1#' of each side arrives after its RX was already switched on by the peer's ON """
        a, b = Station(FAMILY_TOP, 'A'), Station(FAMILY_TOP, 'B')
        _run(a, b, a.frames(a.c.start()), b.frames(b.c.start()))
        a.got = b.got = b''
        _run(a, b, a.user(b'Hallo MD2ABC\r'), b.user(b'73 MD1ABC\r'))
        self.assertEqual((a.c.state(), b.c.state()), ('on', 'on'))
        self.assertEqual((b.got, a.got), (b'Hallo MD2ABC\r', b'73 MD1ABC\r'))


@unittest.skipIf(CompLink is None, 'no comp_link (feature/comp)')
class TestHandshakeSp(unittest.TestCase):

    def test_on_text_off_between_popt(self):
        a, b = Station(FAMILY_SP, 'A'), Station(FAMILY_SP, 'B')
        _run(a, b, a.frames(a.c.start()))
        self.assertEqual((a.c.state(), b.c.state()), ('on', 'on'))
        a.got = b.got = b''
        _run(a, b, a.user(b'Hallo MD2ABC\r'), b.user(b'73 MD1ABC\r'))
        self.assertEqual((b.got, a.got), (b'Hallo MD2ABC\r', b'73 MD1ABC\r'))
        _run(a, b, a.frames(a.c.stop()))
        self.assertEqual((a.c.state(), b.c.state()), ('off', 'off'))

    def test_both_switch_on_at_once(self):
        a, b = Station(FAMILY_SP, 'A'), Station(FAMILY_SP, 'B')
        _run(a, b, a.frames(a.c.start()), b.frames(b.c.start()))
        a.got = b.got = b''
        _run(a, b, a.user(b'Hallo MD2ABC\r'), b.user(b'73 MD1ABC\r'))
        self.assertEqual((a.c.state(), b.c.state()), ('on', 'on'))
        self.assertEqual((b.got, a.got), (b'Hallo MD2ABC\r', b'73 MD1ABC\r'))

    @unittest.expectedFailure   # TESTWACHE 22.12. (COMP-H2): 2.1 - the sender switches on at once, LinKT never answers
    def test_on_against_a_peer_that_does_not_answer(self):
        """ the peer (LinKT) switches on when it gets '//COMP 1' and sends no answer; our text must be packed """
        a = Station(FAMILY_SP, 'A')
        a.c.start()
        self.assertEqual(a.c.state(), 'on')

    @unittest.expectedFailure   # TESTWACHE 22.12. (COMP-H3): 2.1 - case, blanks and ON/OFF words of the peer
    def test_command_forms_of_the_peer(self):
        for line in (b'//comp 1\r', b'//Comp   1\r', b'//COMP ON\r'):
            b = Station(FAMILY_SP, 'B')
            b.rx(line)
            self.assertEqual(b.c.state(), 'on', line)


class TestMonitorPerFrame(unittest.TestCase):
    """ section 4: SP frames decode one by one with the strict check; plain text frames seldom pass it """

    def test_plain_frames_are_seldom_taken_for_sp(self):
        r = rng('comp-mon')
        hits = 0
        words = (b'Hallo', b'MD1ABC', b'de', b'73', b'Test', b'\r', b' ', b'the', b'BBS>')
        for _ in range(2000):
            text = b' '.join(r.choice(words) for _ in range(r.randint(1, 30)))[:255]
            if text[:1] != b'\xff' and ref.sp_unpack(text) is not None:
                hits += 1
        self.assertLess(hits, 20)

    def test_top_per_direction(self):
        """ two directions interleaved on the monitor: one decoder per direction gives both texts """
        a_units = [ref.top_pack(t) for t in (b'Hallo MD2ABC\r', b'\x84\x94 raw\r', b'73\r')]
        b_units = [ref.top_pack(t) for t in (b'ok\r', b'MD1ABC de MD2ABC\r')]
        da, db = ref.TopDecoder(), ref.TopDecoder()
        out_a = out_b = b''
        for ua, ub in zip(a_units, b_units + [b'']):
            out_a += da.feed(ua)
            out_b += db.feed(ub)
        self.assertEqual(out_a, b'Hallo MD2ABC\r\x84\x94 raw\r73\r')
        self.assertEqual(out_b, b'ok\rMD1ABC de MD2ABC\r')


if __name__ == '__main__':
    unittest.main()
