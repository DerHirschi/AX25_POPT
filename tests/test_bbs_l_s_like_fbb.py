""" B3 (DEV-Koordination 22.12.): 'L' and 'S' at the box like FBB/OpenBCM.
    L lists own PN and bulletins since the last L; S sends a PN to a call, otherwise a bulletin. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest.mock import MagicMock

from bbs.bbs_main import BBS
from cli_fake import make_cli, resolve


def _row(mid, typ='B'):
    # MSGID, size, to_call, to_bbs, from_call, time, subject, new, BID, typ (bbs_get_ll)
    return (mid, 100, 'ALL', 'EU', 'MD2ABC', '2026-12-22 10:11:12', f'S{mid}', 0, f'{mid}_MD1BBS', typ)


class _Bbs:
    """ only get_l_since_last of the real BBS, on a fake DB """
    def __init__(self, rows):
        self.bbs = BBS.__new__(BBS)
        self.bbs._db = MagicMock()
        self.bbs._db.bbs_get_ll.return_value = rows
        self.bbs._last_l = {}
        import threading
        self.bbs._last_l_lock = threading.Lock()


class TestLSinceLast(unittest.TestCase):

    def test_second_l_lists_only_newer(self):
        b = _Bbs([_row(12), _row(11, 'P'), _row(10)])
        self.assertEqual([r[0] for r in b.bbs.get_l_since_last('MD2DEF')], [12, 11, 10])
        self.assertEqual(b.bbs.get_l_since_last('MD2DEF'), [])
        b.bbs._db.bbs_get_ll.return_value = [_row(14), _row(13), _row(12)]
        self.assertEqual([r[0] for r in b.bbs.get_l_since_last('MD2DEF-3')], [14, 13])    # base call

    def test_mark_per_call(self):
        b = _Bbs([_row(5)])
        b.bbs.get_l_since_last('MD2DEF')
        self.assertEqual(len(b.bbs.get_l_since_last('MD3GHI')), 1)

    def test_guest_mark_by_own_call(self):
        b = _Bbs([_row(5)])
        b.bbs.get_l_since_last('-', 'MD2DEF')
        b.bbs._db.bbs_get_ll.assert_called_with('-')                 # no PN of the claimed call
        self.assertEqual(b.bbs.get_l_since_last('-', 'MD2DEF'), [])
        self.assertEqual(len(b.bbs.get_l_since_last('-', 'MD3GHI')), 1)


class TestResolve(unittest.TestCase):

    def test_l_and_s_resolve(self):
        c, _ = make_cli('BOX')
        for typed, cmd in (('L', 'L'), ('S', 'S'), ('LB', 'LB'), ('LN', 'LN'), ('LL', 'LL'), ('LM', 'LM'),
                           ('SP', 'SP'), ('SB', 'SB'), ('SR', 'SR'), ('R', 'R'), ('K', 'K'),
                           ('LOC', 'LOC'), ('LINFO', 'LINFO'), ('SYS', 'SYS'), ('LANG', 'LANG')):
            with self.subTest(typed=typed):
                self.assertEqual(resolve(c, typed), cmd)

    def test_rights_follow_ll_sp_sb(self):
        c, _ = make_cli('BOX', allowed=['LB', 'R'])
        allowed = c.get_allowed_cmds()
        self.assertNotIn('L', allowed)
        self.assertNotIn('S', allowed)
        c, _ = make_cli('BOX', allowed=['LB', 'R', 'L', 'S'])     # listed in a stored table, but no LL/SP/SB
        self.assertFalse({'L', 'S'} & set(c.get_allowed_cmds()))
        c, _ = make_cli('BOX', allowed=['LL', 'SB'])
        allowed = c.get_allowed_cmds()
        self.assertEqual(allowed[:2], ['L', 'S'])


class TestS(unittest.TestCase):

    def _s(self, addr, allowed=('SP', 'SB', 'LL')):
        c, _ = make_cli('BOX', allowed=list(allowed))
        c._cmd_box_sp = MagicMock(return_value='SP')
        c._cmd_box_sb = MagicMock(return_value='SB')
        c._parameter = [w.encode() for w in addr.split(' ')] if addr else []
        return c._cmd_box_s()

    def test_call_is_pn_else_bulletin(self):
        for addr, cmd in (('MD2DEF', 'SP'), ('md2def @ MD1BBS', 'SP'), ('MD2DEF-7@MD1BBS.#TST.DEU.EU', 'SP'),
                          ('ALL@EU', 'SB'), ('TEST @ WW', 'SB'), ('', 'SP')):
            with self.subTest(addr=addr):
                self.assertEqual(self._s(addr), cmd)

    def test_only_with_that_right(self):
        self.assertNotIn('SB', self._s('ALL@EU', allowed=('SP',)))
        self.assertNotIn('SP', self._s('MD2DEF', allowed=('SB',)))
        self.assertEqual(self._s('ALL@EU', allowed=('SB',)), 'SB')


if __name__ == '__main__':
    unittest.main()
