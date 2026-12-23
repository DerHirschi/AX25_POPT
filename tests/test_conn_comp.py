""" ax25_comp.conn_comp: COMP in a connection (the three hooks), two stations wired together """
import types
import unittest

from ax25.ax25_comp import comp_link, huff_comp
from ax25.ax25_comp.conn_comp import ConnComp, allow_peer, PEER_ON, PEER_OFF
from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg


class Station:
    """ just what ax25Connection does: a TX buffer, the hooks, the received text """

    def __init__(self, family='sp', allowed=True):
        self.tx_buf = bytearray()
        self.text = b''
        self.notes = []
        self.allowed = allowed
        self.comp = ConnComp(peer_allowed=lambda: self.allowed, notice=self.notes.append, family_default=family)
        self.comp.peer_offers(b'[PoPT-1.0-C$]')     # the peer announces COMP in its SID (SP: start() needs it)

    def send(self, data: bytes):
        self.tx_buf += data

    def _read(self, n):
        out = self.tx_buf[:n]
        del self.tx_buf[:n]
        return out

    def frames(self, paclen):
        """ I frames until nothing waits (like _is_tx_buffer / _get_payload_fm_tx_buffer) """
        out = []
        while self.comp.tx_waiting() or (self.tx_buf and not self.comp.holding()):
            frame = self.comp.payload(paclen, self._read)
            if frame:
                out.append(bytes(frame))
        return out


def run(a, b, paclen=128):
    """ exchange until quiet; returns the frames that went on air """
    air = []
    for _ in range(10):
        moved = False
        for src, dst in ((a, b), (b, a)):
            for frame in src.frames(paclen):
                assert len(frame) <= min(paclen, 255), len(frame)
                air.append(frame)
                dst.text += dst.comp.rx(frame)
                moved = True
        if not moved:
            break
    return air


class TestSp(unittest.TestCase):

    def test_on_text_off(self):
        a, b = Station(), Station()
        self.assertEqual(a.comp.start(), '')
        text = b'Hallo MD2ABC, hier spricht MD1ABC aus der Testumgebung.\r' * 8
        a.send(text)
        air = run(a, b)
        self.assertEqual(air[0], b'//COMP 1\r')                 # the switch goes first and plain
        self.assertEqual(b.text, b'//COMP 1\r' + text)
        self.assertLess(sum(map(len, air)), len(text))
        self.assertEqual((a.comp.snapshot()['state'], b.comp.snapshot()['state']), ('on', 'on'))
        self.assertIn('COMP: on (SP)', b.notes)
        b.text = b''
        a.comp.stop()
        a.send(b'plain again\r')
        run(a, b)
        self.assertEqual(b.text, b'//COMP 0\rplain again\r')
        self.assertEqual(b.comp.snapshot()['state'], 'off')

    def test_paclen_256(self):
        a, b = Station(), Station()
        a.comp.start()
        a.send(bytes(range(256)) * 4)
        air = run(a, b, paclen=256)
        self.assertTrue(all(len(f) <= 255 for f in air))
        self.assertEqual(b.text[len(b'//COMP 1\r'):], bytes(range(256)) * 4)
        self.assertIn('COMP: PACLEN 256 -> 255 while compression is on', a.notes)

    def test_peer_not_allowed(self):
        a, b = Station(), Station(allowed=False)
        a.comp.start()
        a.send(b'Hallo Welt, wie geht es dir heute?\r')
        run(a, b)
        self.assertEqual(b.comp.snapshot()['state'], 'err')
        self.assertTrue(b.comp.snapshot()['peer_can'])
        self.assertTrue(any('not allowed' in n for n in b.notes))

    def test_declined_peer_goes_off_and_no_garbage(self):
        """ R42 (DEV-Koordination): we decline the peer's '//COMP 1'. The peer switched on with its line (SP has no
            answer), so '//COMP 0' goes back packed and switches it off; what it sent packed until then arrives
            unpacked, all after it plain. Both sides end plain, no packed byte shows on either side. """
        a, b = Station(), Station(allowed=False)
        a.comp.start()
        line = b'Hallo MD2ABC, wie geht es dir heute? Hier ist das Wetter gut.\r'
        a.send(line * 3)
        run(a, b)
        self.assertEqual(a.comp.snapshot()['state'], 'off')         # off again with our packed //COMP 0
        self.assertEqual(b.text, b'//COMP 1\r' + line * 3)
        self.assertEqual(a.text, b'//COMP 0\r')                     # unpacked by A: the line, no packed bytes
        b.send(b'Danke, gut. 73\r')
        a.send(b'Ebenfalls 73\r')
        run(a, b)
        self.assertTrue(b.text.endswith(b'Ebenfalls 73\r'))
        self.assertTrue(a.text.endswith(b'Danke, gut. 73\r'))
        self.assertTrue(any('not allowed' in n for n in b.notes))

    def test_decline_window_ends(self):
        now = [0.0]
        b = Station(allowed=False)
        b.comp = ConnComp(peer_allowed=lambda: False, notice=b.notes.append, clock=lambda: now[0])
        b.comp.peer_offers(b'[PoPT-1.0-C$]')                         # offered: the decline is answered (Security B1)
        b.comp.rx(b'//COMP 1\r')
        self.assertTrue(b.comp.tx_waiting())                         # the packed //COMP 0
        packed = huff_comp.sp_pack(b'Hallo Welt\r')
        self.assertEqual(b.comp.rx(packed), b'Hallo Welt\r')          # in the window: unpacked
        now[0] = comp_link.DECLINE_WINDOW + 1
        self.assertEqual(b.comp.rx(packed), packed)                  # later: as it is

    def test_broken_setting_is_fail_closed(self):
        b = Station()
        b.comp._peer_allowed = lambda: None.x
        from ax25.ax25_comp import conn_comp
        conn_comp.COMP_LOG_THROTTLE.reset()
        with self.assertLogs('PoPT', 'ERROR'):
            b.comp.rx(b'//COMP 1\r')
        self.assertIsNone(b.comp.active())

    def test_any_error_of_the_setting_is_fail_closed(self):
        """ DEV-Security: also RuntimeError/OSError from load_ft_cfg or the UserDB; the frame still gets through """
        from ax25.ax25_comp import conn_comp
        for err in (RuntimeError, OSError, KeyError):
            conn_comp.COMP_LOG_THROTTLE.reset()

            def broken():
                raise err('settings gone')
            b = Station()
            b.comp._peer_allowed = broken
            with self.assertLogs('PoPT', 'ERROR'):
                self.assertEqual(b.comp.rx(b'//COMP 1\r'), b'//COMP 1\r')
            self.assertIsNone(b.comp.active())
            self.assertEqual(b.comp.rx(b'Hallo\r'), b'Hallo\r')


class TestPeerWithoutComp(unittest.TestCase):
    """ MUSS 2: a peer without COMP gets no packed byte """

    def test_sp_needs_offer_or_force(self):
        a = Station()
        a.comp = ConnComp(notice=a.notes.append)
        self.assertIn('not offered', a.comp.start())
        a.send(b'plain\r')
        self.assertEqual(a.frames(128), [b'plain\r'])
        self.assertEqual(a.comp.start(force=True), '')
        self.assertEqual(a.frames(128), [b'//COMP 1\r'])

    def test_top_holds_text_until_the_answer(self):
        now = [0.0]
        a = Station('top')
        a.comp = ConnComp(notice=a.notes.append, family_default='top', clock=lambda: now[0])
        a.comp.start()
        a.send(b'Hallo MD2ABC\r')
        self.assertEqual(a.frames(128), [b'\r#HUF:ON#\r'])        # the text waits
        now[0] = 61.0
        self.assertEqual(a.frames(128), [])                         # still waiting (Testwache R41, TOP digi)
        self.assertTrue(any('no answer' in n for n in a.notes))
        a.comp.stop()                                               # the user gives up
        self.assertEqual(a.frames(128)[1:], [b'Hallo MD2ABC\r'])   # after the packed #HUF:NO#: as it is


class TestTop(unittest.TestCase):

    def test_on_text_off(self):
        a, b = Station('top'), Station('top')
        self.assertEqual(a.comp.start(), '')
        text = b'73 de MD1ABC, Test der Framegrenze.\r' * 9
        a.send(text)
        run(a, b)
        self.assertTrue(b.text.endswith(text))
        b.send(text)
        a.text = b''
        run(a, b)
        self.assertTrue(a.text.endswith(text))
        self.assertEqual((a.comp.snapshot()['state'], b.comp.snapshot()['state']), ('on', 'on'))
        a.comp.stop()
        run(a, b)
        self.assertEqual((a.comp.snapshot()['state'], b.comp.snapshot()['state']), ('off', 'off'))

    def test_family_found_by_peer_line(self):
        a, b = Station('top'), Station('sp')                   # b's default is SP, it still follows #HUF#
        a.comp.start()
        run(a, b)
        self.assertEqual(b.comp.snapshot()['family'], 'top')
        self.assertEqual(b.comp.snapshot()['state'], 'on')

    def test_one_family_at_a_time(self):
        a = Station()
        a.comp.start('sp')
        self.assertIn('switch it off first', a.comp.start('top'))
        a.comp.rx(b'\r#HUF:ON#\r')
        self.assertIsNone(a.comp.links['top'].pending or None)
        self.assertFalse(a.comp.links['top'].rx)


class TestBusy(unittest.TestCase):
    """ pipe, BBS forward or FT on the connection: no request is read; switching off still acts """

    def test_no_request_while_busy(self):
        busy = [True]
        b = Station()
        b.comp._busy = lambda: busy[0]
        for line in (b'//COMP 1\r', b'\r#HUF:ON#\r'):
            self.assertEqual(b.comp.rx(line), line)
        self.assertEqual((b.comp.snapshot()['state'], b.comp.tx_waiting()), ('off', False))
        b.comp.rx(b'//CO')                          # a line started while busy is forgotten
        busy[0] = False
        b.comp.rx(b'MP 1\r')
        self.assertIsNone(b.comp.active())
        b.comp.rx(b'//COMP 1\r')
        self.assertEqual(b.comp.snapshot()['state'], 'on')

    def test_off_acts_while_busy(self):
        a, b = Station(), Station()
        a.comp.start()
        run(a, b)
        b.comp._busy = lambda: True
        a.comp.stop()
        run(a, b)
        self.assertEqual(b.comp.snapshot()['state'], 'off')

    def test_busy_unknown_is_busy(self):
        from ax25.ax25_comp import conn_comp
        conn_comp.COMP_LOG_THROTTLE.reset()
        b = Station()

        def broken():
            raise RuntimeError('no state')
        b.comp._busy = broken
        with self.assertLogs('PoPT', 'ERROR'):
            b.comp.rx(b'//COMP 1\r')
        self.assertIsNone(b.comp.active())


class TestSettings(unittest.TestCase):

    def test_family_default_survives_any_error(self):
        """ DEV-Security: building a connection never fails on the setting; then SP """
        from unittest import mock
        from ax25.ax25_comp import conn_comp
        conn_comp.COMP_LOG_THROTTLE.reset()
        with mock.patch.object(conn_comp, '_ft_cfg', side_effect=RuntimeError('cfg gone')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(conn_comp.default_family(), 'sp')
        with mock.patch.object(conn_comp, '_ft_cfg', return_value={'comp_family': 'top'}):
            self.assertEqual(conn_comp.default_family(), 'top')

    def test_cfg_defaults(self):
        cfg = getNew_ft_cfg()
        self.assertIs(cfg['comp_allow_peer'], True)
        self.assertEqual(cfg['comp_family'], 'sp')
        bad = normalize_ft_cfg(dict(comp_allow_peer='yes', comp_family='lzw'))
        self.assertEqual((bad['comp_allow_peer'], bad['comp_family']), (True, 'sp'))

    def test_allow_peer(self):
        ent = types.SimpleNamespace
        self.assertTrue(allow_peer({'comp_allow_peer': True}))
        self.assertFalse(allow_peer({'comp_allow_peer': False}))
        self.assertTrue(allow_peer({'comp_allow_peer': False}, ent(comp_peer=PEER_ON)))
        self.assertFalse(allow_peer({'comp_allow_peer': True}, ent(comp_peer=PEER_OFF)))
        self.assertTrue(allow_peer({'comp_allow_peer': True}, ent(comp_peer='')))
        self.assertTrue(allow_peer({'comp_allow_peer': True}, ent()))          # UserDB without the field yet
        self.assertTrue(allow_peer({}))


if __name__ == '__main__':
    unittest.main()
