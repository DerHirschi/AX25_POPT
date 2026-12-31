"""KOORDINATION>BBS-295 (user, a foreign sysop's proposal checked on the mails): a box that writes TWO R: lines one
under the other when it makes a mail (BCM / obcm: 'R:.../0731z @:<BOX> [place] $:<BID>' and right under it
'R:.../0731z @:<BOX> [place] obcm...') was reported as a forward loop (B3). The same call twice in a row is one;
only the same call with other boxes between is a loop - in B3, the pair state 'loop' (which bbs_netx_auto reads)
and the paths read from fwdPaths (rows learned before R79, when learning did not squeeze yet; no migration).
Invented calls (MD<n>xxx) only."""
import time
import unittest

from bbs import fwd_route_data as frd
from core.route_audit import rules as rl
from core.statistics import bbs_routes_provider as br

NOW = float(int(time.time()))
H = 3600.0
OWN = 'MD0BBS'
ORIGIN = 'MD5ITA'


def path(flow, seen, **more):
    """ a learned path from the mail flow (origin first) - stored neighbour first, as fwdPaths """
    item = {'path': list(reversed(flow)), 'dest': flow[0], 'seen': seen}
    item.update(more)
    return item


def source(*paths):
    return {'own': OWN, 'paths': list(paths),
            'partners': {'MD2BBB': {'configured': True, 'port_id': 1, 'last_ts': NOW - H, 'last_ok': True}}}


def b3(src):
    return rl.rule_b3({'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': src}}}, NOW, {})


def pairs(src):
    return br.analyse(src, NOW, rl.settings({}))['pairs']


class TestTwiceInARow(unittest.TestCase):
    def test_origin_stamped_twice_is_no_loop(self):
        """ the user's case: the origin box with its two R: lines at the bottom of the path """
        src = source(path([ORIGIN, ORIGIN, 'MD3CCC', 'MD2BBB'], NOW - H, hops=4))
        self.assertEqual(b3(src), [])
        self.assertEqual({p['state'] for p in pairs(src)} & {'loop'}, set())
        self.assertEqual(br.twice(src['paths'][0]['path']), [])
        self.assertFalse(br.is_loop(src['paths'][0]['path']))

    def test_hops_of_the_squeezed_path(self):
        """ the stamp twice is one hop (B2 'too long' must not count it) """
        (p,) = br.norm_paths(source(path([ORIGIN, ORIGIN, 'MD3CCC', 'MD2BBB'], NOW - H, hops=4)))
        self.assertEqual((p['path'], p['hops'], p['via'], p['dest']), (['MD2BBB', 'MD3CCC', ORIGIN], 3, 'MD2BBB',
                                                                       ORIGIN))

    def test_a_box_twice_in_a_row_in_the_middle(self):
        src = source(path([ORIGIN, 'MD3CCC', 'MD3CCC', 'MD2BBB'], NOW - H))
        self.assertEqual(b3(src), [])

    def test_counter_a_b_a_is_still_a_loop(self):
        """ counter check: the same box with another between stays B3 """
        src = source(path([ORIGIN, 'MD3CCC', ORIGIN, 'MD2BBB'], NOW - H))
        (sug,) = b3(src)
        self.assertEqual(sug.rule, 'B3')
        self.assertEqual(br.twice(src['paths'][0]['path']), [ORIGIN])
        self.assertIn('loop', {p['state'] for p in pairs(src)})

    def test_counter_twice_in_a_row_and_a_real_loop(self):
        src = source(path([ORIGIN, ORIGIN, 'MD3CCC', ORIGIN, 'MD2BBB'], NOW - H))
        self.assertEqual(len(b3(src)), 1)
        self.assertEqual(br.twice(src['paths'][0]['path']), [ORIGIN])

    def test_squeeze(self):
        self.assertEqual(br.squeeze(['A', 'A', 'B', 'B', 'A']), ['A', 'B', 'A'])
        self.assertEqual(br.squeeze([]), [])


class TestThreeLiveForms(unittest.TestCase):
    """ KOORDINATION>BBS-297 (2300 mails of a live box counted, anonymised): 17 mails with one box twice in a row -
        the stamp and the software line (same BID, same time), a box that sent it again (same BID, 13 min later)
        and a copy (CP) with the original's line under its own (two BIDs of the same box). All three are once """

    def hops(self, lines):
        from bbs.bbs_fnc import get_pathlist_fm_header
        return get_pathlist_fm_header(lines)

    def check(self, lines):
        calls = self.hops(lines)
        src = source({'path': calls, 'dest': calls[-1], 'seen': NOW - H})
        self.assertEqual(b3(src), [], lines)
        self.assertEqual(br.twice(calls), [], lines)

    def test_same_bid_same_time(self):
        self.check(['R:261230/0731Z @:MD2BBB.#SAW.SAA.DEU.EU #:4711 [Ort] $:4711_MD5ITA',
                    'R:261230/0731z @:MD5ITA.#ROM.ITA.EU [Roma] $:4711_MD5ITA',
                    'R:261230/0731z @:MD5ITA.#ROM.ITA.EU [Roma] obcm1.08'])

    def test_same_bid_other_time(self):
        self.check(['R:261230/1341Z @:MD2BBB.#SAW.SAA.DEU.EU #:4712 $:A0002_MD6RLP',
                    'R:261230/1341Z @:MD6RLP.#MZ.RLP.DEU.EU #:000815 $:A0002_MD6RLP',
                    'R:261230/1328Z @:MD6RLP.#MZ.RLP.DEU.EU #:000815 $:A0002_MD6RLP'])

    def test_two_bids_of_the_same_box_cp(self):
        self.check(['R:261228/0912Z @:MD2BBB.#SAW.SAA.DEU.EU #:001568 $:A0001W',
                    'R:261228/0912Z @:MD2BBB.#SAW.SAA.DEU.EU #:001567 $:A0001V'])

    def test_counter_other_box_between(self):
        calls = self.hops(['R:261230/0731Z @:MD2BBB.#SAW.SAA.DEU.EU $:1_MD5ITA',
                           'R:261230/0730Z @:MD3CCC.#SAW.SAA.DEU.EU $:1_MD5ITA',
                           'R:261230/0729Z @:MD2BBB.#SAW.SAA.DEU.EU $:1_MD5ITA'])
        self.assertEqual(br.twice(calls), ['MD2BBB'])


class TestCopyHasItsOwnBlock(unittest.TestCase):
    """ KOORDINATION>BBS-297 (CP copies of the own box): the copy is a new mail with its own BID; FBB starts such a
        mail with its own stamp - it took the original's R: line (and its BID) along """

    def copy_of(self, original):
        from types import SimpleNamespace
        from bbs.bbs_main import BBS
        made = []
        fake = SimpleNamespace(
            _logTag='T ', _port_handler=SimpleNamespace(get_userDB=lambda: SimpleNamespace(
                get_PRmail=lambda call: f'{call}@MD3CCC.#SAW.SAA.DEU.EU')),
            new_msg=lambda m: made.append(dict(m)) or 9,
            add_cli_msg_to_fwd_by_id=lambda mid, cc_check=False: ['A0001W'])
        BBS._cc_msg(fake, original, 'MD4DDD')
        self.assertEqual(len(made), 1)
        return made[0]

    def original(self):
        from bbs.bbs_constant import GET_MSG_STRUC
        msg = GET_MSG_STRUC()
        msg.update({'mid': 7, 'bid_mid': 'A0001V', 'sender': 'MD2AAA', 'sender_bbs': 'MD2BBB.#SAW.SAA.DEU.EU',
                    'receiver': 'SYSOP', 'recipient_bbs': 'MD2BBB.#SAW.SAA.DEU.EU', 'subject': 'Test',
                    'msg': b'Hello', 'path': ['R:261228/0912Z @:MD2BBB.#SAW.SAA.DEU.EU #:001567 $:A0001V'],
                    'header': b'Test\r\nR:261228/0912Z @:MD2BBB.#SAW.SAA.DEU.EU #:001567 $:A0001V\r\n\r\n'})
        return msg

    def test_copy_starts_without_the_originals_lines(self):
        cp = self.copy_of(self.original())
        self.assertEqual((cp['path'], cp['header']), ([], b''))
        self.assertTrue(cp['subject'].startswith('CP SYSOP: '))
        self.assertIn(b'Original to SYSOP@', cp['msg'])                 # the text still names the original

    def test_built_header_has_one_r_line(self):
        from bbs.bbs_fnc import build_msg_header
        cp = self.copy_of(self.original())
        cp.update({'mid': 8, 'bid_mid': 'A0001W'})
        head = build_msg_header(cp, 'MD2BBB.#SAW.SAA.DEU.EU')['header']
        self.assertEqual(head.count(b'R:'), 1)
        self.assertIn(b'$:A0001W', head)
        self.assertNotIn(b'A0001V', head)


class TestStoredRows(unittest.TestCase):
    """ rows of fwdPaths learned before R79 keep 'MD5ITA>MD5ITA': read squeezed, nothing migrated """

    class Db:
        def __init__(self, rows):
            self.rows = rows

        def bbs_get_fwdPaths(self):
            return self.rows

    def row(self, stored):
        return (stored, ORIGIN, stored.split('>')[0], len(stored.split('>')), 'ITA', 'EU', '', '', '', '',
                '2026-12-30 07:31:00')

    def test_old_row_read_squeezed(self):
        (p,) = frd._paths(self.Db([self.row(f'MD2BBB>MD3CCC>{ORIGIN}>{ORIGIN}')]), OWN)
        self.assertEqual(p['path'], ['MD2BBB', 'MD3CCC', ORIGIN])
        self.assertFalse(p['loop'])

    def test_counter_old_row_with_a_real_loop(self):
        (p,) = frd._paths(self.Db([self.row(f'MD2BBB>{ORIGIN}>MD3CCC>{ORIGIN}')]), OWN)
        self.assertEqual(br.twice(p['path']), [ORIGIN])


if __name__ == '__main__':
    unittest.main()
