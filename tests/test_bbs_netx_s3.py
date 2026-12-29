"""NETX S3 (bbs_netx.md 3.10, SECURITY>BBS-104): bbs/bbs_netx.py - build, parse, check, seq store.
Invented calls (MD<n>xxx) and keys only."""
import cli  # noqa: F401  (import order)
import json
import logging
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from bbs import bbs_netx as nx

NOW = 1798761600.0              # 2027-01-01T00:00Z
GEN = nx.gen_text(NOW - 3600)
KEY = bytes.fromhex('00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff')
OTHER = bytes.fromhex('ff' * 32)


def head(**kw):
    h = dict(call='MD2BBS', bbs='MD2BBS.#AB.DEU.EU', sw='PoPT/2.127.90', kind='routes', seq='1k2', gen=GEN)
    h.update(kw)
    return h


ROWS = [('r.1', 'MD3BBS,B,MD3BBS,1,0,42'), ('r.2', '#CD.DEU.EU,R,MD3BBS,3,2,17')]


def block(text):
    res, b = nx.parse(text)
    assert res == 'ok', (res, b)
    return b


def lines_of(text):
    return text.split('\n')


def _put(ls, k, v):
    keys = [x.split('=')[0] for x in ls]
    if k in keys:
        ls[keys.index(k)] = f'{k}={v}'
    else:
        ls.insert(keys.index('gen') + 1, f'{k}={v}')


def rebuild(text, change):
    """ a block with its lines changed by change(list) and lines/crc made right again (only one fault) """
    ls = lines_of(text)[1:-1]
    change(ls)
    body = [x for x in ls if not x.startswith(('lines=', 'crc=', 'sig='))]
    body.append(f'lines={len(body)}')
    body.append(f'crc={nx.checksum(body)}')
    return '\n'.join([nx.BEGIN] + body + [nx.END])


class TestBuildParse(unittest.TestCase):
    def test_round_trip(self):
        for kind, rows in (('routes', ROWS), ('links', [('l.1', 'MD3BBS,F,R,1,98,0')]), ('udb', []),
                           ('ask', [])):
            for part in ('', '1/1', '3/8'):
                h = head(kind=kind, **({'part': part} if part else {}))
                if kind == 'ask':
                    h['want'] = 'routes,links'
                b = block(nx.build(h, rows))
                self.assertEqual(b['head'], h)
                self.assertEqual(b['rows'], rows)
                self.assertEqual(b['sig'], '')

    def test_spec_example_shape(self):
        text = nx.build(head(part='1/2'), ROWS + [('r.3', 'MD4FBB,B,MD7NOD,2,5,3')], key=KEY)
        ls = lines_of(text)
        self.assertEqual(ls[1], 'fmt=POPT-NETX/1')
        self.assertEqual([x.split('=')[0] for x in ls[-4:-1]], ['lines', 'sig', 'crc'])
        self.assertEqual(ls[-4], 'lines=11')

    def test_normalizing(self):
        text = nx.build(head(), ROWS, key=KEY)
        messy = '\r\n'.join(x + '  ' for x in lines_of(text)).replace('r.1', '\r\n\r\n r.1')
        a, b = block(text), block(messy)
        self.assertEqual((a['crc'], a['sig']), (b['crc'], b['sig']))
        self.assertEqual(nx.check(b, 'MD2BBS.#AB.DEU.EU', 'MD2BBS', 'MD1BBS', KEY), ('ok', True))

    def test_build_refuses(self):
        for bad in (dict(call='md2bbs'), dict(call='host.example'), dict(bbs='MD9XXX.#AB.DEU.EU'),
                    dict(seq='1K2'), dict(seq='01k2'), dict(part='9/8'), dict(part='3/2'),
                    dict(gen='2026-02-30T10:00Z'), dict(sw='FBB/7')):
            with self.assertRaises(ValueError, msg=bad):
                nx.build(head(**bad), ROWS)
        with self.assertRaises(ValueError):
            nx.build(head(), [('l.1', 'x')])                       # row of another kind
        with self.assertRaises(ValueError):
            nx.build(head(), [('r.1', 'a b')])
        with self.assertRaises(ValueError):
            nx.build(head(), [(f'r.{i}', 'MD3BBS,B,MD3BBS,1,0,42') for i in range(1, 201)])   # > 200 lines
        with self.assertRaises(ValueError):
            nx.build(head(), ROWS, tail='UDS1 DATA')                # SOLL 2: tail only for udb

    def test_none_unsupported(self):
        self.assertEqual(nx.parse('hello'), ('none', None))
        self.assertEqual(nx.parse(None), ('none', None))
        self.assertEqual(nx.parse(' ' * (nx.MAIL_MAX + 1) + nx.build(head(), ROWS))[0], 'none')
        v2 = nx.build(head(), ROWS).replace('POPT-NETX/1', 'POPT-NETX/2')
        self.assertEqual(nx.parse(v2), ('unsupported', 'POPT-NETX/2'))
        self.assertEqual(nx.parse(rebuild(nx.build(head(), ROWS),
                                          lambda ls: ls.__setitem__(0, 'fmt=POPT-NETX/1.3')))[0], 'ok')

    def damaged(self, text):
        res, why = nx.parse(text)
        self.assertEqual(res, 'damaged', why)
        return why

    def test_damaged_each(self):
        good = nx.build(head(), ROWS)
        self.assertEqual(self.damaged(good + '\n' + good), 'not exactly one block')
        self.assertEqual(self.damaged(good.replace('r.1=', 'r.1 =')), 'bad line')
        self.assertEqual(self.damaged(rebuild(good, lambda ls: ls.append('r.1=x'))), 'bad line')   # twice
        self.assertEqual(self.damaged(good.replace('call=', 'sig=a_b\ncall=')), 'bad line')
        self.assertEqual(self.damaged(rebuild(good, lambda ls: ls.append('note=a_b'))), 'bad line')  # '_'
        self.assertEqual(self.damaged(rebuild(good, lambda ls: ls.insert(0, ls.pop(1)))), 'no fmt')
        for k, v in (('call', 'HOST1X.EX'), ('call', 'MD2BBS-1'), ('seq', '1K2'), ('seq', '01k2'),
                     ('part', '9/8'), ('gen', '2026-02-30T10:00Z'), ('bbs', 'MD9XXX.#AB')):
            txt = rebuild(good, lambda ls: _put(ls, k, v))
            self.assertIn(self.damaged(txt), (f'bad {k}', 'bad line', 'bad bbs'), (k, v))
        self.assertEqual(self.damaged(rebuild(good, lambda ls: ls.append('l.1=MD3BBS,F,R,1,98,0'))),
                         'row of another kind')
        self.assertEqual(self.damaged(rebuild(good, lambda ls: ls.append('r.401=x'))), 'row index')
        self.assertEqual(self.damaged(good.replace('lines=9', 'lines=10')), 'lines')
        self.assertEqual(self.damaged(good.replace('MD3BBS,1,0,42', 'MD3BBS,1,0,43')), 'crc')
        self.assertEqual(self.damaged(good + '\nUDS1 DATA MD2BBS x'), 'text after end')     # SOLL 2
        udb = nx.build(head(kind='udb'), (), tail='UDS1 DATA MD2BBS 1 r=MD1BBS')
        self.assertEqual(block(udb)['tail'], 'UDS1 DATA MD2BBS 1 r=MD1BBS')

    def test_fixed_places(self):
        """ SECURITY>BBS-105 SOLL: sig, lines and fmt only at their places """
        signed = nx.build(head(), ROWS, key=KEY)
        ls = lines_of(signed)[1:-1]
        sig = ls.pop(-2)
        ls.insert(3, sig)
        ls[-1] = f'crc={nx.checksum(ls[:-1])}'
        self.assertEqual(self.damaged('\n'.join([nx.BEGIN] + ls + [nx.END])), 'sig out of place')
        good = nx.build(head(), ROWS)
        ls = lines_of(good)[1:-1]
        ls.insert(2, 'fmt=POPT-NETX/1')                          # fmt twice
        self.assertEqual(self.damaged('\n'.join([nx.BEGIN] + ls + [nx.END])), 'bad line')
        ls = lines_of(good)[1:-1]
        ls.insert(2, ls.pop(-2))                                 # lines in the middle, crc made right
        ls[-1] = f'crc={nx.checksum(ls[:-1])}'
        self.assertIn(self.damaged('\n'.join([nx.BEGIN] + ls + [nx.END])), ('no lines', 'lines out of place'))

    def test_empty_key_refused(self):
        for key in (b'', bytearray(), 'text'):
            with self.assertRaises(ValueError):
                nx.build(head(), ROWS, key=key)

    def test_order_earlier_fault_wins(self):
        """ a bad field type and a wrong crc: the field type (2.3 order) """
        good = nx.build(head(), ROWS)
        txt = good.replace('call=MD2BBS', 'call=md2bbs').replace('bbs=MD2BBS', 'bbs=md2bbs')
        self.assertIn(self.damaged(txt), ('bad call', 'bad line'))
        self.assertEqual(self.damaged(good.replace('lines=9', 'lines=10').replace('42', '43')), 'lines')

    def test_unknown_key_ignored(self):
        txt = rebuild(nx.build(head(), ROWS), lambda ls: ls.append('x.future=1'))
        self.assertEqual(block(txt)['rows'], ROWS)


class TestCheck(unittest.TestCase):
    def chk(self, text, sender='MD2BBS.#AB.DEU.EU', lowest='MD2BBS', own='MD1BBS', key=None, expected=False):
        return nx.check(block(text), sender, lowest, own, key, expected)

    def test_origin(self):
        t = nx.build(head(), ROWS)
        self.assertEqual(self.chk(t), ('ok', False))
        self.assertEqual(self.chk(t, sender='MD9XXX.#AB.DEU.EU'), ('foreign', False))
        self.assertEqual(self.chk(t, lowest='MD6MID'), ('foreign', False))
        self.assertEqual(self.chk(t, own='MD2BBS'), ('foreign', False))

    def test_signature_table(self):
        signed, plain = nx.build(head(), ROWS, key=KEY), nx.build(head(), ROWS)
        self.assertEqual(self.chk(signed, key=KEY), ('ok', True))
        self.assertEqual(self.chk(signed, key=OTHER), ('signature', False))
        self.assertEqual(self.chk(plain, key=KEY), ('signature', False))
        self.assertEqual(self.chk(plain, expected=True), ('signature', False))          # F2
        self.assertEqual(self.chk(signed, expected=True), ('signature', False))
        self.assertEqual(self.chk(plain), ('ok', False))
        self.assertEqual(self.chk(signed), ('ok', False))                                # F3: unsigned

    def test_signature_covers_rows_and_prefix(self):
        """ a row changed under the old sig (crc made right): signature; a UDS1 signature never fits """
        signed = nx.build(head(), ROWS, key=KEY)
        ls = lines_of(signed)[1:-1]
        ls[ls.index('r.1=MD3BBS,B,MD3BBS,1,0,42')] = 'r.1=MD3BBS,B,MD6EVL,1,0,42'
        ls[-1] = f'crc={nx.checksum(ls[:-1])}'
        forged = '\n'.join([nx.BEGIN] + ls + [nx.END])
        self.assertEqual(self.chk(forged, key=KEY), ('signature', False))
        from UserDB.sync import uds1
        b = block(signed)
        self.assertEqual(nx._sign(KEY, b['signed_lines']), b['sig'])
        self.assertNotEqual(uds1.sign(KEY, '\n'.join(b['signed_lines']).encode()), b['sig'])

    def test_wrong_sig_never_logged(self):
        signed = nx.build(head(), ROWS, key=KEY)
        sig = block(signed)['sig']
        with mock.patch.object(nx.BBS_LOG, 'warning') as w, mock.patch.object(nx.BBS_LOG, 'info') as i:
            self.chk(signed, key=OTHER)
        self.assertNotIn(sig, str(w.call_args_list) + str(i.call_args_list))


class TestSeq(unittest.TestCase):
    def test_seq36(self):
        self.assertEqual(nx.seq36(0), '0')
        self.assertEqual(nx.seq36(int('1k2', 36)), '1k2')
        self.assertEqual(nx.seq36(nx.SEQ_MAX), 'zzzz')
        for bad in (-1, nx.SEQ_MAX + 1, True):
            with self.assertRaises(ValueError):
                nx.seq36(bad)
        for bad in ('01k2', '1K2', '', 'zzzzz', '1-2'):
            self.assertIsNone(nx.seq_value(bad), bad)

    def test_bid(self):
        self.assertEqual(nx.bid(int('1k2', 36), 2, 'MD2BBS'), 'N01K22MD2BBS')
        self.assertLessEqual(len(nx.bid(nx.SEQ_MAX, 8, 'MD2BBS')), 12)
        with self.assertRaises(ValueError):
            nx.bid(1, 9, 'MD2BBS')


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_netx_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = [NOW]
        self.store = nx.SeqStore(self.dir, clock=lambda: self.clock[0])

    def part(self, seq='1k2', part='1/1', call='MD2BBS', kind='routes', rows=ROWS, gen=GEN):
        return block(nx.build(head(seq=seq, part=part, call=call, bbs=f'{call}.#AB.DEU.EU', kind=kind,
                                   gen=gen), rows))

    def test_stale(self):
        for gen in (nx.gen_text(NOW - 15 * 86400), nx.gen_text(NOW + 3 * 86400)):
            self.assertEqual(self.store.take(self.part(gen=gen), True), ('stale', set()))
        self.assertEqual(self.store.known('MD2BBS'), {})

    def test_signed_replay(self):
        self.assertEqual(self.store.take(self.part(part='1/2'), True), ('ok', {'signed'}))
        self.assertEqual(self.store.take(self.part(part='2/2'), True), ('ok', {'signed'}))
        self.assertEqual(self.store.take(self.part(part='2/2'), True), ('replay', set()))
        self.assertEqual(self.store.take(self.part(seq='1k1'), True), ('replay', set()))
        self.assertEqual(self.store.take(self.part(seq='1k3'), True), ('ok', {'signed'}))

    def test_unsigned_rules(self):
        self.assertEqual(self.store.take(self.part(), False), ('ok', set()))
        self.assertEqual(self.store.take(self.part(), False), ('duplicate', set()))
        other = self.part(rows=[('r.1', 'MD5BBS,B,MD5BBS,1,0,9')])
        self.assertEqual(self.store.take(other, False), ('ok', {'replay'}))
        self.assertEqual(self.store.take(self.part(seq='1k0'), False), ('ok', {'replay'}))
        self.assertEqual(self.store.known('MD2BBS')['kinds']['routes']['seq'], int('1k2', 36))   # never lowered
        self.assertEqual(self.store.take(self.part(seq='1k3'), False), ('ok', set()))     # the 3rd run today
        self.assertEqual(self.store.take(self.part(seq='1k4'), False), ('rate', set()))

    def test_part_count_of_the_run(self):
        """ SECURITY>BBS-105 KANN: a part with another n than the stored run is damaged, nothing noted """
        self.store.take(self.part(part='1/2'), True)
        self.assertEqual(self.store.take(self.part(part='3/4'), True), ('damaged', set()))
        self.assertEqual(self.store.take(self.part(part='2/2'), True), ('ok', {'signed'}))

    def test_jump_suspicious(self):
        self.store.take(self.part(), False)
        jump = nx.seq36(int('1k2', 36) + 1001)
        self.assertEqual(self.store.take(self.part(seq=jump), False), ('ok', {'suspicious'}))

    def test_rate_counts_accepted_runs_only(self):
        self.assertEqual(self.store.take(self.part(gen=nx.gen_text(NOW - 20 * 86400)), True)[0], 'stale')
        for n in range(3):
            self.assertEqual(self.store.take(self.part(seq=nx.seq36(10 + n), part='1/2'), True)[0], 'ok')
            self.assertEqual(self.store.take(self.part(seq=nx.seq36(10 + n), part='2/2'), True)[0], 'ok')
        self.assertEqual(self.store.take(self.part(seq=nx.seq36(20)), True), ('rate', set()))
        self.assertEqual(self.store.take(self.part(seq=nx.seq36(20), kind='links', rows=()), True)[0], 'ok')
        self.clock[0] = NOW + 86400
        self.assertEqual(self.store.take(self.part(seq=nx.seq36(20), gen=nx.gen_text(NOW + 80000)), True)[0],
                         'ok')

    def test_signed_sender_never_pushed_out(self):
        """ SOLL 1: 500 unsigned senders fill the store, the signed one stays and its old run is replay """
        self.store.take(self.part(), True)
        with mock.patch.object(nx, 'SENDERS_MAX', 20):
            for n in range(60):
                call = f'MD{n // 26 + 3}{chr(65 + n % 26)}X'
                self.clock[0] = NOW + n
                self.store.take(self.part(call=call), False)
            self.assertIn('signed', str(self.store.known('MD2BBS')))
            self.assertEqual(self.store.take(self.part(), True), ('replay', set()))
            self.assertEqual(len(self.store._data['senders']), 20)
            self.assertIn('MD5HX', self.store._data['senders'])        # the newest unsigned are kept

    def test_keyed_sender_protected_even_unsigned_last(self):
        self.store.take(self.part(), False, has_key=False)
        self.store.take(self.part(call='MD2KEY'), False, has_key=True)
        with mock.patch.object(nx, 'SENDERS_MAX', 2):
            self.store.take(self.part(call='MD3NEW'), False)
        self.assertEqual(sorted(self.store._data['senders']), ['MD2KEY', 'MD3NEW'])

    def test_file(self):
        self.store.take(self.part(), True)
        self.assertTrue(self.store.save(force=True))
        path = os.path.join(self.dir, nx.FILE_NAME)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o077, 0)
        self.store.take(self.part(seq='1k3'), True)
        self.assertFalse(self.store.save())                                 # within a minute
        self.clock[0] = NOW + 61
        self.assertTrue(self.store.save())
        again = nx.SeqStore(self.dir, clock=lambda: NOW + 62)
        self.assertEqual(again.take(self.part(seq='1k3'), True), ('replay', set()))      # over a restart
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith('.netx_seq')], [])

    def test_broken_file_bad(self):
        path = os.path.join(self.dir, nx.FILE_NAME)
        for raw in ('{', '[]', json.dumps({'v': 1, 'own': 0, 'senders': {'host.x': {}}}),
                    json.dumps({'v': 2, 'own': 0, 'senders': {}})):
            with open(path, 'w') as f:
                f.write(raw)
            with self.assertLogs('BBS', logging.WARNING):
                got = nx.SeqStore(self.dir, clock=lambda: NOW)
            self.assertEqual(got.known('MD2BBS'), {})
            self.assertTrue(os.path.exists(path + '.bad'))

    def test_next_seq_stored_before_use_and_end(self):
        self.assertEqual(self.store.next_seq(), 1)
        self.assertEqual(nx.SeqStore(self.dir, clock=lambda: NOW).next_seq(), 2)
        self.store._data['own'] = nx.SEQ_MAX
        self.assertIsNone(self.store.next_seq())
        with mock.patch.object(self.store, 'save', return_value=False):
            self.store._data['own'] = 5
            self.assertIsNone(self.store.next_seq())
            self.assertEqual(self.store._data['own'], 5)


if __name__ == '__main__':
    unittest.main()
