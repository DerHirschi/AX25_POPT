"""KOORDINATION>CORE-54 (R49) decision (b): the two ways around the connect sound rule, each red before.

1) ax25Connection._set_dest_call_fm_data_inp (connect script, 'connected to X' of a node): spoke X with no channel
   check, so also on the service channel of a forward task. Now connection_manager.announce_call.
2) FWDNEG side A (bbs_main.fwdneg_start): the negotiation link went out without is_service, so it took user channel
   1-10, rang and spoke the call. Now a service channel like every forward; the link is the same otherwise.
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import fwd_state
from bbs import bbs_fwdneg_link as fl
from cfg.constant import SERVICE_CH_START, CLI_TYP_TASK_FWD
from core import connection_manager as cm_mod
from core.connection_manager import ConnectionManager
from core.ui_port import UiEvents
from ui_tk_fakes import tk_subscribe
from tests.test_bbs_fwdneg import A, B, PW
from tests import test_bbs_fwdneg_link as fnl     # module, so its tests do not run twice from here


class _Sound:
    def __init__(self):
        self.conn = 0
        self.spoken = []

    def new_conn_sound(self):
        self.conn += 1

    def sprech(self, text, wait=True):
        self.spoken.append(text)
        return True


class _Gui:
    def __init__(self):
        self.plots = []

    def add_LivePath_plot(self, **kw):
        self.plots.append(kw)

    def on_channel_status_change(self):
        pass

    def ch_status_update(self):
        pass

    def conn_btn_update(self):
        pass


def _manager(sound, gui, ports=None):
    cm = ConnectionManager.__new__(ConnectionManager)
    cm._gui = lambda: gui
    cm._sound = lambda: sound
    cm.l4_sessions = {}
    cm._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=dict(ports or {})))
    cm.update_conn_history = lambda conn, disco=False: None
    return cm


class TestConnectScriptSpeech(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)
        self.sound, self.gui = _Sound(), _Gui()
        self.cm = _manager(self.sound, self.gui)
        # S1 U4: the live path reaches the window as a UI event (subscribed in this thread: delivered at once)
        self.events = UiEvents()
        tk_subscribe(self.events, self.gui, name='tk')

    def _conn(self, ch, **kw):
        handler = SimpleNamespace(get_gui=lambda: self.gui, get_sound_modul=lambda: self.sound,
                                  connection_manager=self.cm, ui_events=self.events)
        attrs = dict(is_incoming_conn=False, rx_buf_last_data=bytearray(), to_call_str='MD6NOD', _to_call_alias='',
                     tx_byte_count=0, rx_byte_count=0, rx_buf_rawData=bytearray(), _set_user_db_ent=mock.Mock(),
                     _reinit_cli=mock.Mock(), ch_index=ch, my_call_str='MD2BOX', uid='MD2BOX:MD6NOD', port_id=0,
                     LINK_Connection=None, is_link=False, is_digi=False, bbs_connection=None, l3_link=None,
                     cli_type='USER', _popt_handler=handler)
        attrs.update(kw)
        return SimpleNamespace(**attrs)

    def _hop(self, conn):
        fwd_state(conn).note_tx(b'C MD5BOX\r', time.time())
        self.assertTrue(AX25Conn._set_dest_call_fm_data_inp(conn, b'*** connected to MD5BOX\r'))
        self.assertEqual(conn.to_call_str, 'MD5BOX')
        self.assertEqual(self.gui.plots[-1]['node'], 'MD5BOX')      # the rest of the hop is unchanged

    def test_user_channel_speaks_the_reached_call(self):
        self._hop(self._conn(2))
        self.assertEqual(self.sound.spoken, ['M D 5 B O X'])

    def test_forward_task_on_service_channel_silent(self):
        self._hop(self._conn(SERVICE_CH_START, cli_type=CLI_TYP_TASK_FWD))
        self.assertEqual(self.sound.spoken, [])

    def test_every_service_channel_silent(self):
        for ch in (SERVICE_CH_START, SERVICE_CH_START + 5, 0):
            with self.subTest(ch=ch):
                self._hop(self._conn(ch))
        self.assertEqual(self.sound.spoken, [])

    def test_bbs_forward_on_user_channel_silent(self):
        self._hop(self._conn(3, bbs_connection=object()))
        self.assertEqual(self.sound.spoken, [])


class TestFwdNegChannel(unittest.TestCase):
    def test_start_asks_for_a_service_channel(self):
        case = fnl.TestStart()
        case.addCleanup = self.addCleanup
        conn = fnl.Conn()
        b, cm = case.box(entries={B: SimpleNamespace(TYP='BBS', bbs_pw=PW)}, conn=conn)
        self.assertEqual(b.fwdneg_start(B), (True, 'connecting'))
        kw = cm.new_outgoing_connection.call_args[1]
        self.assertIs(kw.get('is_service'), True)
        # otherwise the same link as before (DEV-BBS tests): partner, own call, no digis, exclusive, the forward
        self.assertEqual((kw['dest_call'], kw['own_call'], kw['via_calls'], kw['exclusive']), (B, A, [], True))
        self.assertIsInstance(conn.bbs_connection, fl.FwdNegLink)

    def test_service_flag_gives_service_channel_and_no_sound(self):
        """ the real ConnectionManager with is_service: channel from SERVICE_CH_START, accept rings nothing """
        sound, gui = _Sound(), _Gui()
        new = SimpleNamespace(ch_index=0, to_call_str=B, via_calls=[], port_id=1, is_incoming_connection=False,
                              LINK_Connection=None, is_link=False, is_digi=False, bbs_connection=None, l3_link=None,
                              cli_type='BOX', send_sys_Msg_to_gui=lambda msg: None)
        port = SimpleNamespace(connections={}, dualPort_primaryPort=None, port_typ='KISSTCP',
                               build_new_connection=lambda **kw: new)
        cm = _manager(sound, gui, {1: port})
        cm._mh = lambda: SimpleNamespace(mh_get_data_fm_call=lambda call, pid: None,
                                         get_AXIP_fm_DB_MH=lambda call: ('', 0))
        with mock.patch.object(cm_mod, 'USER_DB') as udb, mock.patch.object(cm_mod, 'LOG_BOOK'):
            udb.get_entry.return_value = None
            conn, _msg = cm.new_outgoing_connection(dest_call=B, own_call=A, via_calls=[], port_id=1,
                                                    axip_add=('', 0), exclusive=True, is_service=True)
        self.assertIs(conn, new)
        self.assertGreaterEqual(new.ch_index, SERVICE_CH_START)
        new.bbs_connection = object()           # as fwdneg_start sets it
        cm.accept_new_connection(new)
        self.assertEqual((sound.conn, sound.spoken), (0, []))


if __name__ == '__main__':
    unittest.main()
