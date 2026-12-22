""" ax25_comp.conn_comp: COMP in a connection (the three hooks), two stations wired together """
import types
import unittest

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

    def send(self, data: bytes):
        self.tx_buf += data

    def _read(self, n):
        out = self.tx_buf[:n]
        del self.tx_buf[:n]
        return out

    def frames(self, paclen):
        """ I frames until nothing waits (like _is_tx_buffer / _get_payload_fm_tx_buffer) """
        out = []
        while self.tx_buf or self.comp.tx_waiting():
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

    def test_broken_setting_is_fail_closed(self):
        b = Station()
        b.comp._peer_allowed = lambda: None.x
        b.comp.rx(b'//COMP 1\r')
        self.assertIsNone(b.comp.active())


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


class TestSettings(unittest.TestCase):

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
