"""TEMP probe of TESTWACHE-207 (removed again): prints what the user sees."""
import sys
import unittest

from cli_states_harness import Pair, BOX_CALL, NODE_CALL

U1, U2, U3 = 'MD1TUA', 'MD1TUB', 'MD1TUC'


class Probe(unittest.TestCase):
    def _run(self, form):
        p = Pair({U1: {'op': 5}, U2: {'op': 0}, U3: {'new': True}}, form)
        out = []
        try:
            s = p.connect(U1, BOX_CALL)
            out.append(('ctext', s.ctext))
            for line in ('OP', 'OP 5', 'H', '', 'A', 'L', 'ECHO hallo', 'SP MD1TUB', 'titel eins', 'zeile 1',
                         'zeile ä', '/EX', 'L', 'R 1', 'MH', 'Q'):
                s.send(line)
                try:
                    out.append((line, s.expect(s.prompt + '|' + r'-->|: ?$|Q\(uit\)', t=8)))
                except AssertionError as ex:
                    out.append((line, 'TIMEOUT ' + str(ex)[-600:]))
                out.append(('st', p.srv_clis()))
            s.wait_gone(10)
            out.append(('rest', s.rest()))
            n = p.connect(U2, NODE_CALL)
            out.append(('node ctext', n.ctext))
            for line in ('H', 'MH', 'OP', 'C ' + BOX_CALL):
                n.send(line)
                try:
                    out.append((line, n.expect(r'\(\d\d:\d\d:\d\d\)>', t=10)))
                except AssertionError as ex:
                    out.append((line, 'TIMEOUT ' + str(ex)[-600:]))
            out.append(('st', p.srv_clis()))
            n.send('Q')
            n.wait_gone(10)
            out.append(('nrest', n.rest()))
            s3 = p.connect(U3, BOX_CALL, ctext_end=r'>\r')
            out.append(('new ctext', s3.ctext))
            s3.send('')
            out.append(('new2', s3.expect(r'\?', t=8)))
            out.append(('st', p.srv_clis()))
            if p.mock:
                out.append(('mock', [(k, l.retries, l.frames_in, l.frames_out) for k, l in p.mock.links.items()]))
        finally:
            sys.stderr.write('\n===== FORM %s\n' % form)
            for k, v in out:
                sys.stderr.write('--- %s\n%r\n' % (k, v))
            sys.stderr.write(p.s.log()[-4000:])
            p.close()

    def test_mock(self):
        self._run('mock')

    def test_real(self):
        self._run('real')


if __name__ == '__main__':
    unittest.main()
