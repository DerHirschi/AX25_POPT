"""BS1b: BBS.apply_cfg / bbs_cfg_check.apply_offline / BBS.get_partner_states (test matrix 1b.1-1b.8).

Bare BBS (object.__new__) and a stand-in for POPT_CFG; invented calls MD<n>xxx, RFC 5737 addresses.
"""
import copy
import threading
import unittest
from unittest import mock

from bbs import bbs_cfg_check
from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg

A, B, C, D = 'MD2BBS', 'MD3BBS', 'MD4BBS', 'MD5BBS'


def good_cfg():
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BBS', sysop='MD7SYP', regio='#TST.DEU.EU')
    cfg['fwd_bbs_cfg'] = {A: dict(getNew_BBS_FWD_cfg(), dest_call=A, port_id=1),
                          B: dict(getNew_BBS_FWD_cfg(), dest_call=B, port_id=2, axip_add=('192.0.2.7', 10093))}
    cfg['fwd_port_cfg'] = {1: dict(block_time=3, send_limit=1, conn_limit=1)}
    return cfg


class FakeCfg:
    def __init__(self, live=None):
        self.live = live or getNew_BBS_cfg()
        self.set_calls = []
        self.saves = 0

    def get_BBS_cfg(self):
        return copy.deepcopy(self.live)

    def set_BBS_cfg(self, cfg):
        self.set_calls.append(cfg)
        self.live = copy.deepcopy(cfg)

    def request_save(self):
        self.saves += 1
        return True

    def get_port_CFGs(self):
        return {1: dict(parm_PortTyp='KISSSER'), 2: dict(parm_PortTyp='AXIP')}

    def get_stat_CFG_keys(self):
        return ['MD1ABC']


def bare_bbs():
    box = object.__new__(BBS)
    box._fwd_connections = []
    box._pms_cfg_hasChanged = False
    box._logTag = 'test: '
    return box


class TestApply(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg()
        p = mock.patch('bbs.bbs_main.POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.box = bare_bbs()

    def test_valid_set_once_saved_once(self):
        """ 1b.1 """
        self.assertEqual(self.box.apply_cfg(good_cfg()), (True, [], False))
        self.assertEqual(len(self.cfg.set_calls), 1)
        self.assertEqual(self.cfg.saves, 1)
        self.assertTrue(self.box._pms_cfg_hasChanged)

    def test_error_nothing_set_nothing_saved(self):
        """ 1b.2 """
        cfg = good_cfg()
        cfg['regio'] = '#HH.DEU'
        cfg['fwd_bbs_cfg'][A]['port_id'] = 9
        ok, errors, pending = self.box.apply_cfg(cfg)
        self.assertEqual((ok, pending), (False, False))
        self.assertEqual({(f, k) for f, k, _ in errors},
                         {('regio', 'bbs_err_regio_continent'), (f'{A}.port_id', 'bbs_err_port_unknown')})
        self.assertEqual((self.cfg.set_calls, self.cfg.saves, self.box._pms_cfg_hasChanged), ([], 0, False))

    def test_running_forward_pending(self):
        """ 1b.3 """
        self.box._fwd_connections = [mock.Mock()]
        self.assertEqual(self.box.apply_cfg(good_cfg()), (True, [], True))

    def test_runtime_flag_kept_and_nocall_dropped(self):
        """ Q3: l4_hint_sent set by the running BBS is not reset by an old window copy """
        live = good_cfg()
        live['fwd_bbs_cfg'][A]['l4_hint_sent'] = True
        self.cfg.live = live
        cfg = good_cfg()
        cfg['fwd_bbs_cfg']['NOCALL'] = getNew_BBS_FWD_cfg()
        self.assertTrue(self.box.apply_cfg(cfg)[0])
        saved = self.cfg.set_calls[0]['fwd_bbs_cfg']
        self.assertTrue(saved[A]['l4_hint_sent'])
        self.assertNotIn('NOCALL', saved)
        self.assertIn('NOCALL', cfg['fwd_bbs_cfg'])          # the caller's dict is not changed

    def test_offline(self):
        """ 1b.4 """
        self.assertEqual(bbs_cfg_check.apply_offline(good_cfg(), self.cfg), (True, [], False))
        self.assertEqual((len(self.cfg.set_calls), self.cfg.saves), (1, 1))
        bad = good_cfg()
        bad['user'] = 'NOCALL'
        self.assertFalse(bbs_cfg_check.apply_offline(bad, self.cfg)[0])
        self.assertEqual(len(self.cfg.set_calls), 1)

    def test_two_threads(self):
        """ 1b.5: no exception, last one wins """
        first, second = good_cfg(), good_cfg()
        second['sysop'] = 'MD8SYP'
        results = []
        threads = [threading.Thread(target=lambda c=c: results.append(self.box.apply_cfg(c))) for c in (first, second)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, [(True, [], False)] * 2)
        self.assertEqual(self.cfg.live['sysop'], self.cfg.set_calls[-1]['sysop'])


class TestPartnerStates(unittest.TestCase):
    def test_states(self):
        """ 1b.6 """
        box = bare_bbs()
        box._fwd_cfg = {A: dict(port_id=1), B: dict(port_id=1, noConnect=True, reverseFWD=False),
                        C: dict(port_id=1, noConnect=True, reverseFWD=True), D: dict(port_id=1)}
        conn = mock.Mock()
        conn.get_dest_bbs_call.return_value = A
        conn._state, conn._mode, conn._tx_msg_BIDs, conn._created = 30, 'FBB', [], 0.0
        box._fwd_connections = [conn]
        box._pms_cfg = dict(user='MD1BBS', enable_fwd=True)
        box._fwd_BBS_q = {c: dict(bbs_fwd_q={}, bbs_fwd_timeout=0, bbs_fwd_error_c=0) for c in (A, B, C)}
        box._fwd_BBS_q[D] = dict(bbs_fwd_q={'1': {'typ': 'P', 'flag': 'F'}}, bbs_fwd_timeout=2e9, bbs_fwd_error_c=2)
        box._status = BBSStatus()
        box._status.note_error(D, 'timeout')
        box.get_fwdCfg = lambda call: box._fwd_cfg.get(call, {})
        box.get_bbsQ_vars = lambda: box._fwd_BBS_q
        box.get_fwd_connections = lambda: box._fwd_connections
        box.get_pms_cfg = lambda: box._pms_cfg
        states = box.get_partner_states()
        self.assertEqual({c: s['state'] for c, s in states.items()},
                         {A: 'connected', B: 'off', C: 'waiting', D: 'error'})
        self.assertEqual(states[A]['mode'], 'FBB')
        self.assertEqual((states[D]['last_err'], states[D]['queued_pn'], states[D]['next_try']), ('timeout', 1, 2e9))
        box._pms_cfg['enable_fwd'] = False
        box._status_snap = None
        self.assertEqual(box.get_partner_states()[C]['state'], 'pms')

    def test_no_db_no_file_no_config(self):
        """ MULTICAST>BBS-7: polled in the Tk thread every 2 s, so it must never touch the DB, a file or the
            config store (only memory of the BBS) """
        import builtins

        class Boom:
            def __getattr__(self, name):
                raise AssertionError(f'DB used: {name}')
        box = object.__new__(BBS)
        box._logTag = 't: '
        box._db = Boom()
        box._fwd_cfg = {A: dict(port_id=1), B: dict(port_id=1, noConnect=True)}
        box._pms_cfg = dict(user='MD1BBS', enable_fwd=True)
        box._fwd_BBS_q = {A: dict(bbs_fwd_q={'1': {'typ': 'B', 'flag': 'F'}}, bbs_fwd_timeout=0, bbs_fwd_error_c=0)}
        box._fwd_connections = []
        box._status = BBSStatus()
        real_open = builtins.open

        def no_open(*a, **k):
            raise AssertionError(f'file opened: {a[:1]}')
        with mock.patch('bbs.bbs_main.POPT_CFG', new=Boom()), mock.patch.object(builtins, 'open', no_open):
            states = box.get_partner_states()
            box._status_snap = None
            states2 = box.get_partner_states()
        self.assertIs(builtins.open, real_open)
        self.assertEqual(states[A]['queued_bl'], 1)
        self.assertEqual(states, states2)


if __name__ == '__main__':
    unittest.main()
