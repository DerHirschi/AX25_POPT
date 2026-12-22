"""PRIO 9 B2b: the BBS sends its MAIL beacon per port (FBB BEACONx.SYS), off by default (F1).
Invented calls only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_mail_beacon as mb
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg

RX_NEW = '2099-01-01 00:00:00'      # always younger than 7 days


def pn(bid, to_call, new=1, flag='IN', to_bbs='MD1BBS.#TST.DEU.EU'):
    return (1, bid, 'MD5ABC', 'MD5BBS', to_call, to_bbs, 'Subj', '261221/1100', new, flag)


class Send(unittest.TestCase):
    def setUp(self):
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)
        p = patch('bbs.bbs_main.POPT_CFG.get_port_CFG_fm_id', return_value={'parm_PacLen': 64})
        p.start()
        self.addCleanup(p.stop)
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag = 'BBS-Test: '
        self.bbs._pms_cfg = dict(getNew_BBS_cfg(), user='MD1BBS', regio='#TST.DEU.EU', sysop='MD2SYS')
        self.bbs._db = MagicMock()
        self.bbs._db.bbs_get_pn_msg_Tab_for_GUI.return_value = [pn('B1', 'MD3USR'), pn('B2', 'MD4USR', new=0)]
        self.bbs._db.bbs_get_pn_msg_Tab_for_PMS.return_value = [(b'B1', 'MD5ABC', 'MD5BBS', 'MD3USR', '', 'S',
                                                                 RX_NEW.encode(), 1, 'IN', '')]
        self.bbs._db.bbs_get_bl_msg_Tab_for_GUI.return_value = [()] * 5
        self.bbs._port_handler = MagicMock()
        self.sent = []
        self.bbs._port_handler.api.send_UI.side_effect = lambda conf: self.sent.append(conf) or True

    def test_m7_age_filter_with_ssid(self):
        """ M7: the rx time query matches to_call exactly (SQL IN); a mail to 'MD3USR-2' was not found, so it
            counted without the age limit """
        rows = [(b'B9', 'MD5ABC', 'MD5BBS', 'MD3USR-2', '', 'S', b'2000-01-01 00:00:00', 1, 'IN', '')]
        self.bbs._db.bbs_get_pn_msg_Tab_for_GUI.return_value = [pn('B9', 'MD3USR-2')]
        self.bbs._db.bbs_get_pn_msg_Tab_for_PMS.side_effect = lambda pms_user: [r for r in rows if r[3] in pms_user]
        self.assertEqual(self.bbs._mail_beacon_calls(), [])             # older than the limit: not listed
        rows[0] = rows[0][:6] + (RX_NEW.encode(),) + rows[0][7:]
        self.assertEqual(self.bbs._mail_beacon_calls(), ['MD3USR'])     # young: listed by its base call

    def test_defaults_off(self):
        cfg = getNew_BBS_cfg()
        self.assertEqual(cfg['mail_beacon'], {})                         # F1: no port sends
        self.assertTrue(cfg['mail_beacon_rx'])
        self.assertTrue(cfg['mail_beacon_rx_known_only'])
        self.assertFalse(getNew_BBS_FWD_cfg()['fwd_on_beacon'])          # F7: off per partner
        for t in range(0, 10 ** 5, 2):
            self.bbs._mail_beacon_task(now=t)
        self.assertEqual(self.sent, [])

    def test_task_sends_on_the_interval(self):
        self.bbs._pms_cfg['mail_beacon'] = {1: {'enabled': True, 'text': '%10\n! MAIL v MD9DIG\nMail for:$Q\n'},
                                            2: {'enabled': False, 'text': '%10\nMail for:$Q\n'}}
        self.bbs._mail_beacon_task(now=0)
        self.assertEqual(self.sent, [])                                  # first one after an interval
        self.bbs._mail_beacon_task(now=600)
        self.assertEqual(len(self.sent), 1)
        conf = self.sent[0]
        self.assertEqual((conf['port_id'], conf['own_call'], conf['add_str'], conf['pid']),
                         (1, 'MD1BBS', 'MAIL MD9DIG', 0xF0))
        self.assertEqual(conf['text'], b'Mail for: MD3USR\r')            # MD4USR has read his mail
        self.bbs._mail_beacon_task(now=605)
        self.assertEqual(len(self.sent), 1)

    def test_nothing_for_an_empty_list(self):
        self.bbs._db.bbs_get_pn_msg_Tab_for_GUI.return_value = []
        self.assertEqual(self.bbs.send_mail_beacon(1, {'enabled': True}), 0)
        self.assertEqual(self.bbs.send_mail_beacon(1, {'enabled': True, 'send_if_empty': True,
                                                       'text': 'Messages for$W$Q\n'}), 1)
        self.assertEqual(self.sent[0]['text'], b'Messages for\r None\r')

    def test_fbb_default_text_paclen_and_values(self):
        self.assertGreater(self.bbs.send_mail_beacon(1, {'enabled': True}), 1)   # 64 byte frames
        self.assertTrue(all(len(c['text']) <= 64 for c in self.sent))
        text = b''.join(c['text'] for c in self.sent).decode('latin-1')
        self.assertIn('<<< Mailbox MD1BBS #TST.DEU.EU >>> 7 active messages.', text)
        self.assertTrue(text.endswith('Messages for\r MD3USR\r'))
        self.assertTrue(all(c['add_str'] == 'MAIL' for c in self.sent))

    def test_no_bbs_call_no_beacon(self):
        self.bbs._pms_cfg['user'] = 'NOCALL'
        self.assertEqual(self.bbs.send_mail_beacon(1, {'enabled': True}), 0)
        self.assertEqual(self.sent, [])

    def test_db_error_does_not_break_the_cron(self):
        self.bbs._db.bbs_get_pn_msg_Tab_for_GUI.side_effect = RuntimeError('db down')
        self.bbs._pms_cfg['mail_beacon'] = {1: {'enabled': True, 'text': '%10\nMail for:$Q\n'}}
        self.bbs._mail_beacon_task(now=0)
        self.bbs._mail_beacon_task(now=600)                              # logged, no exception
        self.assertEqual(self.sent, [])

    def test_min_interval_from_the_text(self):
        self.bbs._pms_cfg['mail_beacon'] = {1: {'enabled': True, 'text': '%1\nMail for:$Q\n'}}
        self.bbs._mail_beacon_task(now=0)
        self.bbs._mail_beacon_task(now=60)
        self.assertEqual(self.sent, [])
        self.bbs._mail_beacon_task(now=mb.MIN_INTERVAL_MIN * 60)
        self.assertEqual(len(self.sent), 1)


if __name__ == '__main__':
    unittest.main()
