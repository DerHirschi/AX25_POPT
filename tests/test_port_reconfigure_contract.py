"""DEV-Core: the reconfigure contract (T2) checked against fake drivers, good and bad."""
import threading
import unittest

from tests.port_reconfigure_contract import ReconfigureContract


class _GoodPort:
    """ Takes over 'parm_note' live (dict swap), 'parm_tcp' needs a reopen """
    LIVE_KEYS = {'parm_note', 'parm_PortName'}

    def __init__(self):
        self._port_cfg = {'parm_PortName': 'P0', 'parm_note': 'a', 'parm_tcp': 10093}
        self.portname = 'P0'
        self._lock = threading.Lock()

    def reconfigure(self, new_cfg):
        changed = {k for k in set(new_cfg) | set(self._port_cfg)
                   if new_cfg.get(k) != self._port_cfg.get(k)}
        if not changed.issubset(self.LIVE_KEYS):
            return 'reopen'
        self._port_cfg = dict(new_cfg)
        return 'live'


class TestGoodDriver(ReconfigureContract, unittest.TestCase):
    def make_port(self):
        return _GoodPort()

    def live_change(self, cfg):
        cfg['parm_note'] = 'b'
        return cfg

    def restart_change(self, cfg):
        cfg['parm_tcp'] = 10094
        return cfg


class TestContractCatchesBadDrivers(unittest.TestCase):
    """ The contract must fail for drivers that break it """

    def _run(self, port_cls, test_name):
        class _T(ReconfigureContract, unittest.TestCase):
            def make_port(self):
                return port_cls()

            def live_change(self, cfg):
                cfg['parm_note'] = 'b'
                return cfg

            def restart_change(self, cfg):
                cfg['parm_tcp'] = 10094
                return cfg
        result = unittest.TestResult()
        _T(test_name).run(result)
        return result

    def test_good_driver_passes_all(self):
        for name in ('test_contract_live_change', 'test_contract_live_then_none_via_port_manager',
                     'test_contract_restart_change_changes_nothing', 'test_contract_answer_from_other_thread'):
            res = self._run(_GoodPort, name)
            self.assertTrue(res.wasSuccessful(), (name, res.failures, res.errors))

    def test_blocking_driver_fails(self):
        class _Slow(_GoodPort):
            def reconfigure(self, new_cfg):
                threading.Event().wait(0.3)
                return _GoodPort.reconfigure(self, new_cfg)
        self.assertFalse(self._run(_Slow, 'test_contract_live_change').wasSuccessful())

    def test_live_without_storing_cfg_fails(self):
        class _Forgets(_GoodPort):
            def reconfigure(self, new_cfg):
                return 'live'
        self.assertFalse(self._run(_Forgets, 'test_contract_live_then_none_via_port_manager').wasSuccessful())

    def test_reopen_that_changes_values_fails(self):
        class _Eager(_GoodPort):
            def reconfigure(self, new_cfg):
                self._port_cfg = dict(new_cfg)
                return 'reopen'
        self.assertFalse(self._run(_Eager, 'test_contract_restart_change_changes_nothing').wasSuccessful())


if __name__ == '__main__':
    unittest.main()
