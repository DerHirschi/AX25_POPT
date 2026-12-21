"""SECURITY-57: a NEW pipe TCP server listens on 127.0.0.1 by default (stored configs keep their address);
a pipe server that does not listen on loopback only warns in the log and as a security notice."""
import inspect
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25UI_Pipe as up
from cfg.default_config import PIPE_TCP_DEFAULT_ADDR

TEST_PORT = 10093


class _Sec:
    def __init__(self, fail=False):
        self.notices = []
        self.fail = fail

    def notice(self, *args, **kwargs):
        if self.fail:
            raise RuntimeError('boom')
        self.notices.append((args, kwargs))
        return 1

    def register_service(self, *args, **kwargs):
        pass


def _server_cfg(addr=None):
    cfg = up.getNew_pipe_cfg()
    cfg.update(pipe_parm_own_call='MD1ABC', pipe_parm_address_str='MD2XYZ', pipe_parm_port=1,
               pipe_parm_Proto=False, pipe_parm_permanent=True, pipe_parm_backend='tcp-server')
    if addr is not None:
        cfg['pipe_be_address'] = addr
    return cfg


class TestDefault(unittest.TestCase):

    def test_default_is_loopback(self):
        self.assertEqual(PIPE_TCP_DEFAULT_ADDR[0], '127.0.0.1')
        self.assertTrue(up.is_loopback(PIPE_TCP_DEFAULT_ADDR[0]))

    def test_gui_dialogs_use_the_default(self):
        from gui.settings import guiPipeToolSettings, guiStationSettings
        for mod in (guiPipeToolSettings, guiStationSettings):
            src = inspect.getsource(mod)
            self.assertNotIn("'0.0.0.0', 8023", src, mod.__name__)
            self.assertIn("get('pipe_be_address', PIPE_TCP_DEFAULT_ADDR)", src, mod.__name__)

    def _bind(self, cfg):
        sock = mock.Mock()
        sec = _Sec()
        with mock.patch.object(up.socket, 'socket', return_value=sock), \
                mock.patch.object(up, 'get_security', return_value=sec), \
                mock.patch.object(up, 'PIPE_TCP_DEFAULT_ADDR', ('127.0.0.1', TEST_PORT)):
            up.AX25Pipe(pipe_cfg=cfg)
        return sock, sec

    def test_new_pipe_without_address_binds_loopback(self):
        sock, sec = self._bind(_server_cfg())
        sock.bind.assert_called_once_with(('127.0.0.1', TEST_PORT))
        self.assertEqual(sec.notices, [])

    def test_stored_address_is_kept_and_warned(self):
        sock, sec = self._bind(_server_cfg(('0.0.0.0', TEST_PORT + 1)))
        sock.bind.assert_called_once_with(('0.0.0.0', TEST_PORT + 1))     # unchanged
        self.assertEqual(len(sec.notices), 1)


class TestWarning(unittest.TestCase):

    def _warn(self, host, sec=None):
        sec = sec or _Sec()
        with mock.patch.object(up, 'get_security', return_value=sec):
            with self.assertLogs(up.logger, level='WARNING') as logs:
                up.logger.warning('marker')            # assertLogs needs at least one record
                warned = up.warn_pipe_server_not_loopback(host, TEST_PORT, 3)
        return warned, sec, '\n'.join(logs.output)

    def test_loopback_no_warning(self):
        for host in ('127.0.0.1', '127.0.0.5', '::1', 'localhost'):
            warned, sec, out = self._warn(host)
            self.assertFalse(warned, host)
            self.assertEqual(sec.notices, [])
            self.assertNotIn('not only on loopback', out)

    def test_wildcard_warns_and_names_it(self):
        warned, sec, out = self._warn('0.0.0.0')
        self.assertTrue(warned)
        self.assertIn('all addresses (0.0.0.0)', out)
        args, kwargs = sec.notices[0]
        self.assertEqual(args[:2], ('pipe', 'open_service'))
        self.assertEqual(kwargs['severity'], 'warn')
        self.assertEqual(kwargs['ref'], 'port:3')

    def test_lan_address_is_masked(self):
        warned, sec, out = self._warn('192.0.2.17')
        self.assertTrue(warned)
        self.assertNotIn('192.0.2.17', out)
        self.assertNotIn('192.0.2.17', sec.notices[0][1]['text'])
        self.assertIn('host-', out)

    def test_notice_error_never_raises(self):
        warned, _sec, out = self._warn('0.0.0.0', sec=_Sec(fail=True))
        self.assertTrue(warned)
        self.assertIn('security notice failed', out)


if __name__ == '__main__':
    unittest.main()
