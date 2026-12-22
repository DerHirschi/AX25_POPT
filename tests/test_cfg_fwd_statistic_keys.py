import cli  # noqa: F401  (import order: avoids circular imports)
"""
KOORDINATION>CONFIG-39: the forward statistic of a partner has the counters of the counting patch
(core/statistics/bbs_provider: mail_rx_no, mail_tx_no, connect_fail, sessions_fbb, sessions_w0rli) with 0, so
BBS.set_bbs_statistic counts them (it refuses unknown keys). A statistic stored by an older version gets them with
0 on reading; its own figures and keys of other versions stay; the stored record is not changed by reading.
"""
import unittest

from cfg.default_config import getNew_fwdStatistic_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

NEW = ('mail_rx_no', 'mail_tx_no', 'connect_fail', 'sessions_fbb', 'sessions_w0rli')


class FwdStatisticKeys(TmpDataDirMixin, unittest.TestCase):

    def test_factory_has_the_counters(self):
        stat = getNew_fwdStatistic_cfg()
        for key in NEW:
            self.assertEqual(stat[key], 0, key)

    def test_old_statistic_filled_on_reading(self):
        cfg = Main_CFG()
        old = {k: v for k, v in getNew_fwdStatistic_cfg().items() if k not in NEW}
        old.update(mail_pn_rx=7, connect_c=3, other_version_key=5)
        cfg.set_fwd_statistics('MD2BBS', old)
        stat = cfg.get_fwd_statistics('MD2BBS')
        self.assertEqual([stat[k] for k in NEW], [0] * len(NEW))
        self.assertEqual((stat['mail_pn_rx'], stat['connect_c'], stat['other_version_key']), (7, 3, 5))
        stat['connect_fail'] += 1                                    # the BBS counts in its copy
        self.assertNotIn('connect_fail', cfg.get_CFG_by_key('bbs_fwd_statistics')['MD2BBS'])

    def test_unknown_or_broken_partner(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_fwd_statistics('MD3BBS'), getNew_fwdStatistic_cfg())
        cfg.set_fwd_statistics('MD3BBS', None)
        self.assertEqual(cfg.get_fwd_statistics('MD3BBS'), getNew_fwdStatistic_cfg())


if __name__ == '__main__':
    unittest.main()
