import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Fern-S2 I (DEV-GUI-2, CONFIG>KOORDINATION-140 18-21): pipe.cfgs, pipe.remove, pipe.detach on the facade (own
calls: port_calls of the core) - contract, tuples as lists, unknown key / channel / no pipe as job_done errors, limits, rights.
Fake PipeManager, calls MD<n>xxx, RFC 5737.
"""
import unittest

import core.pipe_ui_port  # noqa: F401  registers pipe.*
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryRefused
from test_ui_port_s2_facade import Conn, fake_core
from ui_port_area_check import AreaContract
from ui_port_area_jobs import JobsMixin

CFG = {'pipe_parm_own_call': 'MD1XYZ', 'pipe_parm_port': 1, 'pipe_be_address': ('192.0.2.5', 10093),
       'pipe_parm_cmd_pf': (False, False), 'pipe_parm_pipe_tx': '', 'pipe_parm_pipe_rx': ''}


class FakePipes:
    def __init__(self):
        self.cfgs = {'MD1XYZ-1': dict(CFG)}
        self.detached = []
        self.saved = []

    @staticmethod
    def validate(cfg):
        return [] if cfg.get('pipe_parm_own_call') else [('pipe_parm_own_call', 'pipe_err_call', ('',))]

    def save(self, cfg, old_key=''):
        problems = self.validate(cfg)
        if problems:
            return '', problems
        if cfg.get('pipe_parm_backend') == 'broken':
            return '', [('pipe_parm_backend', 'pipe_err_start', ('connection refused',))]
        self.saved.append((dict(cfg), old_key))
        return 'MD1XYZ-1', []

    def list_cfgs(self):
        return {k: dict(v) for k, v in self.cfgs.items()}

    def remove(self, key):
        return self.cfgs.pop(key, None) is not None

    def detach_from_conn(self, conn):
        if getattr(conn, 'pipe', None) is None:
            return False
        self.detached.append(conn.ch_index)
        conn.pipe = None
        return True


def core_with():
    conn = Conn(3)
    conn.pipe = object()
    other = Conn(4)
    other.pipes = []
    other.set_pipe = lambda pipe_cfg=None: other.pipes.append(pipe_cfg) or pipe_cfg.get('pipe_parm_backend') != 'x'
    core = fake_core({3: conn, 4: other})
    core.pipe_manager = FakePipes()
    return core


class TestPipeUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.pipe_ui_port'
    AREA = 'pipe'
    SAMPLE_ARGS = {'key': 'MD1XYZ-1', 'ch_id': 3, 'cfg': {}}

    def make_core(self):
        return core_with()


class TestPipe(JobsMixin, unittest.TestCase):
    def setUp(self):
        self.setup_facade(core_with())

    def test_cfgs_with_lists(self):
        got = self.admin.query('pipe.cfgs')
        self.assertEqual(list(got), ['MD1XYZ-1'])
        self.assertEqual(list(got['MD1XYZ-1']['pipe_be_address']), ['192.0.2.5', 10093])
        with self.assertRaises(QueryRefused):
            self.operator.query('pipe.cfgs')            # addresses and paths: admin

    def test_no_manager_no_pipes(self):
        del self.core.pipe_manager
        self.assertEqual(self.admin.query('pipe.cfgs'), {})
        self.assertFalse(self.run_job(self.admin, 'pipe.remove', key='MD1XYZ-1')['ok'])

    def test_remove(self):
        self.assertTrue(self.run_job(self.admin, 'pipe.remove', key='MD1XYZ-1')['ok'])
        done = self.run_job(self.admin, 'pipe.remove', key='MD1XYZ-1')
        self.assertFalse(done['ok'])
        self.assertIn('no such pipe', done['error'])

    def test_remove_key_limits(self):
        for key in ('', 'X' * 65):
            with self.assertLogs('PoPT', 'ERROR'):           # a limit is a ValueError (REGISTRIEREN.md)
                done = self.run_job(self.admin, 'pipe.remove', key=key)
            self.assertFalse(done['ok'], key)
        self.assertEqual(list(self.core.pipe_manager.cfgs), ['MD1XYZ-1'])

    def test_of(self):
        """ KOORDINATION>GUI-2-64: the connection of a channel for a new pipe on it """
        got = self.admin.query('pipe.of', ch_id=3)
        self.assertEqual((got['ch_id'], got['pipe']), (3, True))
        self.assertEqual(set(got), {'ch_id', 'my_call', 'port_id', 'pipe'})
        self.assertFalse(self.admin.query('pipe.of', ch_id=4)['pipe'])
        self.assertIsNone(self.admin.query('pipe.of', ch_id=9))
        with self.assertRaises(QueryRefused):
            self.operator.query('pipe.of', ch_id=3)

    def test_detach(self):
        self.assertTrue(self.run_job(self.admin, 'pipe.detach', ch_id=3)['ok'])
        self.assertEqual(self.core.pipe_manager.detached, [3])
        self.assertIn('no pipe', self.run_job(self.admin, 'pipe.detach', ch_id=4)['error'])
        self.assertIn('no connection', self.run_job(self.admin, 'pipe.detach', ch_id=9)['error'])

    def test_save_tuples_back_and_old_key(self):
        cfg = dict(CFG, pipe_be_address=['192.0.2.5', 10093], pipe_parm_cmd_pf=[True, False])
        done = self.run_job(self.admin, 'pipe.save', cfg=cfg, old_key='MD1XYZ-2')
        self.assertTrue(done['ok'], done)
        saved, old_key = self.core.pipe_manager.saved[-1]
        self.assertEqual((saved['pipe_be_address'], saved['pipe_parm_cmd_pf'], old_key),
                         (('192.0.2.5', 10093), (True, False), 'MD1XYZ-2'))

    def test_save_problems_come_back_translatable(self):
        from core.pipe_ui_port import problems_of
        done = self.run_job(self.admin, 'pipe.save', cfg=dict(CFG, pipe_parm_own_call=''))
        self.assertFalse(done['ok'])
        self.assertEqual(problems_of(done['error']), [('pipe_parm_own_call', 'pipe_err_call', ('',))])
        done = self.run_job(self.admin, 'pipe.save', cfg=dict(CFG, pipe_parm_backend='broken'))
        self.assertEqual(problems_of(done['error']),
                         [('pipe_parm_backend', 'pipe_err_start', ('connection refused',))])
        self.assertIsNone(problems_of('channel 3: no connection'))
        self.assertIsNone(problems_of('pipe problems: not json'))

    def test_attach(self):
        from core.pipe_ui_port import problems_of
        done = self.run_job(self.admin, 'pipe.attach', ch_id=4, cfg=dict(CFG, pipe_be_address=['192.0.2.5', 1]))
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.core.conns[4].pipes[-1]['pipe_be_address'], ('192.0.2.5', 1))
        done = self.run_job(self.admin, 'pipe.attach', ch_id=4, cfg=dict(CFG, pipe_parm_backend='x'))
        self.assertEqual(problems_of(done['error']), [('pipe_parm_backend', 'pipe_err_start', ('',))])
        done = self.run_job(self.admin, 'pipe.attach', ch_id=4, cfg=dict(CFG, pipe_parm_own_call=''))
        self.assertEqual(problems_of(done['error'])[0][1], 'pipe_err_call')
        self.assertIn('no connection', self.run_job(self.admin, 'pipe.attach', ch_id=9, cfg=CFG)['error'])

    def test_save_and_attach_admin_only(self):
        # KOORDINATION>GUI-2-60 (DEV-Core): a pipe sets paths, TCP server ports and serial devices on the PoPT computer
        for name, args in (('pipe.save', {'cfg': CFG}), ('pipe.attach', {'ch_id': 4, 'cfg': CFG})):
            for client in (self.operator, self.viewer):
                with self.assertRaises(CommandRefused):
                    client.call(name, **args)

    def test_commands_admin_only(self):
        for name, args in (('pipe.remove', {'key': 'MD1XYZ-1'}), ('pipe.detach', {'ch_id': 3})):
            with self.assertRaises(CommandRefused):
                self.operator.call(name, **args)

    def test_own_calls_are_the_cores_port_calls(self):
        from core.ui_port import QUERIES
        self.assertNotIn('pipe.own_calls', QUERIES)         # CORE>GUI-2-6: port_calls(port_id) of the core
        self.assertIn('port_calls', QUERIES)


class TestAreasLoad(unittest.TestCase):
    def test_the_three_modules_load(self):
        from core.ui_port import areas
        got = areas.load(('converse.converse_ui_port', 'core.net_inventory.ui_port', 'core.pipe_ui_port'))
        self.assertTrue(all(v == '' for v in got.values()), got)
        for name in ('converse.converse_ui_port', 'core.net_inventory.ui_port', 'core.pipe_ui_port'):
            self.assertIn(name, areas.AREA_MODULES)


if __name__ == '__main__':
    unittest.main()
