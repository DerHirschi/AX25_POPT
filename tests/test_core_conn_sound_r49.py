"""KOORDINATION>CORE-54 (R49, user find): connect sound and spoken call only on the user channels 1-10.

conn_sound_ok decides for connection_manager.accept_new_connection and announce_call (the call a connect script
reached, ax25Connection fwd_connect). Every kind of service connection is silent, whatever channel it got:
service channels (BBS, NODE, link, forward task, converse), channel 0, linked connections (node onward link,
local link uplink), digi, BBS forward, node interlink (L3), pipe and forward task CLI.
"""
import unittest
from types import SimpleNamespace

from cfg.constant import SERVICE_CH_START, CLI_TYP_TASK_FWD, CLI_TYP_PIPE, CLI_TYP_DIGI
from core.connection_manager import ConnectionManager, conn_sound_ok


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
    def add_LivePath_plot(self, **kw):
        pass

    def ch_status_update(self):
        pass

    def conn_btn_update(self):
        pass


def _conn(ch=1, **kw):
    attrs = dict(ch_index=ch, to_call_str='MD1ABC-2', via_calls=[], port_id=0, is_incoming_connection=True,
                 LINK_Connection=None, is_link=False, is_digi=False, bbs_connection=None, l3_link=None,
                 cli_type='SYSOP', send_sys_Msg_to_gui=lambda msg: None)
    attrs.update(kw)
    return SimpleNamespace(**attrs)


def _manager(gui=True):
    cm = ConnectionManager.__new__(ConnectionManager)
    sound = _Sound()
    gui_obj = _Gui() if gui else None
    cm._gui = lambda: gui_obj
    cm._sound = lambda: sound
    cm.update_conn_history = lambda conn, disco=False: None
    return cm, sound


SERVICE_KINDS = {
    'bbs channel':        dict(ch=SERVICE_CH_START, cli_type='BOX'),
    'node channel':       dict(ch=SERVICE_CH_START + 1, cli_type='NODE'),
    'link channel':       dict(ch=SERVICE_CH_START + 2, cli_type='NO-CLI'),
    'forward task':       dict(ch=SERVICE_CH_START + 3, cli_type=CLI_TYP_TASK_FWD),
    'converse channel':   dict(ch=SERVICE_CH_START + 4, cli_type='CONV-LINK'),
    'high service ch':    dict(ch=99),
    'channel 0':          dict(ch=0),
    # service by kind, also if it sits on a user channel
    'linked (onward)':    dict(ch=3, LINK_Connection=object()),
    'link flag':          dict(ch=3, is_link=True),
    'digi':               dict(ch=3, is_digi=True),
    'bbs forward':        dict(ch=3, bbs_connection=object()),
    'node interlink':     dict(ch=3, l3_link=object()),
    'forward task cli':   dict(ch=3, cli_type=CLI_TYP_TASK_FWD),
    'pipe':               dict(ch=3, cli_type=CLI_TYP_PIPE),
    'digi cli':           dict(ch=3, cli_type=CLI_TYP_DIGI),
}


class TestConnSoundOk(unittest.TestCase):
    def test_user_channels_1_to_10(self):
        for ch in range(1, SERVICE_CH_START):
            self.assertTrue(conn_sound_ok(_conn(ch)), ch)

    def test_every_service_kind_silent(self):
        for name, kw in SERVICE_KINDS.items():
            with self.subTest(name):
                self.assertFalse(conn_sound_ok(_conn(**kw)))

    def test_bad_channel_value(self):
        self.assertFalse(conn_sound_ok(_conn('x')))
        self.assertFalse(conn_sound_ok(_conn(None)))
        self.assertFalse(conn_sound_ok(_conn(-1)))


class TestAcceptSound(unittest.TestCase):
    def test_user_channel_sound_and_call(self):
        cm, sound = _manager()
        cm.accept_new_connection(_conn(4))
        self.assertEqual(sound.conn, 1)
        self.assertEqual(sound.spoken, [' '.join('MD1ABC 2')])

    def test_service_kinds_no_sound_no_speech(self):
        for name, kw in SERVICE_KINDS.items():
            with self.subTest(name):
                cm, sound = _manager()
                cm.accept_new_connection(_conn(**kw))
                self.assertEqual((sound.conn, sound.spoken), (0, []))

    def test_without_gui_nothing(self):
        cm, sound = _manager(gui=False)
        cm.accept_new_connection(_conn(2))
        self.assertEqual((sound.conn, sound.spoken), (0, []))


class TestAnnounceCall(unittest.TestCase):
    def test_user_channel_speaks_given_call(self):
        cm, sound = _manager()
        self.assertTrue(cm.announce_call(_conn(1), 'MD2XYZ'))
        self.assertEqual(sound.spoken, ['M D 2 X Y Z'])

    def test_service_kinds_silent(self):
        for name, kw in SERVICE_KINDS.items():
            with self.subTest(name):
                cm, sound = _manager()
                self.assertFalse(cm.announce_call(_conn(**kw), 'MD2XYZ'))
                self.assertEqual(sound.spoken, [])

    def test_empty_call_and_sound_error(self):
        cm, sound = _manager()
        self.assertFalse(cm.announce_call(_conn(1, to_call_str=''), None))

        def boom(text, wait=True):
            raise RuntimeError('no player')
        sound.sprech = boom
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(cm.announce_call(_conn(1), 'MD2XYZ'))


if __name__ == '__main__':
    unittest.main()
