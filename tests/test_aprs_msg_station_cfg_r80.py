"""
P172 S5 point 3 (R80): the APRS message windows take the default path and the retry settings of the station
(the config mirror, aprs_ui.cfg), not the local aprs_ais. A remote GUI sent a new message with the local default
path and showed the local number of tries. Here the local config and the mirror differ; the windows must use the
mirror's values. No Tk window: the methods run on bare objects. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG

LOCAL = dict(aprs_msg_path='WIDE1-1', aprs_msg_port_paths={}, aprs_msg_retry_first=30, aprs_msg_retry_cap=480,
             aprs_msg_retry_max=5)
STATION = dict(aprs_msg_path='WIDE2-2', aprs_msg_port_paths={'1': 'MD2DIG'}, aprs_msg_retry_first=60,
               aprs_msg_retry_cap=600, aprs_msg_retry_max=9)


class _Mirror:
    def get_CFG_aprs_ais(self):
        return dict(STATION)

    def get_stat_CFG_keys(self):
        return ['MD9OWN']


class _Var:
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Base(unittest.TestCase):
    def setUp(self):
        from gui.aprs import aprs_ui
        for p in (mock.patch.object(aprs_ui, 'cfg', lambda win: _Mirror()),
                  mock.patch.object(POPT_CFG, 'get_CFG_aprs_ais', lambda: dict(LOCAL))):
            p.start()
            self.addCleanup(p.stop)


class MsgWindow(_Base):
    def win(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        win = APRSMessageWindow.__new__(APRSMessageWindow)
        win._bubbles = [dict(port='1')]
        win._path_var = _Var()
        win._path_box = mock.Mock()
        return win

    def test_default_path_of_the_station(self):
        win = self.win()
        win._update_path_choice()
        self.assertEqual(win._path_var.get(), 'MD2DIG')

    def test_tries_of_the_station(self):
        from ax25aprs.aprs_msg_store import retry_params
        self.assertEqual(retry_params(self.win()._station_ais())[2], 9)


class NewMessage(_Base):
    def test_default_path_of_the_station(self):
        from gui.aprs.guiAPRS_SMS import guiAPRSnewMSG as mod
        win = mod.NewMessageWindow.__new__(mod.NewMessageWindow)
        win._ack_var = _Var(False)
        win._msg_entry = mock.Mock(get=lambda *a: 'hallo\n')
        win._from_var = _Var('MD9OWN')
        win._port_var = _Var('1')
        win._to_call_var = _Var('MD1BBB')
        sent = []
        with mock.patch.object(mod.aprs_ui, 'call_then', lambda w, name, done, **kw: sent.append(kw) or True), \
                mock.patch.object(mod.aprs_ui, 'packed', lambda pack: pack):
            win._send_message()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]['pack']['path'], ['MD2DIG'])


if __name__ == '__main__':
    unittest.main()
