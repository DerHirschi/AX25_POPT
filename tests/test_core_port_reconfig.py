"""DEV-Core T2: port settings taken over live, restart only when needed (PortManager.apply_port_cfg)."""
import types
import unittest
from unittest import mock

from core import port_manager as pm_mod
from core.port_manager import PortManager, changed_port_keys

BASE = dict(parm_PortNr=1, parm_PortName='P1', parm_PortTyp='TELNET',
            parm_PortParm=('192.0.2.10', 10093), parm_mon_clr_tx='red',
            parm_telnet=dict(banner='hi'))


class _Port:
    def __init__(self, cfg, answer=None, fail=False):
        self._port_cfg = dict(cfg)
        self.portname = cfg.get('parm_PortName', '')
        self.calls = []
        if answer is not None or fail:
            def reconfigure(new_cfg):
                self.calls.append(new_cfg)
                if fail:
                    raise RuntimeError('boom')
                if answer == 'live':
                    self._port_cfg = dict(new_cfg)
                return answer
            self.reconfigure = reconfigure


def _apply(port, new_cfg, port_id=1):
    pm = types.SimpleNamespace(ax25_ports={} if port is None else {port_id: port},
                               _apply_display_keys=PortManager._apply_display_keys)
    with mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFG_fm_id', return_value=dict(new_cfg)):
        return PortManager.apply_port_cfg(pm, port_id)


class TestChangedKeys(unittest.TestCase):

    def test_changed(self):
        self.assertEqual(changed_port_keys(dict(a=1, b=2), dict(a=1, b=3, c=4)), {'b', 'c'})
        self.assertEqual(changed_port_keys({}, {}), set())
        self.assertEqual(changed_port_keys(None, dict(a=1)), {'a'})


class TestApplyPortCfg(unittest.TestCase):

    def test_nothing_changed(self):
        port = _Port(BASE)
        self.assertEqual(_apply(port, BASE), 'none')

    def test_no_port_running(self):
        self.assertEqual(_apply(None, BASE), 'reinit')

    def test_port_disabled(self):
        self.assertEqual(_apply(_Port(BASE), {}), 'reinit')

    def test_name_and_colour_live_without_reconfigure(self):
        port = _Port(BASE)
        new = dict(BASE, parm_PortName='NEU', parm_mon_clr_tx='blue')
        self.assertEqual(_apply(port, new), 'live')
        self.assertEqual(port.portname, 'NEU')
        self.assertEqual(port._port_cfg['parm_mon_clr_tx'], 'blue')
        self.assertEqual(_apply(port, new), 'none')

    def test_other_key_without_reconfigure_needs_restart(self):
        port = _Port(BASE)
        self.assertEqual(_apply(port, dict(BASE, parm_telnet=dict(banner='neu'))), 'reinit')

    def test_reconfigure_live(self):
        port = _Port(BASE, answer='live')
        new = dict(BASE, parm_telnet=dict(banner='neu'), parm_PortName='NEU')
        self.assertEqual(_apply(port, new), 'live')
        self.assertEqual(len(port.calls), 1)
        self.assertEqual(port.portname, 'NEU')
        self.assertEqual(_apply(port, new), 'none')

    def test_reconfigure_reopen_or_new_object(self):
        for answer in ('reopen', 'new_object'):
            port = _Port(BASE, answer=answer)
            self.assertEqual(_apply(port, dict(BASE, parm_PortParm=('192.0.2.10', 10094))), 'reinit')
            self.assertEqual(port.portname, 'P1')

    def test_reconfigure_error_means_restart(self):
        port = _Port(BASE, fail=True)
        self.assertEqual(_apply(port, dict(BASE, parm_telnet=dict(banner='neu'))), 'reinit')

    def test_reconfigure_gets_a_copy(self):
        port = _Port(BASE, answer='reopen')
        new = dict(BASE, parm_PortParm=('192.0.2.10', 10094))
        _apply(port, new)
        port.calls[0]['parm_PortName'] = 'X'
        self.assertEqual(new['parm_PortName'], 'P1')


if __name__ == '__main__':
    unittest.main()
