"""R49 (user find): the mail sounds ring once when the alarm goes on, not for every mail of a forward;
after a reset the next mail rings again; an open message center stays silent as before."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain_AlarmMixin as am


class Host(am.GuiAlarmMixin):
    def __init__(self, center=None, aprs_win=None):
        self.Alarm_Frame = mock.Mock()
        self.toplevel_manager = SimpleNamespace(MSG_Center_win=center, aprs_pn_msg_win=aprs_win)


class TestMailSoundOnce(unittest.TestCase):
    def setUp(self):
        # R63 S2: the sounds are sound.cue commands (sound_access); counted per cue as the old SOUND methods
        self.sound = mock.Mock()
        sa = am.sound_access
        names = {sa.CUE_BBS_MAIL: 'new_bbs_mail_sound', sa.CUE_APRS_MAIL: 'new_aprs_mail_sound'}
        patcher = mock.patch.object(sa, 'cue', side_effect=lambda _owner, name: getattr(self.sound, names[name])())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_bbs_many_mails_one_sound(self):
        host = Host()
        for _ in range(5):
            host.pmsMail_alarm_task()
        self.assertEqual(self.sound.new_bbs_mail_sound.call_count, 1)
        self.assertEqual(host.Alarm_Frame.set_pmsMailAlarm.call_count, 5)       # the icon stays on
        host.reset_pmsMail_alarm_task()
        host.pmsMail_alarm_task()
        host.pmsMail_alarm_task()
        self.assertEqual(self.sound.new_bbs_mail_sound.call_count, 2)

    def test_bbs_open_center_is_silent(self):
        host = Host(center=object())
        host.pmsMail_alarm_task()
        self.sound.new_bbs_mail_sound.assert_not_called()
        host.Alarm_Frame.set_pmsMailAlarm.assert_not_called()

    def test_aprs_many_mails_one_sound(self):
        host = Host()
        for _ in range(4):
            host.set_aprsMail_alarm_task()
        self.assertEqual(self.sound.new_aprs_mail_sound.call_count, 1)
        host.reset_aprsMail_alarm_task()
        host.set_aprsMail_alarm_task()
        self.assertEqual(self.sound.new_aprs_mail_sound.call_count, 2)

    def test_two_hosts_do_not_share_the_state(self):
        first, second = Host(), Host()
        first.pmsMail_alarm_task()
        second.pmsMail_alarm_task()
        self.assertEqual(self.sound.new_bbs_mail_sound.call_count, 2)


if __name__ == '__main__':
    unittest.main()
