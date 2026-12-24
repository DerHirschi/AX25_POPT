import cli  # noqa: F401  (import order: avoids circular imports)
"""Bug hunt R48 final (Testwache, H48F-GUI-4): the colour tags of a channel stay at that channel.

ChVars keeps new_tags = [] (and output_win_tags / input_win_tags = {}) as CLASS attributes. A channel without saved
channel vars (fresh config, every service channel >= SERVICE_CH_START: never saved) gets a plain ChVars(); the QSO
frame appends the tags of text for an inactive channel with Ch_var.new_tags.append(...) - into the one list all such
channels share. On switching to one of them set_new_tags() lays every tag of every channel over its text, counted
back from the end: RX/TX colours shifted; limit_ch_vars_output counts the foreign tag lengths as well.
Tk-free; calls MD<n>xxx only.
"""
import unittest
from types import SimpleNamespace as NS

from cfg.constant import SERVICE_CH_START
from gui.guiMain.guiMain_ChVars import ChVars, GUIChannels


def _channels(active=1):
    gc = GUIChannels.__new__(GUIChannels)
    gc.channel_vars = {}
    gc._gui_root = NS(channel_index=active)
    return gc


class TestTagsPerChannel(unittest.TestCase):
    def test_new_tags_of_one_channel_not_in_another(self):
        self.addCleanup(ChVars.new_tags.clear)          # red state: the class list must not leak into other tests
        gc = _channels()
        user, service = gc.get_ch_var(ch_index=3), gc.get_ch_var(ch_index=SERVICE_CH_START)   # both inactive
        service.new_tags.append(('RX-MD1NOD', 40))      # digi / forward traffic on a service channel
        user.new_tags.append(('TX-MD1ABC', 5))          # the user's own text on channel 3
        self.assertEqual(user.new_tags, [('TX-MD1ABC', 5)])
        self.assertEqual(service.new_tags, [('RX-MD1NOD', 40)])
        self.assertEqual(ChVars().new_tags, [])

    def test_tag_dicts_per_channel(self):
        a, b = ChVars(), ChVars()
        self.assertIsNot(a.output_win_tags, b.output_win_tags)
        self.assertIsNot(a.input_win_tags, b.input_win_tags)

    def test_counter_check_saved_values_still_load(self):
        from cfg.cfg_fnc import set_obj_att_fm_dict, convert_obj_to_dict
        old = {'autoscroll': False, 'ansi_opt': True, 'new_tags': [('RX-MD1ABC', 3)], 'gone_field': 1}
        ch = set_obj_att_fm_dict(ChVars(), old)         # an old config, a field that no longer exists
        self.assertEqual((ch.autoscroll, ch.ansi_opt, ch.new_tags), (False, True, [('RX-MD1ABC', 3)]))
        self.assertFalse(ch.timestamp_opt)              # field missing in the old config: default
        self.assertFalse(hasattr(ch, 'gone_field'))
        saved = convert_obj_to_dict(ch)
        for key in ('autoscroll', 'ansi_opt', 'timestamp_opt', 'rx_beep_opt', 't2speech', 'new_tags'):
            self.assertIn(key, saved)


if __name__ == '__main__':
    unittest.main()
