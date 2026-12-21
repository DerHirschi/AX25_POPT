"""Pipe S1 = P2 (PRIO 60, planung/PIPE/SKIZZE_P2.md): the PipeManager is the one write path. Fake ports and fake
pipes, no PoPT start, no sockets: save/remove/start/stop, replacing closes the old pipe, port -1 on every running
port (S9), init_port twice gives one pipe, a failed start keeps the old config and pipe, status without a clear
address, the old names forward, a GUI thread save against the tasker beat."""
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import pipe_manager as pmod
from core.pipe_manager import PipeManager, cfg_key


class _Pipe:
    fail_dest = set()

    def __init__(self, cfg):
        self.cfg = dict(cfg)
        self.closed = 0
        self.beats = 0
        self.is_running = True

    def get_cfg_fm_pipe(self):
        return self.cfg

    def get_pipe_connection(self):
        return None

    def get_pipe_uid(self):
        return f"{self.cfg['pipe_parm_address_str'].split()[0]}:{self.cfg['pipe_parm_own_call']}"

    def is_error(self):
        return False

    def close_pipe(self, **kw):
        self.closed += 1
        self.is_running = False

    def cron_exec(self):
        self.beats += 1


class _Port:
    def __init__(self, pid, running=True):
        self.port_id = pid
        self.device_is_running = running
        self.pipes = {}

    def add_pipe(self, pipe_cfg=None, pipe=None):
        if pipe_cfg['pipe_parm_address_str'].split()[0] in _Pipe.fail_dest:
            return None
        pipe = _Pipe(pipe_cfg)
        old = self.pipes.get(pipe.get_pipe_uid())
        if old is not None:
            old.close_pipe()
        self.pipes[pipe.get_pipe_uid()] = pipe
        return pipe

    def del_pipe(self, pipe):
        if pipe.get_pipe_uid() in self.pipes:
            del self.pipes[pipe.get_pipe_uid()]
            return True
        return False


class _Cfg:
    """ POPT_CFG pipe functions on a dict """
    def __init__(self):
        self.d = {}

    def get_pipe_CFG(self):
        return dict(self.d)

    def set_pipe_CFG(self, cfg):
        self.d[cfg_key(cfg)] = cfg

    def del_pipe_CFG(self, key):
        self.d.pop(key, None)


def _ui(call='MD1ABC', dest='MD2XYZ', port=1, **kw):
    from cfg.default_config import getNew_pipe_cfg
    cfg = getNew_pipe_cfg()
    cfg.update(pipe_parm_own_call=call, pipe_parm_address_str=dest, pipe_parm_port=port, pipe_parm_Proto=False,
               pipe_parm_permanent=True, pipe_parm_backend='tcp-server', pipe_be_address=('192.0.2.7', 10093))
    cfg.update(kw)
    return cfg


class _Base(unittest.TestCase):
    def setUp(self):
        _Pipe.fail_dest = set()
        self.cfg = _Cfg()
        p = mock.patch.object(pmod, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        lp = mock.patch.object(pmod, 'logger')
        lp.start()
        self.addCleanup(lp.stop)
        self.ports = {0: _Port(0), 1: _Port(1), 2: _Port(2, running=False)}
        handler = mock.Mock()
        handler.get_all_ports = lambda: self.ports
        handler.get_port_by_index = lambda i: self.ports.get(i)
        self.mgr = PipeManager(handler)

    def pipes(self, pid):
        return list(self.ports[pid].pipes.values())


class TestValidate(_Base):
    def test_rules(self):
        self.assertEqual(self.mgr.validate(_ui()), [])
        keys = [e[1] for e in self.mgr.validate(_ui(call='x', dest='y z', port=99, pipe_parm_backend='nope'))]
        self.assertEqual(keys, ['pipe_err_call', 'pipe_err_dest', 'pipe_err_via', 'pipe_err_port', 'pipe_err_backend'])
        self.assertEqual([e[1] for e in self.mgr.validate(_ui(pipe_parm_backend='file'))], ['pipe_err_file'])
        self.assertEqual([e[1] for e in self.mgr.validate(_ui(pipe_be_address=('host.invalid', 10093)))],
                         ['pipe_err_addr'])
        self.assertEqual([e[1] for e in self.mgr.validate(_ui(pipe_parm_backend='serial', pipe_be_address=('', 0)))],
                         ['pipe_err_serial'])
        proto = _ui(pipe_parm_Proto=True, pipe_parm_address_str='', pipe_parm_port=-1)
        self.assertEqual(self.mgr.validate(proto), [])         # a proto pipe has no destination


class TestSaveRemove(_Base):
    def test_save_starts_and_stores(self):
        key, errs = self.mgr.save(_ui())
        self.assertEqual((key, errs), ('1-MD1ABC', []))
        self.assertIn('1-MD1ABC', self.cfg.d)
        self.assertEqual(len(self.pipes(1)), 1)

    def test_invalid_changes_nothing(self):
        key, errs = self.mgr.save(_ui(call='x'))
        self.assertEqual(key, '')
        self.assertTrue(errs)
        self.assertEqual(self.cfg.d, {})
        self.assertEqual(self.pipes(1), [])

    def test_second_with_same_key_refused(self):
        self.mgr.save(_ui())
        key, errs = self.mgr.save(_ui(dest='MD3QQQ'))
        self.assertEqual(errs[0][1], 'pipe_err_exists')
        self.assertEqual(self.cfg.d['1-MD1ABC']['pipe_parm_address_str'], 'MD2XYZ')

    def test_change_replaces_and_closes_old(self):
        self.mgr.save(_ui())
        old = self.pipes(1)[0]
        key, errs = self.mgr.save(_ui(dest='MD3QQQ'), old_key='1-MD1ABC')
        self.assertEqual(errs, [])
        self.assertEqual(old.closed, 1)
        self.assertEqual([p.cfg['pipe_parm_address_str'] for p in self.pipes(1)], ['MD3QQQ'])

    def test_move_to_other_port(self):
        self.mgr.save(_ui())
        key, errs = self.mgr.save(_ui(port=0), old_key='1-MD1ABC')
        self.assertEqual((key, errs), ('0-MD1ABC', []))
        self.assertEqual(self.pipes(1), [])
        self.assertEqual(len(self.pipes(0)), 1)
        self.assertEqual(sorted(self.cfg.d), ['0-MD1ABC'])

    def test_failed_start_keeps_old(self):
        self.mgr.save(_ui())
        _Pipe.fail_dest = {'MD3QQQ'}
        key, errs = self.mgr.save(_ui(dest='MD3QQQ'), old_key='1-MD1ABC')
        self.assertEqual(errs[0][1], 'pipe_err_start')
        self.assertEqual(self.cfg.d['1-MD1ABC']['pipe_parm_address_str'], 'MD2XYZ')
        self.assertEqual([p.cfg['pipe_parm_address_str'] for p in self.pipes(1)], ['MD2XYZ'])
        self.assertTrue(self.pipes(1)[0].is_running)
        self.assertIn('failed', self.mgr.status('1-MD1ABC')['last_error'])

    def test_proto_pipe_only_stored(self):
        key, errs = self.mgr.save(_ui(pipe_parm_Proto=True, pipe_parm_port=-1))
        self.assertEqual((key, errs), ('-1-MD1ABC', []))
        self.assertEqual(self.pipes(0) + self.pipes(1), [])

    def test_temp_pipe_started_not_stored(self):
        key, errs = self.mgr.save(_ui(pipe_parm_permanent=False))
        self.assertEqual(errs, [])
        self.assertEqual(self.cfg.d, {})
        self.assertEqual(len(self.pipes(1)), 1)

    def test_remove(self):
        self.mgr.save(_ui())
        pipe = self.pipes(1)[0]
        self.assertTrue(self.mgr.remove('1-MD1ABC'))
        self.assertEqual((self.cfg.d, self.pipes(1), pipe.closed), ({}, [], 1))
        self.assertFalse(self.mgr.remove('1-MD1ABC'))


class TestRunTime(_Base):
    def test_port_minus_one_on_every_running_port(self):
        self.mgr.save(_ui(port=-1))
        self.assertEqual((len(self.pipes(0)), len(self.pipes(1)), len(self.pipes(2))), (1, 1, 0))
        self.ports[2].device_is_running = True
        self.mgr.init_port(2)                                   # a port started later gets it too
        self.assertEqual(len(self.pipes(2)), 1)
        self.assertTrue(self.mgr.stop('-1-MD1ABC'))
        self.assertEqual(self.pipes(0) + self.pipes(1) + self.pipes(2), [])
        self.assertTrue(self.mgr.start('-1-MD1ABC'))

    def test_init_port_twice_one_pipe(self):
        self.cfg.set_pipe_CFG(_ui())
        self.mgr.init_port(1)
        first = self.pipes(1)[0]
        self.mgr.init_port(1)
        self.assertEqual(len(self.pipes(1)), 1)
        self.assertEqual(first.closed, 1)

    def test_status_masked_and_off(self):
        self.mgr.save(_ui())
        self.cfg.set_pipe_CFG(_ui(call='MD4ABC', port=0, pipe_parm_permanent=True))
        self.mgr.stop('0-MD4ABC')
        rows = {r['key']: r for r in self.mgr.status()}
        self.assertEqual(rows['1-MD1ABC']['state'], 'up')
        self.assertEqual(rows['0-MD4ABC']['state'], 'off')
        self.assertNotIn('192.0.2.7', repr(rows))
        self.assertEqual(rows['1-MD1ABC']['dest'], 'MD2XYZ')
        self.assertEqual(self.mgr.status('nope'), {})

    def test_task_only_running_ports_and_old_names(self):
        self.mgr.save(_ui(port=1))
        self.mgr.pipeTool_task()
        self.assertEqual(self.pipes(1)[0].beats, 1)
        self.ports[1].device_is_running = False
        self.mgr.task()
        self.assertEqual(self.pipes(1)[0].beats, 1)
        self.mgr.close_all_pipes()                              # old name, also ports that are down (S8)
        self.assertEqual(self.pipes(1)[0].closed, 1)

    def test_gui_save_against_tasker(self):
        stop = threading.Event()
        errors = []

        def beat():
            while not stop.is_set():
                try:
                    self.mgr.task()
                    self.mgr.status()
                except Exception as ex:     # noqa: BLE001 - the test collects every error
                    errors.append(ex)
        th = threading.Thread(target=beat)
        th.start()
        try:
            for i in range(200):
                self.mgr.save(_ui(dest=f'MD2X{i % 10}'), old_key='1-MD1ABC' if i else '')
        finally:
            stop.set()
            th.join(5)
        self.assertEqual(errors, [])
        self.assertEqual(len(self.pipes(1)), 1)


class TestConnection(_Base):
    def test_attach_detach(self):
        conn = mock.Mock()
        conn.set_pipe.return_value = True
        self.assertTrue(self.mgr.attach_to_conn(conn, {'x': 1}))
        conn.set_pipe.assert_called_once_with(pipe_cfg={'x': 1})
        conn.pipe = object()
        self.assertTrue(self.mgr.detach_from_conn(conn))
        conn.del_pipe_fm_conn.assert_called_once()
        conn.pipe = None
        self.assertFalse(self.mgr.detach_from_conn(conn))
        conn.set_pipe.side_effect = RuntimeError('x')
        self.assertFalse(self.mgr.attach_to_conn(conn))


if __name__ == '__main__':
    unittest.main()
