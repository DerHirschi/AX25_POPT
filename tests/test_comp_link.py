""" ax25_comp.comp_link: switching of the online compression (SP //COMP, TOP #HUF#) with the codec """
import unittest

from ax25.ax25_comp import huff_comp
from ax25.ax25_comp.comp_link import (CompLink, Out, SpMonitor, TopMonitor, limit_paclen, monitor_sp, sid_family,
                                      FAMILY_SP, FAMILY_TOP, ASK_TIMEOUT, LINE_MAX, STRAY_WINDOW)

PACLEN = 128


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


_SID = {FAMILY_SP: b'[PoPT-1.0-C$]', FAMILY_TOP: b'[TOP-2.1-H$]'}


def pair(family, allow=True):
    """ two stations that know of each other's COMP (SID) """
    clock = Clock()
    a, b = CompLink(family, allow_peer=allow, clock=clock), CompLink(family, allow_peer=allow, clock=clock)
    a.peer_offers(_SID[family])
    b.peer_offers(_SID[family])
    return a, b, clock


def wire(sender, out_or_data, packed=None):
    """ info fields as they go on air for an Out, or for text sent with the sender's current TX state """
    if isinstance(out_or_data, Out):
        data, packed = out_or_data
    else:
        data, packed = out_or_data, sender.tx
    if packed:
        return sender.pack(data, PACLEN)
    return [data[i:i + PACLEN] for i in range(0, len(data), PACLEN)]


def deliver(sender, outs, to):
    """ the lines of sender arrive at to; returns (text seen by to, its answers) """
    text, answers = b'', []
    for out in outs:
        for frame in wire(sender, out):
            got, ans = to.receive(frame)
            text += got
            answers += ans
    return text, answers


def talk(sender, data, to):
    return deliver(sender, [data], to)[0]


class TestSp(unittest.TestCase):

    def test_on_text_off(self):
        a, b, _ = pair(FAMILY_SP)
        req = a.start()
        self.assertEqual(req, [Out(b'//COMP 1\r', False)])
        self.assertEqual(a.state(), 'on')                       # at once, no answer expected
        self.assertEqual(deliver(a, req, b), (b'//COMP 1\r', []))
        self.assertEqual(b.state(), 'on')
        self.assertTrue(b.peer_can)
        text = b'Hallo MD1ABC, das ist ein Test der Kompression.\r' * 5
        self.assertEqual(talk(a, text, b), text)
        self.assertEqual(talk(b, text, a), text)
        self.assertLess(a.tx_comp, a.tx_raw)
        req = a.stop()
        self.assertEqual(req, [Out(b'//COMP 0\r', True)])       # still packed
        self.assertEqual(a.state(), 'off')
        self.assertEqual(deliver(a, req, b), (b'//COMP 0\r', []))
        self.assertEqual(b.state(), 'off')
        self.assertEqual(talk(a, b'plain\r', b), b'plain\r')

    def test_second_on_does_nothing(self):
        a, b, _ = pair(FAMILY_SP)
        deliver(a, a.start(), b)
        self.assertEqual(a.start(), [])
        self.assertEqual(b.feed(b'//COMP 1\r'), [])
        self.assertEqual(b.state(), 'on')

    def test_both_start_at_once(self):
        a, b, _ = pair(FAMILY_SP)
        ra, rb = a.start(), b.start()
        self.assertEqual(deliver(a, ra, b)[1], [])
        self.assertEqual(deliver(b, rb, a)[1], [])
        self.assertEqual((a.state(), b.state()), ('on', 'on'))

    def test_remote_on_off(self):
        a, b, _ = pair(FAMILY_SP)
        self.assertEqual(b.feed(b'//comp on\r'), [Out(b'//COMP 1\r', False)])
        self.assertEqual(b.state(), 'on')
        self.assertEqual(b.feed(b'//Comp  OFF\r'), [Out(b'//COMP 0\r', True)])
        self.assertEqual(b.state(), 'off')

    def test_peer_not_allowed(self):
        a, b, _ = pair(FAMILY_SP, allow=False)
        deliver(a, a.start(), b)
        self.assertEqual(b.state(), 'err')
        self.assertFalse(b.rx)
        self.assertTrue(b.peer_can)
        b.feed(b'//COMP 0\r')                                   # switching off always acts
        self.assertFalse(b.tx or b.rx)

    def test_disconnect(self):
        a, _, _ = pair(FAMILY_SP)
        a.start()
        self.assertEqual(a.stop(before_disconnect=True), [Out(b'//COMP 0\r', True)])

    def test_bad_frame_is_plain(self):
        a, _, _ = pair(FAMILY_SP)
        a.start()
        self.assertEqual(a.receive(bytes.fromhex('03 49 21')), (bytes.fromhex('03 49 21'), []))
        self.assertEqual(a.receive(bytes.fromhex('FF 41')), (b'A', []))     # the documented 0xFF case

    def test_frames_fit_paclen(self):
        a, _, _ = pair(FAMILY_SP)
        a.start()
        for frame in a.pack(bytes(range(256)) * 4, 255):
            self.assertLessEqual(len(frame), 255)


class TestTop(unittest.TestCase):

    def test_on_text_off(self):
        a, b, _ = pair(FAMILY_TOP)
        req = a.start()
        self.assertEqual(req, [Out(b'\r#HUF:ON#\r', False)])
        self.assertEqual((a.state(), a.tx, a.rx), ('ask', False, False))   # TX waits for the answer (MUSS 2)
        text, ans = deliver(a, req, b)
        self.assertEqual(ans, [Out(b'\r#HUF:1#\r', False)])
        self.assertEqual(b.state(), 'on')
        deliver(b, ans, a)
        self.assertEqual(a.state(), 'on')
        text = b'73 de MD1ABC, Test der Framegrenze.\r' * 9
        self.assertEqual(talk(a, text, b), text)
        self.assertEqual(talk(b, text, a), text)
        req = a.stop()
        self.assertEqual(req, [Out(b'\r#HUF:OFF#\r', True)])
        self.assertEqual(a.state(), 'ask')
        _, ans = deliver(a, req, b)
        self.assertEqual(ans, [Out(b'\r#HUF:0#\r', True)])
        self.assertEqual(b.state(), 'off')
        deliver(b, ans, a)
        self.assertEqual(a.state(), 'off')
        self.assertEqual(talk(a, b'plain\r', b), b'plain\r')

    def test_both_start_at_once(self):
        # Testwache COMP-H1: no plain #HUF:1# may meet an RX that is already on
        a, b, _ = pair(FAMILY_TOP)
        ra, rb = a.start(), b.start()
        self.assertEqual(deliver(a, ra, b)[1], [])
        self.assertEqual(deliver(b, rb, a)[1], [])
        self.assertEqual((a.state(), b.state()), ('on', 'on'))
        text = b'Hallo MD2ABC\r' * 3
        self.assertEqual(talk(a, text, b), text)
        self.assertEqual(talk(b, text, a), text)

    def test_both_start_other_order(self):
        a, b, _ = pair(FAMILY_TOP)
        ra, rb = a.start(), b.start()
        self.assertEqual(deliver(b, rb, a)[1], [])              # B's ON reaches A first
        self.assertEqual(deliver(a, ra, b)[1], [])
        self.assertEqual((a.state(), b.state()), ('on', 'on'))
        self.assertEqual(talk(b, b'Hallo MD1ABC\r', a), b'Hallo MD1ABC\r')

    def test_collision_peer_answers_anyway(self):
        # DEV-Koordination H1: a stray plain #HUF:1# shortly after the collision is dropped, not decoded
        a, b, _ = pair(FAMILY_TOP)
        a.start(), b.start()
        a.receive(b'\r#HUF:ON#\r')
        self.assertEqual(a.state(), 'on')
        self.assertEqual(a.receive(b'\r#HUF:1#\r'), (b'', []))
        self.assertEqual(a.receive(huff_comp.top_pack(b'Hallo\r')), (b'Hallo\r', []))

    def test_stray_window_ends(self):
        a, _, clock = pair(FAMILY_TOP)
        a.start()
        a.receive(b'\r#HUF:ON#\r')
        clock.t += STRAY_WINDOW + 1
        self.assertNotEqual(a.receive(b'\r#HUF:1#\r')[0], b'')    # B4: now decoded as Huffman like any frame

    def test_stray_window_is_state_not_frames(self):
        """ B2: the peer sends packed text before its answer, the answer comes 30 s late (digis, DAMA);
            the window closes with the dropped line """
        a, _, clock = pair(FAMILY_TOP)
        a.start()
        a.receive(b'\r#HUF:ON#\r')
        for word in (b'Hallo ', b'MD1ABC ', b'hier ', b'MD2ABC\r'):
            self.assertEqual(a.receive(huff_comp.top_pack(word))[0], word)
        clock.t += 30
        self.assertEqual(a.receive(b'\r#HUF:1#\r'), (b'', []))
        self.assertNotEqual(a.receive(b'\r#HUF:1#\r')[0], b'')    # a second one is no answer: decoded

    def test_stray_forms(self):
        """ B1: LinKT '#HUF:1#<CR>', TOP manual '<CR>#HUF:1#<CR>', the edge CR in a frame of its own """
        for frames in ([b'#HUF:1#\r'], [b'\r#HUF:1#\r'], [b'\r', b'#HUF:1#\r'], [b'\r\n#HUF:1#\r\n']):
            a, _, _ = pair(FAMILY_TOP)
            a.start()
            a.receive(b'\r#HUF:ON#\r')
            for frame in frames:
                self.assertEqual(a.receive(frame), (b'', []), frames)
            self.assertEqual(a.receive(huff_comp.top_pack(b'73\r')), (b'73\r', []), frames)

    def test_stray_only_the_answer(self):
        """ B1: only #HUF:1# is dropped; another plain line in the window goes through the decoder """
        a, _, _ = pair(FAMILY_TOP)
        a.start()
        a.receive(b'\r#HUF:ON#\r')
        self.assertNotEqual(a.receive(b'\r#HUF:NO#\r')[0], b'')

    def test_collision_without_allow_peer(self):
        """ B3: we switched on ourselves, so the peer's ON is an answer, also with allow_peer off """
        a, b, _ = pair(FAMILY_TOP, allow=False)
        ra, rb = a.start(), b.start()
        self.assertEqual(deliver(b, rb, a)[1], [])
        self.assertEqual(deliver(a, ra, b)[1], [])
        self.assertEqual((a.state(), b.state()), ('on', 'on'))
        self.assertEqual(talk(a, b'Hallo\r', b), b'Hallo\r')

    def test_collision_against_linkt_like_peer(self):
        """ case 1: the peer (like LinKT) has no waiting state: our ON switches it on, it answers #HUF:1# plain """
        a, _, _ = pair(FAMILY_TOP)
        peer = CompLink(FAMILY_TOP)
        peer.peer_offers(_SID[FAMILY_TOP])
        ra = a.start()
        a.receive(b'\r#HUF:ON#\r')                              # the peer's ON crossed ours
        peer.set(True, False)                                   # it sent ON: its TX is on, its RX waits
        text, answers = deliver(a, ra, peer)                    # our ON reaches it: RX on, answers raw
        self.assertEqual(answers, [Out(b'\r#HUF:1#\r', False)])
        self.assertEqual(deliver(peer, answers, a), (b'', []))  # dropped, not decoded
        self.assertEqual(talk(peer, b'73 de MD2ABC\r', a), b'73 de MD2ABC\r')
        self.assertEqual(talk(a, b'Hallo MD2ABC\r', peer), b'Hallo MD2ABC\r')

    def test_off_collision_peer_answers_anyway(self):
        a, b, _ = pair(FAMILY_TOP)
        deliver(b, deliver(a, a.start(), b)[1], a)
        a.stop()
        a.receive(huff_comp.top_pack(b'\r#HUF:OFF#\r'))         # B switched off at the same moment
        self.assertEqual(a.state(), 'off')
        self.assertEqual(a.receive(huff_comp.top_pack(b'\r#HUF:0#\r')), (b'', []))
        self.assertEqual(a.receive(b'plain\r'), (b'plain\r', []))

    def test_both_stop_at_once(self):
        a, b, _ = pair(FAMILY_TOP)
        deliver(b, deliver(a, a.start(), b)[1], a)
        ra, rb = a.stop(), b.stop()
        self.assertEqual(deliver(a, ra, b)[1], [])
        self.assertEqual(deliver(b, rb, a)[1], [])
        self.assertEqual((a.state(), b.state()), ('off', 'off'))
        self.assertEqual(talk(a, b'plain\r', b), b'plain\r')

    def test_own_request_needs_no_permission(self):
        a, b, _ = pair(FAMILY_TOP, allow=False)
        b.allow_peer = True
        deliver(b, deliver(a, a.start(), b)[1], a)
        self.assertEqual((a.state(), b.state()), ('on', 'on'))
        self.assertEqual(talk(b, b'Hallo\r', a), b'Hallo\r')

    def test_no_before_disconnect(self):
        a, b, _ = pair(FAMILY_TOP)
        deliver(b, deliver(a, a.start(), b)[1], a)
        req = a.stop(before_disconnect=True)
        self.assertEqual(req, [Out(b'\r#HUF:NO#\r', True)])
        self.assertEqual(a.state(), 'off')
        self.assertEqual(deliver(a, req, b)[1], [])
        self.assertEqual(b.state(), 'off')

    def test_split_over_frames(self):
        _, b, _ = pair(FAMILY_TOP)
        out = []
        out += b.feed(b'Hallo\r')
        for piece in (b'\r#H', b'UF:', b'ON', b'#', b'\r'):        # the line from the start of a frame on
            out += b.feed(piece)
        self.assertEqual(out, [Out(b'\r#HUF:1#\r', False)])
        self.assertEqual(b.state(), 'on')

    def test_only_whole_lines(self):
        _, b, _ = pair(FAMILY_TOP)
        for text in (b'see #HUF:ON# here\r', b'#HUF:ON#x\r', b'#huf:on#\r', b'x' * 100 + b'#HUF:ON#\r'):
            self.assertEqual(b.feed(text), [], text)
        self.assertEqual(b.state(), 'off')

    def test_peer_not_allowed_but_zero_always(self):
        a, b, _ = pair(FAMILY_TOP, allow=False)
        self.assertEqual(b.feed(b'#HUF:ON#\r'), [])
        self.assertEqual(b.state(), 'err')
        b.set(True, True)
        b.feed(b'#HUF:0#\r')
        self.assertEqual((b.tx, b.rx), (True, False))

    def test_ask_waits_past_the_timeout(self):
        """ Testwache R41 (TOP over the digi, seed 4): the answer took longer than ASK_TIMEOUT, A gave up and sent
            plain text that B, already on, unpacked as Huffman. Now A only marks the switch slow and keeps waiting. """
        a, b, clock = pair(FAMILY_TOP)
        req = a.start()
        clock.t += ASK_TIMEOUT - 1
        a.check()
        self.assertFalse(a.slow)
        clock.t += 600
        a.check()
        self.assertEqual(a.state(), 'ask')
        self.assertTrue(a.slow)
        self.assertFalse(a.tx or a.rx)
        _, ans = deliver(a, req, b)                             # the answer comes minutes late
        deliver(b, ans, a)
        self.assertEqual((a.state(), b.state()), ('on', 'on'))
        self.assertFalse(a.slow)
        text = b'Hallo MD2ABC, hier ist MD1ABC\r' * 4
        self.assertEqual(talk(a, text, b), text)

    def test_user_gives_the_ask_up_peer_switched_on(self):
        """ //COMP OFF while our #HUF:ON# waits: #HUF:NO# goes packed; a peer that switched on goes off with it,
            its late #HUF:1# does not switch our RX on, plain text arrives plain """
        a, b, _ = pair(FAMILY_TOP)
        req = a.start()
        _, ans = deliver(a, req, b)                             # B is on, its #HUF:1# still on the way
        self.assertEqual(b.state(), 'on')
        out = a.stop()
        self.assertEqual(out, [Out(b'\r#HUF:NO#\r', True)])
        self.assertEqual(a.state(), 'off')
        self.assertEqual(deliver(a, out, b), (b'\r#HUF:NO#\r', []))     # unpacked by B: it switches off
        self.assertEqual(b.state(), 'off')
        self.assertEqual(deliver(b, ans, a)[1], [])             # the late answer: no switch
        self.assertEqual(a.state(), 'off')
        self.assertEqual(talk(a, b'plain\r', b), b'plain\r')
        self.assertEqual(talk(b, b'plain too\r', a), b'plain too\r')

    def test_user_gives_the_ask_up_peer_stayed_off(self):
        """ a peer that never switched on (LinKT without permission stays silent) sees one short packed line,
            then plain text """
        a, b, _ = pair(FAMILY_TOP, allow=False)
        deliver(a, a.start(), b)
        self.assertEqual(b.state(), 'err')                      # not allowed: noted, still off
        out = a.stop()
        got, _ = deliver(a, out, b)
        self.assertLessEqual(len(got), 16)
        self.assertEqual(talk(a, b'plain\r', b), b'plain\r')

    def test_late_answer_without_our_ask_is_ignored(self):
        a, _, _ = pair(FAMILY_TOP)
        self.assertEqual(a.receive(b'\r#HUF:1#\r')[1], [])
        self.assertEqual((a.tx, a.rx, a.error), (False, False, ''))

    def test_one_direction(self):
        a, _, _ = pair(FAMILY_TOP)
        a.set(tx=True, rx=False)
        self.assertEqual(a.state(), 'tx')
        a.set(tx=False, rx=True)
        self.assertEqual(a.state(), 'rx')

    def test_rx_on_resets_decoder(self):
        a, _, _ = pair(FAMILY_TOP)
        a.set(False, True)
        a.receive(bytes.fromhex('9F E4 05 41'))                 # a raw unit cut off
        a.set(False, False)
        a.set(False, True)
        self.assertEqual(a.receive(huff_comp.top_pack(b'eeee'))[0], b'eeee')


class TestWithoutCodec(unittest.TestCase):

    def test_refused(self):
        for family, req in ((FAMILY_SP, b'//COMP 1\r'), (FAMILY_TOP, b'\r#HUF:ON#\r')):
            a = CompLink(family, codec_ready=False, allow_peer=True)
            self.assertEqual(a.start(), [], family)
            self.assertEqual(a.feed(req), [], family)
            self.assertFalse(a.tx or a.rx, family)
            self.assertEqual(a.state(), 'err', family)
            a.set(True, True)
            self.assertFalse(a.tx or a.rx, family)

    def test_unknown_family(self):
        with self.assertRaises(ValueError):
            CompLink('lzw')


class TestControlLineAlone(unittest.TestCase):
    """ COMP-T1: only a frame that is the control line itself counts """

    def test_inside_text_never(self):
        for family, line in ((FAMILY_SP, b'//COMP 1'), (FAMILY_TOP, b'#HUF:ON#')):
            for frame in (b'Hallo MD2ABC,\r' + line + b'\rmehr Text\r', b'R:261222/0512Z @:MD1BBS\r' + line + b'\r',
                          line + b'\rText danach\r', b'Text davor\r' + line + b'\r'):
                a = CompLink(family)
                self.assertEqual(a.receive(frame), (frame, []), (family, frame))
                self.assertFalse(a.tx or a.rx or a.peer_can, (family, frame))

    def test_alone_counts(self):
        for family, frames in ((FAMILY_SP, [b'//COMP 1\r']), (FAMILY_SP, [b'\r\n//COMP 1\r\n']),
                               (FAMILY_TOP, [b'\r#HUF:ON#\r']), (FAMILY_TOP, [b'#HUF:ON#\r']),
                               (FAMILY_TOP, [b'\r#HU', b'F:O', b'N#\r'])):
            a = CompLink(family)
            for frame in frames:
                a.receive(frame)
            self.assertTrue(a.rx, (family, frames))

    def test_after_a_prompt_without_cr(self):
        """ the CR before the line ends the previous line (a prompt): the line still counts """
        a = CompLink(FAMILY_TOP)
        a.receive(b'MD1ABC>')
        a.receive(b'\r#HUF:ON#\r')
        self.assertTrue(a.rx)

    def test_continued_text_never(self):
        a = CompLink(FAMILY_SP)
        a.receive(b'Zeile ohne Ende ')
        a.receive(b'//COMP 1\r')
        self.assertFalse(a.rx)


class TestFeedLimits(unittest.TestCase):

    def test_long_input_keeps_little(self):
        a = CompLink(FAMILY_SP, allow_peer=True)
        a.feed(b'x' * 100000)
        self.assertLessEqual(len(a._lines._buf), LINE_MAX + 1)
        a.feed(b'\r//COMP 1\r')
        self.assertEqual(a.state(), 'on')

    def test_any_frames(self):
        import random
        rng = random.Random('comp-link')
        for family in (FAMILY_SP, FAMILY_TOP):
            a = CompLink(family, allow_peer=True)
            a.set(True, True)
            for _ in range(500):
                text, _ = a.receive(bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 260))))
                self.assertIsInstance(text, bytes)


class TestPaclenSid(unittest.TestCase):

    def test_limit_paclen(self):
        self.assertEqual(limit_paclen(256), (255, True))
        self.assertEqual(limit_paclen(128), (128, False))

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


class TestMonitor(unittest.TestCase):

    def test_sp(self):
        self.assertEqual(monitor_sp(bytes.fromhex('03 49 20')), b'eeee')
        self.assertIsNone(monitor_sp(b'Hallo Welt\r'))

    def test_top_one_direction(self):
        mon = TopMonitor()
        self.assertIsNone(mon.feed(b'\r#HUF:ON#\r', ns=0))
        self.assertTrue(mon.on)
        self.assertEqual(mon.feed(huff_comp.top_pack(b'Hallo\r'), ns=1), b'Hallo\r')
        self.assertIsNone(mon.feed(b'again', ns=1))             # repeated I frame
        self.assertEqual(mon.feed(huff_comp.top_pack(b'\r#HUF:OFF#\r'), ns=2), b'\r#HUF:OFF#\r')
        self.assertFalse(mon.on)
        self.assertIsNone(mon.feed(b'plain\r', ns=3))

    def test_top_go_back_n_block_once(self):
        """ SOLL 2: N(S) 1,2 then again 1,2 (Go-back-N): the repetition is skipped, a unit over the frame edge
            stays in step """
        mon = TopMonitor()
        mon.feed(b'\r#HUF:ON#\r', ns=0)
        unit = huff_comp.top_pack(b'Hallo MD2ABC, 73\r')
        f1, f2 = unit[:5], unit[5:]
        got = [mon.feed(f, ns=n) for f, n in ((f1, 1), (f2, 2), (f1, 1), (f2, 2))]
        self.assertEqual(b''.join(g for g in got if g), b'Hallo MD2ABC, 73\r')
        self.assertEqual(mon.feed(huff_comp.top_pack(b'next\r'), ns=3), b'next\r')

    def test_top_gap_shows_raw(self):
        mon = TopMonitor()
        mon.feed(b'\r#HUF:ON#\r', ns=0)
        self.assertIsNone(mon.feed(huff_comp.top_pack(b'x\r'), ns=2))   # frame 1 not heard: out of step
        self.assertFalse(mon.on)

    def test_top_mod128(self):
        mon = TopMonitor(modulo=128)
        mon.feed(b'\r#HUF:ON#\r', ns=127)
        self.assertEqual(mon.feed(huff_comp.top_pack(b'wrap\r'), ns=0), b'wrap\r')

    def test_sp_monitor_only_after_switch(self):
        """ KANN 2: binary frames of a link without COMP are not taken for packed """
        mon = SpMonitor()
        binary = bytes([0xFF, 0x05]) + b'\x00' * 4 + b'\r'   # ends a line, like the end of a transfer block
        self.assertIsNotNone(monitor_sp(binary))                # the frame alone passes the strict check
        self.assertIsNone(mon.feed(binary, ns=0))
        self.assertIsNone(mon.feed(b'//COMP 1\r', ns=1))
        self.assertTrue(mon.on)
        self.assertEqual(mon.feed(huff_comp.sp_pack(b'Hallo\r'), ns=2), b'Hallo\r')
        self.assertIsNone(mon.feed(huff_comp.sp_pack(b'again'), ns=2))       # repeated I frame
        self.assertEqual(mon.feed(huff_comp.sp_pack(b'//COMP 0\r'), ns=3), b'//COMP 0\r')
        self.assertFalse(mon.on)
        self.assertIsNone(mon.feed(binary, ns=4))


class TestSnapshot(unittest.TestCase):

    def test_keys_and_percent(self):
        a = CompLink(FAMILY_SP)
        snap = a.snapshot()
        self.assertEqual(set(snap), {'state', 'family', 'peer_can', 'error', 'slow', 'saved_pct',
                                     'tx_raw', 'tx_comp', 'rx_raw', 'rx_comp'})
        self.assertEqual(snap['saved_pct'], 0)
        a.count(1000, 600, tx=True)
        a.count(1000, 400, tx=False)
        self.assertEqual(a.snapshot()['saved_pct'], 50)
        a.count(-5, -5, tx=True)
        self.assertEqual(a.snapshot()['tx_raw'], 1000)


if __name__ == '__main__':
    unittest.main()
