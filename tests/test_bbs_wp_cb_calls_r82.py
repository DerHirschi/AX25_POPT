"""
KOORDINATION>BBS-290 (user question R82: WP bulletins hardly read live). The WP parts took only the ham call
pattern ([A-Z0-9]{1,2}[0-9]...): CB calls with three or more letters before the digit, without a digit or of digits
only were skipped - as call and as home BBS - and a line with a UTF-8 umlaut in name or QTH was dropped whole.
Now a call is 2-6 signs A-Z/0-9 (bbs_submit.CALL_RE, the user DB's valid_call); name and QTH are free text,
mended and spelled out in 7 bit; call, home BBS and zip stay strict. The live forms (only their shape, made up
here with MD<n>xxx calls):
    On 0 X0/X @ X0X.#X.X.X.X zip ? ? ?        On 0 X0/X @ X0.X.X.X zip 0 ? Xx
    On 0 X0/X @ X0.#X.X.X.X zip ? ? ?         On 0 X0/X @ X0X.X.X.X zip 0 Xx XÃ¼x   (UTF-8)
    On 0 X0X/X @ X0X.#X.X.X zip ? X-x.X. ?
"""
import datetime
import unittest

from bbs import bbs_wp as wp
from bbs import bbs_wp_out as wo
from bbs import bbs_wp_server as ws

TODAY = datetime.date(2026, 12, 29)
LIVE_FORMS = [
    ('On 261229 MDXA12/U @ MDXB1A.#TS.SAA.DEU.EU zip ? ? ?', dict(call='MDXA12', haddr='MDXB1A.#TS.SAA.DEU.EU')),
    ('On 261229 MDXA12/U @ MDXB12.TS.DEU.EU zip 12345 ? Ort',
     dict(call='MDXA12', haddr='MDXB12.TS.DEU.EU', zip='12345', qth='Ort')),
    ('On 261229 MDXA12/U @ MDXB12.#TS.SAA.DEU.EU zip ? ? ?', dict(call='MDXA12', haddr='MDXB12.#TS.SAA.DEU.EU')),
    ('On 261229 MDXA12/U @ MDXB1A.TS.DEU.EU zip 12345 Hans M\xc3\xbcnchen',
     dict(call='MDXA12', haddr='MDXB1A.TS.DEU.EU', zip='12345', name='Hans', qth='Muenchen')),
    ('On 261229 MDX1AB/U @ MDXB1A.#TS.DEU.EU zip ? H-p.M. ?', dict(call='MDX1AB', haddr='MDXB1A.#TS.DEU.EU',
                                                                   name='H-p.M.')),
]


class CbCalls(unittest.TestCase):
    def test_live_forms_are_read(self):
        for line, want in LIVE_FORMS:
            with self.subTest(line=line):
                what, row = wp.parse_line(line, TODAY)
                self.assertEqual(what, 'row')
                self.assertEqual({k: row[k] for k in want}, want)
                self.assertNotIn('name' if 'name' not in want else 'x', row)

    def test_bytes_mail_of_the_live_forms(self):
        text = '\r'.join(line for line, _w in LIVE_FORMS).encode('latin-1')
        res = wp.parse(text, TODAY)
        self.assertEqual((len(res.rows), res.skipped), (5, 0))

    def test_cb_shapes(self):
        for call in ('MDXYZ', '12345', 'MDXXX1', 'MD2BBS', '1AB', 'AB'):
            with self.subTest(call=call):
                what, row = wp.parse_line(f'On 261229 {call}/U @ {call}.#TS.DEU.EU zip 1 A B', TODAY)
                self.assertEqual((what, row['call'], row['haddr']), ('row', call, f'{call}.#TS.DEU.EU'))

    def test_counter_still_strict(self):
        for bad in ('MDXYZAB', 'M', 'MD/X1', 'MDX\xc4B', 'mdxa12'):
            with self.subTest(call=bad):
                self.assertEqual(wp.parse_line(f'On 261229 {bad}/U @ MD2BBS zip 1 A B', TODAY), ('skip', None))
        for haddr in ('MDXYZAB.#TS', 'MDX\xc4B.#TS', 'MD2BBS..EU'):
            with self.subTest(haddr=haddr):
                self.assertEqual(wp.parse_line(f'On 261229 MDXA12/U @ {haddr} zip 1 A B', TODAY), ('skip', None))
        self.assertEqual(wp.parse_line('On 261229 MDXA12/U @ MD2BBS zip 1\xe4 A B', TODAY), ('skip', None))
        self.assertEqual(wp.parse_line('On 261229 MDXA12/U @ MD2BBS zip 1 A\x85B', TODAY), ('skip', None))

    def test_queries_of_cb_calls(self):
        self.assertEqual(wp.parse('MDXYZ ?\r12345 ?\r', TODAY).queries, ['MDXYZ', '12345'])
        self.assertEqual(ws.parse_request('MDXYZ ?\r12345 ?\r'), ['MDXYZ', '12345'])

    def test_name_with_latin1_and_utf8(self):
        for name in (b'J\xfcrgen', b'J\xc3\xbcrgen'):
            with self.subTest(name=name):
                res = wp.parse(b'On 261229 MDXA12/U @ MD2BBS zip 1 ' + name + b' B', TODAY)
                self.assertEqual(res.rows[0]['name'], 'Juergen')


class OutAndServer(unittest.TestCase):
    ROW = dict(call='MDXA12', haddr='MDXB1A.#TS.DEU.EU', zip='12345', name='Jürgen', qth='München',
               changed_date=datetime.date(2026, 12, 28))

    def test_out_line_of_a_cb_call_reads_back(self):
        line = wo.wp_line(self.ROW)
        self.assertEqual(line, 'On 261228 MDXA12/U @ MDXB1A.#TS.DEU.EU zip 12345 Juergen Muenchen')
        self.assertEqual(wp.parse_line(line, TODAY)[1]['call'], 'MDXA12')
        self.assertEqual(wo.wp_line(dict(self.ROW, call='12345'))[:20], 'On 261228 12345/U @ ')

    def test_server_answer_spells_out(self):
        row = dict(self.ROW, changed_date=1798416000)
        line = ws.wp_line(row)
        self.assertIn(' MDXA12 @ MDXB1A.#TS.DEU.EU zip 12345 Juergen Muenchen', line)
        self.assertEqual(wp.parse_answer(line + '\r', TODAY).rows[0]['name'], 'Juergen')


if __name__ == '__main__':
    unittest.main()
