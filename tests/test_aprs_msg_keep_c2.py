import cli  # noqa: F401  (import order)
"""
C2 (LUECKEN_AUDIT_GESAMT, user decision N8/9): APRS messages of others are kept 7 days (factory), own ones
(from or to an own call) 1 year - before R83 all 90 days, so the own ones were lost after 90 days. The count
limit aprs_msg_max drops only messages of others. A stored aprs_msg_keep_days stays as stored. Calls MD<n>xxx.
"""
import unittest
from datetime import datetime, timedelta
from unittest import mock

from ax25aprs import aprs_msg_store as M
from cfg.default_config import getNew_APRS_ais_cfg

T0 = datetime(2026, 12, 30, 12, 0)
OWN = ('MD2OWN', 'MD2OWN-7')


def msg(frm, to, days_ago):
    return {'from': frm, 'addresse': to, 'rx_time': T0 - timedelta(days=days_ago), 'message_text': 'x'}


class KeepTest(unittest.TestCase):
    def test_factory(self):
        cfg = getNew_APRS_ais_cfg()
        self.assertEqual((cfg['aprs_msg_keep_days'], cfg['aprs_msg_keep_days_own']), (7, 365))
        self.assertEqual(M.own_keep_days({}), 365)
        self.assertEqual(M.own_keep_days({'aprs_msg_keep_days_own': 30}), 30)
        self.assertEqual(M.store_limits({'aprs_msg_keep_days': 90})[0], 90)       # a stored value stays

    def test_two_ages(self):
        mine_old = msg('MD2OWN', 'MD3XYZ', 300)
        to_me = msg('MD3XYZ', 'MD2OWN-7', 100)
        mine_too_old = msg('MD2OWN', 'MD3XYZ', 400)
        other_new = msg('MD3XYZ', 'MD4ABC', 3)
        other_old = msg('MD3XYZ', 'MD4ABC', 10)
        items = [mine_too_old, mine_old, other_old, to_me, other_new]
        self.assertEqual(M.prune_messages(items, 7, 0, 365, OWN, now=T0), [mine_old, to_me, other_new])
        self.assertEqual(M.prune_messages(items, 0, 0, 0, OWN, now=T0), items)                # 0 = no limit

    def test_count_limit_spares_own(self):
        own = [msg('MD2OWN', 'MD3XYZ', 1) for _ in range(3)]
        others = [msg('MD3XYZ', 'MD4ABC', 1) for _ in range(10)]
        got = M.prune_messages(own + others, 0, 4, 0, OWN, now=T0)
        self.assertEqual(got, own + others[-4:])

    def test_pool_uses_both(self):
        from ax25aprs import aprs_sms
        import threading
        sms = aprs_sms.APRSsms.__new__(aprs_sms.APRSsms)
        sms._pool_lock = threading.Lock()
        sms.aprs_msg_pool = {'message': [msg('MD2OWN', 'MD3XYZ', 200), msg('MD3XYZ', 'MD4ABC', 30)], 'bulletin': []}
        with mock.patch.object(aprs_sms, 'store_limits', return_value=(7, 5000, 7)), \
                mock.patch.object(aprs_sms, 'own_keep_days', return_value=365), \
                mock.patch.object(aprs_sms.POPT_CFG, 'get_stat_CFG_keys', return_value=list(OWN)):
            sms._prune_pool()
        self.assertEqual([m['from'] for m in sms.aprs_msg_pool['message']], ['MD2OWN'])

    def test_texts(self):
        from fnc.str_fnc import get_strTab
        for key in ('aprs_st_msg_days_own', 'aprs_st_msg_days', 'aprs_st_msg_max'):
            self.assertEqual(len({get_strTab(key, lang) for lang in range(11)}), 11, key)


if __name__ == '__main__':
    unittest.main()
