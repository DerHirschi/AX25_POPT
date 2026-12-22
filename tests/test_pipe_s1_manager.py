"""Pipe S1 = P2 / S6 (PRIO 60): the PipeManager is the one write path; since S6 it runs the pipes in core/pipe with
the AX.25 endpoints of DEV-AX25. Fake ports, fake backends, a loop without thread, no PoPT start, no sockets: save/remove/start/stop, replacing closes the old pipe, port -1 on every running
port (S9), init_port twice gives one pipe, a failed start keeps the old config and pipe, status without a clear
address, the old names forward, a GUI thread save against the tasker beat."""
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import pipe_manager as pmod
from core.pipe_manager import PipeManager, cfg_key
from core.pipe.backends.base import Backend
from core.pipe.loop import Channel


class _Backend(Backend):
    """ stands in for make_backend(): no files, no sockets """
    kind = 'fake'
    fail_dest = set()
    made = []

    def __init__(self, cfg):
        super().__init__()
        if (cfg['pipe_parm_address_str'].split() or [''])[0] in _Backend.fail_dest:
            raise OSError('fake start failure')
        self.cfg = dict(cfg)
        self.closed = 0
        self._set_state('up')
        _Backend.made.append(self)

    def write(self, data):
        return len(data)

    def close(self):
        self.closed += 1
        self._set_state('off')


class _Loop:
    """ PipeLoop without a thread: add/remove/put/stop only """
    def __init__(self):
        self.channels = []
        self.stopped = False

    def add(self, backend, limit=64 * 1024, name='', line_mode='raw'):
        return self.add_channel(Channel(backend, limit, name=name, line_mode=line_mode))

    def add_channel(self, ch):
        self.channels.append(ch)
        return ch

    def remove(self, ch, wait_s=2.0):
        if ch in self.channels:
            self.channels.remove(ch)
        ch.backend.close()
        ch.closed = True
        return True

    def put(self, ch, data, partial=True):
        return ch.to_backend.put(data, partial=partial)

    def stop(self, timeout=2.0):
        for ch in list(self.channels):
            self.remove(ch)
        self.stopped = True


class _Port:
    def __init__(self, pid, running=True):
        self.port_id = pid
        self.device_is_running = running
        self.pipes = {}                 # old AX25Pipe objects (none in these tests)
        self.eps = []

    def add_ui_endpoint(self, ep):
        if any(old.uid == ep.uid for old in self.eps):
            return False
        self.eps.append(ep)
        return True

    def remove_ui_endpoint(self, ep):
        if ep in self.eps:
            self.eps.remove(ep)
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
        _Backend.fail_dest = set()
        _Backend.made = []
        self.cfg = _Cfg()
        self.loop = _Loop()
        for name, val in (('make_backend', lambda cfg, port_id=-1, reconnect=True: _Backend(cfg)),
                          ('PipeLoop', lambda: self.loop)):
            pt = mock.patch.object(pmod, name, val)
            pt.start()
            self.addCleanup(pt.stop)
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
        """ the UI endpoints on a port """
        return list(self.ports[pid].eps)

    def backends(self):
        return [ch.backend for ch in self.loop.channels]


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
        old = self.backends()[0]
        key, errs = self.mgr.save(_ui(dest='MD3QQQ'), old_key='1-MD1ABC')
        self.assertEqual(errs, [])
        self.assertEqual(old.closed, 1)
        self.assertEqual([p.dest for p in self.pipes(1)], ['MD3QQQ'])
        self.assertEqual(len(self.backends()), 1)

    def test_move_to_other_port(self):
        self.mgr.save(_ui())
        key, errs = self.mgr.save(_ui(port=0), old_key='1-MD1ABC')
        self.assertEqual((key, errs), ('0-MD1ABC', []))
        self.assertEqual(self.pipes(1), [])
        self.assertEqual(len(self.pipes(0)), 1)
        self.assertEqual(sorted(self.cfg.d), ['0-MD1ABC'])

    def test_failed_start_keeps_old(self):
        self.mgr.save(_ui())
        _Backend.fail_dest = {'MD3QQQ'}
        key, errs = self.mgr.save(_ui(dest='MD3QQQ'), old_key='1-MD1ABC')
        self.assertEqual(errs[0][1], 'pipe_err_start')
        self.assertEqual(self.cfg.d['1-MD1ABC']['pipe_parm_address_str'], 'MD2XYZ')
        self.assertEqual([p.dest for p in self.pipes(1)], ['MD2XYZ'])
        self.assertEqual([b.state for b in self.backends()], ['up'])
        self.assertIn('not applied', self.mgr.status('1-MD1ABC')['last_error'])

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
        backend = self.backends()[0]
        self.assertTrue(self.mgr.remove('1-MD1ABC'))
        self.assertEqual((self.cfg.d, self.pipes(1), backend.closed), ({}, [], 1))
        self.assertFalse(self.mgr.remove('1-MD1ABC'))


class TestRunTime(_Base):
    def test_port_minus_one_on_every_running_port(self):
        self.mgr.save(_ui(port=-1))
        self.assertEqual((len(self.pipes(0)), len(self.pipes(1)), len(self.pipes(2))), (1, 1, 0))
        self.ports[2].device_is_running = True
        self.mgr.init_port(2)                                   # a port started later gets it too
        self.assertEqual(len(self.pipes(2)), 1)
        self.assertEqual(len(self.backends()), 1)               # one backend for all ports
        self.assertEqual(self.mgr.status('-1-MD1ABC')['ports'], [0, 1, 2])
        self.assertTrue(self.mgr.stop('-1-MD1ABC'))
        self.assertEqual(self.pipes(0) + self.pipes(1) + self.pipes(2), [])
        self.assertTrue(self.mgr.start('-1-MD1ABC'))

    def test_init_port_twice_one_pipe(self):
        self.cfg.set_pipe_CFG(_ui())
        self.mgr.init_port(1)
        first = self.pipes(1)[0]
        self.mgr.init_port(1)
        self.assertEqual(len(self.pipes(1)), 1)
        self.assertIsNot(self.pipes(1)[0], first)               # endpoint replaced
        self.assertEqual(len(self.backends()), 1)               # the backend stays
        self.assertEqual(self.backends()[0].closed, 0)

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

    def test_close_port_and_close_all(self):
        self.mgr.save(_ui(port=-1))
        backend = self.backends()[0]
        self.mgr.close_port(0)
        self.assertEqual((len(self.pipes(0)), len(self.pipes(1)), backend.closed), (0, 1, 0))
        self.mgr.close_port(1)                                  # last port: the backend closes
        self.assertEqual((self.pipes(1), backend.closed), ([], 1))
        self.mgr.save(_ui(call='MD5ABC', port=1))
        self.mgr.pipeTool_task()
        self.mgr.close_all_pipes()                              # old name
        self.assertTrue(self.loop.stopped)
        self.assertEqual(self.pipes(1), [])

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
        self.assertEqual(len(self.backends()), 1)


class _Conn:
    def __init__(self, port):
        self.uid = 'MD2XYZ:MD1ABC-5'
        self.my_call_str = 'MD1ABC-5'
        self.own_port = port
        self.l3_state_id = 5
        self.app_bind = self.pipe = self.ft_obj = self.l3_link = None
        self.disco = []
        self.parm_PacLen = 64
        self.app = {}

    def _port_job(self, fn, args=(), key=None):
        fn(*args)
        return True

    def set_app_bind(self, binder):
        self.app_bind = binder
        return True

    def app_params(self, **kw):
        self.app.update(kw)

    def request_conn_disco(self, reason=''):
        self.disco.append(reason)

    @property
    def pipe(self):
        return self.app_bind

    @pipe.setter
    def pipe(self, value):
        pass

    def del_pipe_fm_conn(self):
        self.app_bind.detach(self, 'pipe removed')


class TestConnection(_Base):
    def proto(self, **kw):
        cfg = _ui(call='MD1ABC-5', pipe_parm_Proto=True, pipe_parm_port=-1, pipe_parm_address_str='', **kw)
        self.cfg.set_pipe_CFG(cfg)                              # proto pipes are stored (station settings)
        return cfg

    def test_attach_builds_endpoint_and_params(self):
        conn = _Conn(self.ports[1])
        self.assertTrue(self.mgr.attach_to_conn(conn, self.proto(pipe_parm_PacLen=200, pipe_parm_MaxFrame=4)))
        self.assertIsNotNone(conn.app_bind)
        self.assertEqual((conn.parm_PacLen, conn.app), (200, {'maxframe': 4}))      # DOKU>CORE-2 fixed
        row = self.mgr.status('-1-MD1ABC-5')
        self.assertEqual((row['kind'], row['conn_uid'], row['port'], row['state']), ('conn', conn.uid, 1, 'up'))

    def test_detach_and_end_cleans_up(self):
        conn = _Conn(self.ports[1])
        self.mgr.attach_to_conn(conn, self.proto())
        backend = self.backends()[0]
        self.assertTrue(self.mgr.detach_from_conn(conn))
        self.assertEqual((conn.disco, conn.app_bind), ([], None))   # link stays, binding free
        self.mgr.task()                                         # on_end came: channel away
        self.assertEqual((self.backends(), backend.closed), ([], 1))
        self.assertEqual(self.mgr.status('-1-MD1ABC-5')['state'], 'off')

    def test_detached_pipe_is_not_closed_before_task(self):
        # TESTWACHE>CORE-1: detach, then backend error / port close / exit before task() saw the on_end
        conn = _Conn(self.ports[1])
        self.mgr.attach_to_conn(conn, self.proto())
        self.assertTrue(self.mgr.detach_from_conn(conn))
        self.backends()[0]._set_state('error', 'server gone')
        self.mgr.task()
        self.mgr.close_port(1)
        self.mgr.close_all()
        self.assertEqual(conn.disco, [])                        # the link stays

    def test_backend_error_ends_link(self):
        conn = _Conn(self.ports[1])
        self.mgr.attach_to_conn(conn, self.proto())
        self.backends()[0]._set_state('error', 'server gone')
        self.mgr.task()
        self.assertEqual(conn.disco, ['pipe: server gone'])
        self.mgr.task()
        self.assertEqual(self.backends(), [])
        self.assertIn('server gone', self.mgr.status('-1-MD1ABC-5')['last_error'])

    def test_refused_and_no_cfg(self):
        conn = _Conn(self.ports[1])
        conn.app_bind = object()                                # TNC emulator already bound
        self.assertFalse(self.mgr.attach_to_conn(conn, self.proto()))
        self.mgr.task()
        self.assertEqual(self.backends(), [])
        self.assertIn('refused', self.mgr.status('-1-MD1ABC-5')['last_error'])
        with mock.patch.object(self.cfg, 'get_pipe_CFG_fm_UID', create=True, return_value={}):
            self.assertFalse(self.mgr.attach_to_conn(_Conn(self.ports[1])))

    def test_old_pipe_object_detach(self):
        conn = mock.Mock()
        conn.uid = 'MD9AAA:MD1ABC'
        conn.pipe = object()
        self.assertTrue(self.mgr.detach_from_conn(conn))
        conn.del_pipe_fm_conn.assert_called_once()
        conn.pipe = None
        self.assertFalse(self.mgr.detach_from_conn(conn))


if __name__ == '__main__':
    unittest.main()
