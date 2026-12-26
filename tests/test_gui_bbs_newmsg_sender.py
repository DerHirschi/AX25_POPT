"""R63 (user report): the 'From' of a new PR mail came preset with the first SYSOP station - at the user's that was
the box's own call, not his sysop call. Now (cfg/pms_compose_cfg.sender_choice): the sender last sent from is chosen
again if it is still an own station; without one, stations whose call (without SSID) is a BBS call of this station
(the BBS user call, BOX stations) go to the back; a reply keeps the original's to_call as before. The window reads
over the config mirror and the facade bbs.compose_cfg of a real LocalClient (its answer frozen, as the core gives it).
Calls MD<n>xxx only. The window part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg import pms_compose_cfg as pc


class TestChoice(unittest.TestCase):
    def test_box_calls_to_the_back(self):
        self.assertEqual(pc.sender_choice(['MD1BBS', 'MD1HST', 'MD1BBS-2', 'MD4OPA'], ['MD1BBS']),
                         (['MD1HST', 'MD4OPA', 'MD1BBS', 'MD1BBS-2'], 'MD1HST'))

    def test_box_ssid_counts_by_base_call(self):
        self.assertEqual(pc.sender_choice(['MD1BBS-8', 'MD1HST'], ['md1bbs-1'])[1], 'MD1HST')

    def test_last_wins_if_still_there(self):
        self.assertEqual(pc.sender_choice(['MD1BBS', 'MD1HST'], ['MD1BBS'], 'md1bbs'),
                         (['MD1HST', 'MD1BBS'], 'MD1BBS'))
        self.assertEqual(pc.sender_choice(['MD1BBS', 'MD1HST'], ['MD1BBS'], 'MD9OLD')[1], 'MD1HST')

    def test_only_box_stations_or_none(self):
        self.assertEqual(pc.sender_choice(['MD1BBS'], ['MD1BBS']), (['MD1BBS'], 'MD1BBS'))
        self.assertEqual(pc.sender_choice([], ['MD1BBS']), ([], ''))
        self.assertEqual(pc.sender_choice(['MD1HST', 'md1hst', ''], ()), (['MD1HST'], 'MD1HST'))


class _Cfg:
    """ POPT_CFG with the station and GUI values of the test (the mirror hands out deep copies of them) """
    def __init__(self, stations, gui):
        from cfg.popt_config import POPT_CFG
        self._real, self.stations, self.gui = POPT_CFG, stations, dict(gui)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def get_stat_CFGs_by_typ(self, typ):
        return {c: {'stat_parm_Call': c} for c, t in self.stations if t == typ}

    def load_guiPARM_main(self):
        return dict(self._real.load_guiPARM_main(), **self.gui)

    def get_guiPARM_main_param_by_key(self, key):
        return self.gui.get(key)

    def set_CFG_by_key(self, area, value):
        assert area == 'gui_main_parm', area
        self.gui[pc.LAST_FROM_KEY] = value.get(pc.LAST_FROM_KEY)


import test_gui_msgcenter_compose as _cw     # noqa: E402  (its window setUp: World, collector, parent)


class TestWindow(unittest.TestCase):
    STATIONS = (('MD1BBS', 'USER'), ('MD1HST', 'USER'), ('MD1BBS', 'BOX'))
    open = _cw.TestComposeWindow.open

    def setUp(self):
        _cw.TestComposeWindow.setUp(self)
        from cfg.cfg_mirror import CfgMirror
        self.cfg = _Cfg(self.STATIONS, {})
        self.parent.cfg_mirror = CfgMirror(cfg=self.cfg, cache=False)

    def test_new_mail_not_from_the_box(self):
        win = self.open({})
        self.assertEqual(win._from_call_var.get(), 'MD1HST')     # BBS user call MD1BBS (compose_cfg) at the back

    def test_remembered_after_send(self):
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD1BBS'
        win = self.open({})
        self.assertEqual(win._from_call_var.get(), 'MD1BBS')
        win._from_call_var.set('MD1HST')
        win._msg_data = {'sender': 'MD1HST'}
        win._on_sent(True, '', 41)
        self.assertEqual(self.cfg.gui[pc.LAST_FROM_KEY], 'MD1HST')

    def test_gone_station_not_chosen(self):
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD9OLD'
        self.assertEqual(self.open({})._from_call_var.get(), 'MD1HST')

    def test_reply_never_from_the_box(self):
        # GUI-210 (b): an answer to a PN for the box call is no longer sent from the box; an own station yes
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD1HST'
        msg = {'flag': 'IN', 'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BOX.#HH.DEU.EU',
               'to_call': 'MD1BBS', 'to_bbs': 'MD1BBS', 'subject': 'Frage', 'msg': b'Hallo', 'time': '25.12.26 10:00'}
        self.assertEqual(self.open(msg)._from_call_var.get(), 'MD1HST')
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD1BBS'
        self.assertEqual(self.open(dict(msg, to_call='MD1HST'))._from_call_var.get(), 'MD1HST')


if __name__ == '__main__':
    unittest.main()
