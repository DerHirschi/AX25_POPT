"""PRIO 25 (KOORDINATION>CLI-54): several lines in one frame run line by line, like TNN (NODE CLI)."""
import unittest

from cli.cli_main.cliMain import split_frame_lines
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

    def test_other_types_as_before(self):
        for typ in ('BOX', 'MCAST'):
            c, sent, ran = node(typ)
            c.cli_exec(b'L\rR 5\r')
            self.assertLessEqual(len(ran), 1, typ)


if __name__ == '__main__':
    unittest.main()
