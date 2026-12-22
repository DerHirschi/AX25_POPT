"""PRIO 9 (TNN/FBB/node beacon comparison of DEV-Converse, decided by the coordination 22.12.), beacon task:
B1: blanks in the via field must not give empty digis (the beacon stayed off without a word);
E1: new beacons are sent as command with poll bit (like TNN), saved beacons keep their setting.
Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace

from cfg.default_config import getNew_BEACON_cfg
from schedule.tasks import BeaconTask as bt


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self, *_a):
        return self.value


class _PH:
    def __init__(self):
        self.sent = []
        self.port_manager = SimpleNamespace(get_port_by_id=lambda _pid: None)
        self.api = SimpleNamespace(send_UI=self.sent.append)


class ViaTest(unittest.TestCase):

    def test_b1_via_list(self):
        self.assertEqual(bt.via_list(['MD1DIG', '', 'MD2DIG', ' ']), ['MD1DIG', 'MD2DIG'])
        self.assertEqual(bt.via_list(None), [])
        self.assertEqual(bt.via_list([]), [])

    def test_b1_saved_beacon_with_empty_digis_is_sent(self):
        """ a beacon saved before the fix ('MD1DIG  MD2DIG ' -> ['MD1DIG', '', 'MD2DIG', '']) """
        ph = _PH()
        conf = dict(getNew_BEACON_cfg(), own_call='MD1XXX', text='Hallo',
                    via_calls='MD1DIG  MD2DIG '.split(' '))
        bt.BeaconTask(ph, conf).send_it()
        self.assertEqual(ph.sent[0]['add_str'], 'BEACON MD1DIG MD2DIG')

    def test_b1_gui_splits_on_any_blank(self):
        from gui.settings.guiBeaconSettings import BeaconSettings
        tab = SimpleNamespace(
            beacon=getNew_BEACON_cfg(), from_select_var=_Var('MD1XXX'), call=_Var('BEACON'),
            via=_Var('MD1DIG  MD2DIG '), aprs_check_var=_Var(True), pool_check_var=_Var(True),
            port_select_var=_Var('1'), intervall_var=_Var('30'), move_var=_Var('0'),
            b_text_ent=SimpleNamespace(get=lambda *_a: 'Hallo\n'), be_txt_filename_var=_Var(''),
            beacon_type_var=_Var('Text'))
        beacon = BeaconSettings._task_of(tab)
        self.assertEqual(beacon['via_calls'], ['MD1DIG', 'MD2DIG'])
        tab.via = _Var('   ')
        self.assertEqual(BeaconSettings._task_of(tab)['via_calls'], [])


class CmdPollTest(unittest.TestCase):

    def test_e1_new_beacon_is_command_with_poll(self):
        self.assertEqual(tuple(getNew_BEACON_cfg()['cmd_poll']), (True, True))

    def test_e1_saved_beacon_keeps_its_setting(self):
        ph = _PH()
        conf = dict(getNew_BEACON_cfg(), own_call='MD1XXX', text='Hallo', cmd_poll=(False, False))
        bt.BeaconTask(ph, conf).send_it()
        self.assertEqual(tuple(ph.sent[0]['cmd_poll']), (False, False))
        ph = _PH()
        bt.BeaconTask(ph, dict(getNew_BEACON_cfg(), own_call='MD1XXX', text='Hallo')).send_it()
        self.assertEqual(tuple(ph.sent[0]['cmd_poll']), (True, True))


if __name__ == '__main__':
    unittest.main()
