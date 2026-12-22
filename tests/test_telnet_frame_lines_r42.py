"""
R42 soak find: the node CLI runs at most CLI_MAX_FRAME_LINES lines of one I frame and drops the rest (flood guard,
PRIO 25). The virtual station of a telnet user packed all typed-ahead or pasted lines into one frame of up to
PACLEN bytes: from the 11th line on everything was lost, the command after the paste as well. Now an I frame
of the virtual station ends after LINES_PER_FRAME lines.

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import virtual_l2
from ax25.ax25_ports.telnet.virtual_l2 import VirtualStation, CONNECTED, LINES_PER_FRAME, PACLEN
from cli.cli_const import CLI_MAX_FRAME_LINES
import tests.test_telnet_dauerbetrieb as soak


class TestVirtualStationFrames(unittest.TestCase):
    def frames(self, data: bytes) -> list:
        vs = VirtualStation('MD1C01', 'MD1NOD')
        vs.state = CONNECTED
        sent = []
        vs._put = lambda flag, cmd, pf=False, nr=0, ns=0, payload=b'': sent.append(payload) if flag == 'I' else None
        self.assertTrue(vs.send_data(data))
        while vs._pending:                      # acknowledge everything, the rest follows
            vs._ack_until(vs._vs)
            vs._pump()
        return sent

    def test_limit_is_the_cli_limit(self):
        self.assertEqual(LINES_PER_FRAME, CLI_MAX_FRAME_LINES)

    def test_paste_split_after_the_line_limit(self):
        data = b'?\r' * 40 + b'ECHO end\r'
        sent = self.frames(data)
        self.assertEqual(b''.join(sent), data)
        self.assertTrue(all(p.count(b'\r') <= LINES_PER_FRAME for p in sent), [p.count(b'\r') for p in sent])
        self.assertEqual(len(sent), 5)

    def test_long_lines_still_cut_at_paclen(self):
        data = b'A' * 600 + b'\r'
        sent = self.frames(data)
        self.assertEqual(b''.join(sent), data)
        self.assertEqual([len(p) for p in sent], [PACLEN, PACLEN, 600 + 1 - 2 * PACLEN])

    def test_old_packing_cuts_a_line(self):
        """ counter-check: cut at PACLEN only, the command after a long line is split over two frames """
        sent = []
        data = b'L' * 250 + b'\rECHO end\r'
        for i in range(0, len(data), PACLEN):
            sent.append(data[i:i + PACLEN])
        self.assertFalse(sent[0].endswith(b'\r'))
        self.assertTrue(self.frames(data)[0].endswith(b'\r'))

    def test_line_never_cut_at_a_frame_end(self):
        """ a frame ends after the last whole line that fits: no command split over two frames """
        lines = [b'X' * n + b'\r' for n in (100, 120, 90, 30, 200, 5, 250, 60)]
        data = b''.join(lines) + b'ECHO end\r'
        sent = self.frames(data)
        self.assertEqual(b''.join(sent), data)
        self.assertTrue(all(p.endswith(b'\r') for p in sent), [p[-5:] for p in sent])
        self.assertTrue(all(len(p) <= PACLEN for p in sent))

    def test_long_line_cut_then_next_line_whole(self):
        data = b'L' * 700 + b'\rECHO end\r'
        sent = self.frames(data)
        self.assertEqual(b''.join(sent), data)
        self.assertTrue(sent[-1].endswith(b'\rECHO end\r'), sent[-1][-20:])     # the command whole in one frame
        self.assertEqual([len(p) for p in sent[:-1]], [PACLEN, PACLEN])

    def test_few_lines_one_frame(self):
        self.assertEqual(self.frames(b'MH\r?\r'), [b'MH\r?\r'])

    def test_old_packing_drops_lines(self):
        """ counter-check: without the limit the paste is one frame with more lines than the CLI runs """
        original = virtual_l2.LINES_PER_FRAME
        virtual_l2.LINES_PER_FRAME = 10 ** 6
        try:
            sent = self.frames(b'?\r' * 40)
        finally:
            virtual_l2.LINES_PER_FRAME = original
        self.assertGreater(sent[0].count(b'\r'), CLI_MAX_FRAME_LINES)


class TestPasteOverTelnet(soak._Stack):
    def test_command_after_long_line_answered(self):
        c = self.login(soak.USERS[1])
        try:
            for n, size in enumerate((300, 500, 700, 1100, 2000, 3061)):
                c.send(b'H' * size + b'\r\n' + b'ECHO mark%d\r\n' % n)
                self.assertIsNotNone(c.read_until(b'mark%d' % n, timeout=15), (size, c.buf[-200:]))
        finally:
            c.send(b'BYE\r\n')
            c.closed(5)
            c.close()
        self.assert_all_gone()

    def test_pasted_lines_all_answered(self):
        c = self.login(soak.USERS[0])
        try:
            c.send(b'?\r\n' * 25 + b'ECHO paste-end\r\n')
            out = c.read_until(b'paste-end', timeout=20)
            self.assertIsNotNone(out, c.buf[-200:])
            self.assertEqual(out.count(b'ROUTES'), 25)
            self.assertNotIn(b'lines per frame', out)
        finally:
            c.send(b'BYE\r\n')
            c.closed(5)
            c.close()
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
