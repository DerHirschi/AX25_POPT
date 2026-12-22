"""COMP Security B1 over a real connection: the peer's SID offer lets it switch on (DEV-Koordination R42, N2).

Two real AX25Conn link ends on the channel model (tests/funk_sim, as tests/test_proto_funk_comp.py) with the real
AX25Conn hooks: _process_recv_data (comp.rx for every text frame, also while COMP is off) and ConnComp as
AX25Conn._new_comp builds it: _comp_peer_allowed (station_allows, UserDB entry), _comp_busy and the direction
(outgoing = not is_incoming_conn, Security SOLL S1). A calls B. B is the peer that
offers COMP in the first line of its greeting and then switches on with //COMP 1. Checked: A switches on and
reads the packed text; without the offer, with the SID later, after our own text first, or with 'off' it does
not (its packed text is still shown unpacked for DECLINE_WINDOW). Calls MD<n>xxx, invented.
"""
import inspect
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.funk_sim import FunkSim
from ax25.ax25_l3.ax25Connection import AX25Conn

try:
    from ax25.ax25_comp import conn_comp
    from ax25.ax25_comp.conn_comp import ConnComp
    from tests.test_proto_funk_comp import CompAppConn
except ImportError:         # tree without COMP
    ConnComp = None
    CompAppConn = object

TEXT = b'Hallo MD1AAA, hier ist MD2BBB mit gepacktem Text im QSO. 73\r' * 4


class PolicyConn(CompAppConn):
    """ ConnComp as AX25Conn.__init__ builds it (AX25Conn._new_comp: policy, busy, direction); no offer given by
        the test. Replaced: the clock (virtual) and the notice (no GUI). """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        clock = self.comp._clock
        self.user_db_ent = None
        self.comp = AX25Conn._new_comp(self)
        self.comp._clock = clock
        self.comp._notice = lambda text: self._event(f'comp:{text}')


def run(greeting, first_from_a=b'', comp_peer='', typ='', seed=1):
    """ A calls B; B greets with greeting (its first line), then B switches SP on (force: like a LinKT user) and
        sends TEXT packed. Returns (A switched on, A got the text unpacked, A answered with a packed //COMP 0) """
    with mock.patch.object(conn_comp, '_ft_cfg', return_value={'comp_allow_peer': True}), \
            FunkSim(seed=seed, conn_cls=PolicyConn, hoeren='alle', fremd='zeitplan') as s:
        if not s.connect():
            raise AssertionError('no connection')
        a, b = s.a.conn, s.b.conn
        a.user_db_ent = SimpleNamespace(comp_peer=comp_peer, TYP=typ)
        if first_from_a:
            a.send_data(first_from_a)
            s.run_until(lambda: first_from_a in bytes(b.app_rx_all), 600)
        if greeting:
            b.send_data(greeting)
            s.run_until(lambda: greeting in bytes(a.app_rx_all), 600)
        b.comp.start('sp', force=True)
        s.run_until(lambda: b.comp.snapshot()['state'] == 'on' and not b.comp.tx_waiting(), 600)
        s.run_until(lambda: a.comp.snapshot()['state'] == 'on', 300)
        b.send_data(TEXT)
        got = s.run_until(lambda: TEXT in bytes(a.rx_data), 1800)
        on = a.comp.snapshot()['state'] == 'on'
        answered = b.comp.snapshot()['state'] != 'on'       # a packed //COMP 0 of A switched B off again
        a.conn_disco()
        s.run_until(lambda: a.closed and b.closed, 900)
        return on, got, answered


@unittest.skipIf(ConnComp is None, 'COMP (ax25.ax25_comp.conn_comp) not in this tree')
class TestSidOverTheConnection(unittest.TestCase):

    def test_init_builds_comp_with_new_comp(self):
        """ the runs below use AX25Conn._new_comp: AX25Conn.__init__ must build its COMP the same way """
        self.assertIn('self.comp              = self._new_comp()', inspect.getsource(AX25Conn.__init__))

    def test_sid_with_c_switches_on(self):
        """ the order of DEV-Koordination: SID with C -> switching on works, over the real connection """
        for sid in (b'[LinKT-4.1-C]\r', b'[PoPT-2.127-C$]\r', b'\r[SP-9.75-C$]\r', b'{PoPT-2.127-4DC}\r',
                    b'{PoPTNode-2.127-4C}\r'):
            with self.subTest(sid=sid):
                on, got, answered = run(sid + b'Willkommen bei MD2BBB\r')
                self.assertTrue(on)
                self.assertTrue(got)
                self.assertFalse(answered)

    def test_no_offer_stays_off(self):
        cases = dict(
            ohne_sid=dict(greeting=b'Willkommen bei MD2BBB\r'),
            sid_spaeter=dict(greeting=b'Willkommen bei MD2BBB\r[LinKT-4.1-C]\r'),
            box_sid=dict(greeting=b'[PoPTBOX-2.127-FMHC$]\r'),
            popt_ohne_c=dict(greeting=b'{PoPT-2.127-4D}\r'),
            fremde_kennung=dict(greeting=b'{WinSTOP-2.0-4C}\r'),
            wir_zuerst=dict(greeting=b'[LinKT-4.1-C]\r', first_from_a=b'R 1234\r'),
            station_off=dict(greeting=b'[LinKT-4.1-C]\r', comp_peer='off'),
        )
        for name, kw in cases.items():
            with self.subTest(name):
                on, _got, _answered = run(**kw)
                self.assertFalse(on)                # its packed text is still shown unpacked: the decline window

    def test_without_sid_by_userdb(self):
        """ LinKT without a SID: 'on' or the person type SYSOP allow it, BBS does not """
        for kw, expect in ((dict(comp_peer='on'), True), (dict(typ='SYSOP'), True), (dict(typ='BBS'), False)):
            with self.subTest(**kw):
                on, _got, _answered = run(b'', **kw)
                self.assertEqual(on, expect)


if __name__ == '__main__':
    unittest.main()
