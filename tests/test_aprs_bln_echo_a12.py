import cli  # noqa: F401
"""SPEC_CODE_ABGLEICH_R66 A12 (doc/protokolle/aprs_bulletins.md 5): a user line of this station heard back from the
air counts as own - never unread, no alarm - and a late digi echo of its older text does not replace the text the
station sent last. A foreign line stays as before (counter-checks). Invented calls MD<n>xxx."""
import unittest
from types import SimpleNamespace

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main


class _GUI:
    def __init__(self):
        self.packs = []

    def set_aprsMail_alarm(self):
        pass

    def update_aprs_msg_win(self, pack):
        self.packs.append(pack)


class TestOwnUserLineEcho(unittest.TestCase):
    USER_LINES = {('MD2ABC', 'BLN3')}

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.gui = _GUI()
        self.handler = FakeHandler(gui=self.gui, stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.sms = self.main.aprs_sms
        self.main.bln = SimpleNamespace(is_user_line=lambda call, bln_id: (call, bln_id) in self.USER_LINES)

    def rx(self, info, from_call='MD2ABC'):
        self.main.aprs_ax25frame_rx(0, ax25_conf(from_call, 'APZPOP', ['MD9OWN*', 'WIDE1*'], info))

    def own_tx(self, text, from_call='MD2ABC', bid='3'):
        """ what BlnService._board_own puts on the board after sending """
        self.sms._bulletin_rx({'from': from_call, 'addresse': 'BLN' + bid, 'format': 'bulletin', 'bid': bid,
                               'identifier': '', 'bln_id': 'BLN' + bid, 'message_text': text, 'port_id': '0',
                               'unread': False, 'own': True})

    def board(self):
        return [(b['from'], b['bln_id'], b['message_text'], b.get('unread'))
                for b in self.main.get_aprs_msg_pool()['bulletin']]

    def alarms(self):
        return [a for a in self.handler.api.alarms if a == ('mail', True)]

    def test_late_echo_of_the_old_text_changes_nothing(self):
        self.own_tx('Looking for a yagi')
        self.own_tx('Yagi found, thanks')                       # ABTX changed the text, the new frame went out
        self.rx(':BLN3     :Looking for a yagi')                # a digi repeats the old frame late
        self.assertEqual(self.board(), [('MD2ABC', 'BLN3', 'Yagi found, thanks', False)])
        self.assertEqual(self.alarms(), [])
        self.assertEqual(self.gui.packs, [])
        self.rx(':BLN3     :Yagi found, thanks')                # the echo of the current text: 'same'
        self.assertEqual(self.board(), [('MD2ABC', 'BLN3', 'Yagi found, thanks', False)])

    def test_heard_first_from_the_air_is_own(self):
        self.rx(':BLN3     :Looking for a yagi')                # board pruned, PoPT restarted ...
        self.assertEqual(self.board(), [('MD2ABC', 'BLN3', 'Looking for a yagi', False)])
        self.assertEqual(self.alarms(), [])

    def test_counter_check_foreign_lines_as_before(self):
        self.own_tx('Looking for a yagi')
        self.rx(':BLN4     :Other line')                        # same call, an id that is no user line here
        self.rx(':BLN3     :Same id', from_call='MD2ABC-5')      # an SSID: never a user line of this station
        self.rx(':BLN3     :Foreign', from_call='MD3DEF')
        self.assertEqual(sorted(self.board()), [('MD2ABC', 'BLN3', 'Looking for a yagi', False),
                                                ('MD2ABC', 'BLN4', 'Other line', True),
                                                ('MD2ABC-5', 'BLN3', 'Same id', True),
                                                ('MD3DEF', 'BLN3', 'Foreign', True)])
        self.assertEqual(len(self.alarms()), 3)
        self.rx(':BLN3     :Changed', from_call='MD3DEF')       # a foreign line still changes
        self.assertIn(('MD3DEF', 'BLN3', 'Changed', True), self.board())

    def test_station_call_late_echo_keeps_the_sent_text(self):
        self.own_tx('Net at 20', from_call='MD9OWN', bid='1')
        self.own_tx('Net at 21', from_call='MD9OWN', bid='1')
        self.rx(':BLN1     :Net at 20', from_call='MD9OWN')
        self.assertEqual(self.board(), [('MD9OWN', 'BLN1', 'Net at 21', False)])

    def test_no_service_foreign_as_before(self):
        self.main.bln = None
        self.rx(':BLN3     :Looking for a yagi')
        self.assertEqual(self.board(), [('MD2ABC', 'BLN3', 'Looking for a yagi', True)])


if __name__ == '__main__':
    unittest.main()
