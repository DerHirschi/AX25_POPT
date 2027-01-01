"""PRIO 25 (KOORDINATION>CLI-54): several lines in one frame run line by line, like TNN (NODE CLI)."""
import unittest

from cli.cli_main.cliMain import edit_line_bytes, split_frame_lines
from cli_fake import make_cli


def node(typ='NODE'):
    """ A CLI in the command state whose commands only record what ran (name, parameters) """
    c, sent = make_cli(typ)
    ran = []

    def handler(name):
        def run():
            ran.append((name, [p.decode() for p in c._parameter]))
            return name + '-OUT\r'
        return run
    c._command_set = {k: (v[0], handler(k), v[2], v[3]) for k, v in c._command_set.items()}
    c._connection.cli = c
    c.change_cli_state(1)
    sent.clear()
    return c, sent, ran


class TestSplit(unittest.TestCase):
    def test_split_frame_lines(self):
        self.assertEqual(split_frame_lines(b'MH\rPORT\r'), [(b'MH\r', b'PORT\r'), (b'PORT\r', b'')])
        self.assertEqual([x[0] for x in split_frame_lines(b'\r\nMH\r\n\r\nPORT\nUSER')],
                         [b'MH\r\n', b'PORT\n', b'USER'])
        self.assertEqual(split_frame_lines(b'\r\r \r'), [])
        self.assertEqual(split_frame_lines(b'MH'), [(b'MH', b'')])


class TestNodeLineByLine(unittest.TestCase):
    def test_lines_in_order(self):
        c, sent, ran = node()
        c.cli_exec(b'MH 5\r\rPORT\r\nUSER MD1ABC\n')
        self.assertEqual(ran, [('MH', ['5']), ('PORT', []), ('USER', ['MD1ABC'])])
        out = b''.join(sent)
        self.assertLess(out.index(b'MH-OUT'), out.index(b'PORT-OUT'))
        self.assertLess(out.index(b'PORT-OUT'), out.index(b'USER-OUT'))

    def test_single_line_and_crlf(self):
        for frame in (b'MH 5\r', b'MH 5\r\n', b'MH 5\n', b'\r\nMH 5\r\n'):
            c, sent, ran = node()
            c.cli_exec(frame)
            self.assertEqual(ran, [('MH', ['5'])], frame)

    def test_flood_guard(self):
        c, sent, ran = node()
        c.max_frame_lines = 3
        c.cli_exec(b''.join(b'MH %d\r' % i for i in range(8)))
        self.assertEqual([r[1] for r in ran], [['0'], ['1'], ['2']])
        self.assertIn(b'Max. 3 lines per frame', b''.join(sent))

    def test_dialog_gets_the_rest(self):
        # a command that starts a dialog (here: state 3 like SYS): the rest of the frame goes to the
        # dialog in one piece, never as further commands
        c, sent, ran = node()
        got = []

        def sys_cmd():
            ran.append(('SYS', []))
            c.change_cli_state(3)
            return ''
        c._command_set['SYS'] = (c._command_set['SYS'][0], sys_cmd) + tuple(c._command_set['SYS'][2:])
        c._StateManager.add_state(3, lambda: got.append(c._raw_input) or '')
        c.cli_exec(b'SYS\r12345\rMH\r')
        self.assertEqual(ran, [('SYS', [])])
        self.assertEqual(got, [b'12345\rMH\r'])

    def test_quit_drops_the_rest(self):
        c, sent, ran = node()

        def quit_cmd():
            ran.append(('QUIT', []))
            c._crone_state_index = 100
            return ''
        c._command_set['QUIT'] = (c._command_set['QUIT'][0], quit_cmd) + tuple(c._command_set['QUIT'][2:])
        c.cli_exec(b'QUIT\rMH\r')
        self.assertEqual(ran, [('QUIT', [])])

    def test_new_cli_gets_the_rest(self):
        # CONV (or any command that hands the connection to another CLI): the rest unchanged to it
        c, sent, ran = node()
        other = []

        class Other:
            def cli_exec(self, data):
                other.append(data)
        new = Other()

        def conv():
            ran.append(('CONV', []))
            c._connection.cli = new
            return ''
        c._command_set['CONV'] = (c._command_set['CONV'][0], conv) + tuple(c._command_set['CONV'][2:])
        c.cli_exec(b'MH\rCONV\rhallo\r\n/who\r')
        self.assertEqual(ran, [('MH', []), ('CONV', [])])
        self.assertEqual(other, [b'hallo\r\n/who\r'])

    def test_new_cli_gets_a_held_start_of_a_line(self):
        c, sent, ran = node()
        other = []
        new = type('Other', (), {'cli_exec': lambda self, data: other.append(data)})()

        def conv():
            ran.append(('CONV', []))
            c._connection.cli = new
            return ''
        c._command_set['CONV'] = (c._command_set['CONV'][0], conv) + tuple(c._command_set['CONV'][2:])
        c.cli_exec(b'CONV\r/who')
        self.assertEqual(other, [b'/who'])
        self.assertEqual(c._node_line_buf, b'')

    def test_box_and_mcast_line_by_line(self):
        """ GCV-44 (KOORDINATION>CORE-284): every CLI takes a frame line by line - BOX and MCAST too """
        for typ in ('BOX', 'MCAST'):
            c, sent, ran = node(typ)
            got = []
            c._exec_input = got.append      # what the state gets (the mock has no BBS for BOX commands)
            c.cli_exec(b'L\rR 5\r')
            self.assertEqual(got, [b'L\r', b'R 5\r'], typ)


class TestNodeLineInput(unittest.TestCase):
    """ TNN (TEST02/03, capture 22.12.): a line runs with its end of line only, pieces wait; BS/DEL edit;
        an over-long line is refused once. Before: every frame of a long line ran on its own. """

    def test_edit_line_bytes(self):
        self.assertEqual(edit_line_bytes(b'Ux\x08\x08\r'), b'\r')
        self.assertEqual(edit_line_bytes(b'MHxyz\x7f\x7f\x7f 5\r'), b'MH 5\r')
        self.assertEqual(edit_line_bytes(b'\x08MH\r\x08\x08PORT\r'), b'MH\rPORT\r')     # never across a CR
        self.assertEqual(edit_line_bytes(b'MH\r'), b'MH\r')

    def test_line_over_several_frames_runs_once(self):
        c, sent, ran = node()
        line = b'MH ' + b'5' * 600 + b'\r'
        for i in range(0, len(line), 256):
            c.cli_exec(line[i:i + 256])
        self.assertEqual(ran, [('MH', ['5' * 600])])
        self.assertNotIn(b'Invalid', b''.join(sent))

    def test_piece_without_end_of_line_waits(self):
        c, sent, ran = node()
        c.cli_exec(b'M')
        c.cli_exec(b'H 3')
        self.assertEqual(ran, [])                               # counter-check: nothing ran yet
        self.assertEqual(sent, [])
        c.cli_exec(b'\rPO')
        self.assertEqual(ran, [('MH', ['3'])])
        c.cli_exec(b'RT\r')
        self.assertEqual(ran, [('MH', ['3']), ('PORT', [])])

    def test_backspace_over_frames(self):
        c, sent, ran = node()
        c.cli_exec(b'MHxyz')
        c.cli_exec(b'\x08\x08\x08\r')
        c.cli_exec(b'Ux\x7f\x7f\r')                              # empty line after editing: nothing runs
        self.assertEqual(ran, [('MH', [])])

    def test_too_long_once_then_dropped_to_end_of_line(self):
        from cli.cli_const import CLI_MAX_LINE_LEN
        c, sent, ran = node()
        for _ in range(100):                                    # no CR at all: memory and answers stay small
            c.cli_exec(b'y' * 256)
        self.assertLessEqual(len(c._node_line_buf), CLI_MAX_LINE_LEN)
        self.assertEqual(b''.join(sent).count(b'Command line too long'), 1)
        c.cli_exec(b'yyy\rMH 2\r')                               # end of the long line, then a good one
        self.assertEqual(ran, [('MH', ['2'])])
        sent.clear()
        c.cli_exec(b'MH ' + b'1' * (CLI_MAX_LINE_LEN + 5) + b'\rPORT\r')
        self.assertIn(b'Command line too long', b''.join(sent))
        self.assertEqual(ran, [('MH', ['2'])])                  # the whole frame went
        c.cli_exec(b'PORT\r')
        self.assertEqual(ran[-1], ('PORT', []))

    def test_many_users_interleaved(self):
        """ 5 users at once, each line in random pieces, frames of the users mixed: every user gets exactly
            his own commands, in order (before: commands of split lines got lost or mangled) """
        import random
        rnd = random.Random(7)
        users = [node() for _ in range(5)]
        plans = []
        for n in range(5):
            data = b''.join(b'MH %d\r' % (n * 100 + i) for i in range(20))
            pieces, i = [], 0
            while i < len(data):
                k = rnd.randint(1, 7)
                pieces.append(data[i:i + k])
                i += k
            plans.append(pieces)
        while any(plans):
            n = rnd.choice([i for i, p in enumerate(plans) if p])
            users[n][0].cli_exec(plans[n].pop(0))
        for n, (c, sent, ran) in enumerate(users):
            self.assertEqual(ran, [('MH', [str(n * 100 + i)]) for i in range(20)], n)
            self.assertEqual(b''.join(sent).count(b'MH-OUT'), 20, n)

    def test_box_and_mcast_hold_a_half_line(self):
        """ GCV-44: BOX and MCAST wait for the end of a line as the NODE does """
        for typ in ('BOX', 'MCAST'):
            c, sent, ran = node(typ)
            got = []
            c._exec_input = got.append
            c.cli_exec(b'L')
            self.assertEqual(c._node_line_buf, b'L', typ)
            self.assertEqual(got, [], typ)
            c.cli_exec(b' 3\r')
            self.assertEqual(got, [b'L 3\r'], typ)

    def test_box_uplink_takes_frames_whole(self):
        """ counter-check p116: on a link the box called, the frame is the other side's output - in one piece,
            never split (and never a 'Max. lines' answer into it) """
        c, sent, ran = node('BOX')
        c._connection.is_incoming_conn = False
        got = []
        c._exec_input = got.append
        frame = b''.join(b'line %d\r' % i for i in range(20))
        c.cli_exec(frame)
        self.assertEqual(got, [frame])
        self.assertEqual(sent, [])


if __name__ == '__main__':
    unittest.main()
