import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R58 (KOORDINATION>FILETRANSFER-45/46): the facade of the FT manager and the accept bar
(ax25/ax25_ft/ft_ui_port.py, area module), with the area contract test of core/ui_port/REGISTRIEREN.md 3.
Conditions of the coordination tested here:
1 everything local_only, ft.paths admin
2 ft.answer (operator) only accept / deny; always / never write the config: ft.answer_remember, admin
3 ft.rows / ft.asks / ft.history / ft.uploads at most ROWS_MAX, plain copies
4 ft.upload_discard only through share_upload.discard, call / name checked strictly (traversal, NUL, link), audit
5 ft.history_clear and ft.remember_call with an audit line, the call checked
6 ft.abort / ft.pause / ft.wait: the key must hit a running transfer, seconds 0..3600, strict types
7 ft.history: a read error is a reason; ft.uploads slow (worker)
Temp folders only, calls invented (MD<n>xxx).
"""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import ft_ask, ft_history, share_upload
from ax25.ax25_ft import ft_ui_port
from core.ui_port import commands, queries
from core.ui_port.commands import CommandRefused

try:
    from tests.ft_facade_fake import Facade
    from tests.test_ui_port_s2_facade import fake_core
    from tests.ui_port_area_check import AreaContract
except ImportError:
    from ft_facade_fake import Facade
    from test_ui_port_s2_facade import fake_core
    from ui_port_area_check import AreaContract

NEW_QUERIES = {'ft.rows': 'operator', 'ft.asks': 'operator', 'ft.history': 'admin', 'ft.uploads': 'operator',
               'ft.paths': 'admin'}
NEW_COMMANDS = {'ft.ask_available': 'operator', 'ft.answer': 'operator', 'ft.answer_remember': 'admin',
                'ft.remember_call': 'admin', 'ft.history_clear': 'admin', 'ft.upload_discard': 'admin',
                'ft.abort': 'operator', 'ft.pause': 'operator', 'ft.wait': 'operator'}


def transfer(name='a.txt'):
    ft = SimpleNamespace(param_filename=f'/x/{name}', dir='TX', param_protocol='AutoBin', raw_data_len=10,
                         time_start=0, done=False, pause=False, param_wait=0, ask_req=None, _init_pending=False,
                         ri_spec=None, e=False, class_protocol=None, got=[],
                         get_ft_can_pause=lambda: True, get_ft_active_status=lambda: True)
    ft.request_abort = lambda: ft.got.append('abort')
    ft.request_pause = lambda: ft.got.append('pause')
    ft.request_wait = lambda s: ft.got.append(('wait', s))
    return ft


def connection(ch, running=None, queue=()):
    return SimpleNamespace(ch_index=ch, to_call_str='MD1ABC', to_call_str_add='MD1ABC', is_link_remote=False,
                           cli_remote=True, port_id=0, port_name='P0', ft_queue=list(queue), ft_obj=running,
                           cli=SimpleNamespace(stat_identifier=SimpleNamespace(didadit=False)))


class TestFtUiPortContract(AreaContract, unittest.TestCase):
    """ core/ui_port/REGISTRIEREN.md 3: names, docs, roles, local_only, plain answers over the wire """
    MODULE = 'ax25.ax25_ft.ft_ui_port'
    AREA = 'ft'
    SAMPLE_ARGS = {'flag': True, 'front': 'askbar1', 'ask_id': 1, 'choice': 'deny', 'call': 'MD1ABC', 'allow': True, 'name': 'a.bin',
                   'key': 1, 'seconds': 0, 'target': 'MD2XYZ'}

    def make_core(self):
        conns = {1: connection(1, TRANSFER)}          # one transfer for all cores: its key (id) stays the same
        core = fake_core()
        core.get_all_connections = lambda: dict(conns)
        return core


TRANSFER = transfer('contract_file')     # no dot: the leak scan reads 'x.bin' as a host name


class TestRegistration(unittest.TestCase):
    def test_roles_and_local_only(self):
        for name, role in NEW_QUERIES.items():
            q = queries.QUERIES[name]
            self.assertEqual((q.role, q.local_only), (role, True), name)
        self.assertTrue(queries.QUERIES['ft.uploads'].slow)
        for name, role in NEW_COMMANDS.items():
            c = commands.COMMANDS[name]
            self.assertEqual((c.role, c.local_only), (role, True), name)

    def test_network_refused(self):
        for name in NEW_COMMANDS:
            with self.assertRaises(CommandRefused, msg=name):
                commands.check('net', 'operator', name, {})


class TestRows(unittest.TestCase):
    def test_rows_bounded_and_plain(self):
        many = [transfer(f'f{n}.bin') for n in range(ft_ui_port.ROWS_MAX + 100)]
        with Facade({1: connection(1, many[0], many[1:])}) as facade:
            rows = facade.core_query('main', 'ft.rows')
        self.assertEqual(len(rows), ft_ui_port.ROWS_MAX)
        self.assertEqual(rows[0]['name'], 'f0.bin')

    def test_asks_bounded(self):
        ft_ask.clear()
        self.addCleanup(ft_ask.clear)
        with mock.patch.object(ft_ask, 'pending', return_value=[{'ask_id': n, 'ch_index': 1}
                                                               for n in range(ft_ui_port.ROWS_MAX + 5)]):
            with Facade() as facade:
                self.assertEqual(len(facade.core_query('main', 'ft.asks')), ft_ui_port.ROWS_MAX)

    def test_history_bounded_and_read_error(self):
        entries = [dict(time=float(n), name=f'{n}.txt') for n in range(ft_ui_port.ROWS_MAX + 10)]
        with Facade() as facade:
            with mock.patch.object(ft_history, 'entries', return_value=entries):
                got = facade.core_query('main', 'ft.history')
            self.assertEqual((got['ok'], len(got['entries'])), (True, ft_ui_port.ROWS_MAX))
            with mock.patch.object(ft_history, 'entries', side_effect=ValueError('broken json')):
                got = facade.core_query('main', 'ft.history')
        self.assertEqual((got['ok'], got['reason'], len(got['entries'])), (False, 'ft_hist_unreadable', 0))

    def test_paths_need_admin(self):
        with Facade(role='operator') as facade:
            self.assertIsNone(facade.core_query('main', 'ft.paths'))
        with Facade() as facade:
            got = facade.core_query('main', 'ft.paths')
        # R80 (SECURITY>FILETRANSFER-38 condition 2): ft.paths goes to a remote admin - these four folder names
        # and nothing else; a new field only after Security's reading
        self.assertEqual(set(got), {'download_dir', 'upload_root', 'share_root', 'log_file'})
        self.assertTrue(all(isinstance(v, str) for v in got.values()), got)


class TestSecurityKann(unittest.TestCase):
    """ SECURITY>FILETRANSFER-20 / KOORDINATION: K1 ft.history admin, K2 front ends one by one with a lease,
        K3 no bool where a number is wanted """

    def setUp(self):
        ft_ask.clear()
        self.addCleanup(ft_ask.clear)

    def test_k1_history_with_paths_only_for_admin(self):
        entries = [dict(time=1.0, name='a.txt', path='/home/sysop/dl/a.txt')]
        with mock.patch.object(ft_history, 'entries', return_value=entries):
            with Facade(role='operator') as facade:
                self.assertIsNone(facade.core_query('main', 'ft.history'))
            with Facade() as facade:
                self.assertEqual(facade.core_query('main', 'ft.history')['entries'][0]['path'], '/home/sysop/dl/a.txt')

    def test_k2_each_front_end_on_its_own(self):
        with Facade(role='operator') as facade:
            self.assertTrue(facade.run('ft.ask_available', {'flag': True, 'front': 'askbar1'})[0])
            self.assertTrue(facade.run('ft.ask_available', {'flag': True, 'front': 'askbar2'})[0])
            self.assertTrue(facade.run('ft.ask_available', {'flag': True, 'front': 'askbar2'})[0])     # again
            self.assertTrue(facade.run('ft.ask_available', {'flag': False, 'front': 'askbar1'})[0])
            self.assertTrue(ft_ask.available())                 # askbar2 is still there
            self.assertTrue(facade.run('ft.ask_available', {'flag': False, 'front': 'askbar2'})[0])
            self.assertFalse(ft_ask.available())
            self.assertTrue(facade.run('ft.ask_available', {'flag': False, 'front': 'never_seen'})[0])
            for bad in ('', 'a/b', 'x' * 41, 'bar 1', 'bär'):
                self.assertFalse(facade.run('ft.ask_available', {'flag': True, 'front': bad})[0], bad)
            self.assertFalse(facade.run('ft.ask_available', {'flag': True})[0])       # the id is required
        self.assertFalse(ft_ask.available())

    def test_k2_a_front_end_that_breaks_away_runs_out(self):
        """ True and then nothing (crash, lost link): after the lease the headless rule applies again """
        clock = [1000.0]
        with mock.patch.object(ft_ask, '_now', lambda: clock[0]), Facade() as facade:
            facade.run('ft.ask_available', {'flag': True, 'front': 'askbar7'})
            clock[0] += ft_ask.FRONT_LEASE_S - 1
            self.assertTrue(ft_ask.available())
            clock[0] += 2
            self.assertFalse(ft_ask.available())
            req = ft_ask.request('MD1ABC', True, 'a.txt', 10, 'AutoBin', 1, 0, 60)
        self.assertIsNone(req)                                  # no one to ask: the headless policy decides

    def test_k2_bounded(self):
        with Facade() as facade:
            for n in range(ft_ask.MAX_FRONTS):
                self.assertTrue(facade.run('ft.ask_available', {'flag': True, 'front': f'bar{n}'})[0])
            self.assertEqual(facade.run('ft.ask_available', {'flag': True, 'front': 'one_more'}),
                             (False, 'ft_too_many_fronts'))

    def test_k3_bool_is_no_number(self):
        """ refused by the facade's argument check (core/ui_port/commands check_args: an int is never a bool) """
        ft = transfer()
        with Facade({1: connection(1, ft)}) as facade:
            for name, args in (('ft.wait', {'key': id(ft), 'seconds': True}), ('ft.wait', {'key': True, 'seconds': 5}),
                               ('ft.abort', {'key': False}), ('ft.pause', {'key': True}),
                               ('ft.answer', {'ask_id': True, 'choice': 'deny'}),
                               ('ft.answer_remember', {'ask_id': True, 'choice': 'never'})):
                self.assertFalse(facade.run(name, args)[0], (name, args))
        self.assertEqual(ft.got, [])


class TestAnswer(unittest.TestCase):
    def setUp(self):
        ft_ask.clear()
        self.addCleanup(ft_ask.clear)
        ft_ask.set_available(True)                  # a front end that can answer (else the headless policy)
        self.addCleanup(ft_ask.set_available, False)
        self.req = ft_ask.request('MD1ABC', True, 'a.txt', 10, 'AutoBin', 1, 0, 60)

    def test_operator_only_accept_or_deny(self):
        with Facade(role='operator') as facade, mock.patch.object(ft_ask, 'remember_call') as remember:
            for choice in ('always', 'never', 'yes', ''):
                self.assertFalse(facade.run('ft.answer', {'ask_id': self.req.ask_id, 'choice': choice})[0], choice)
            self.assertFalse(facade.run('ft.answer_remember', {'ask_id': self.req.ask_id, 'choice': 'never'})[0])
            self.assertIsNone(self.req.decision)
            self.assertTrue(facade.run('ft.answer', {'ask_id': self.req.ask_id, 'choice': 'accept'})[0])
        remember.assert_not_called()
        self.assertEqual((self.req.decision, self.req.remember), (True, None))

    def test_admin_remembers_with_audit(self):
        with Facade() as facade, mock.patch.object(ft_ask, 'remember_call', return_value=True) as remember, \
                self.assertLogs('PoPT', 'INFO') as logs:
            self.assertFalse(facade.run('ft.answer_remember', {'ask_id': self.req.ask_id, 'choice': 'accept'})[0])
            self.assertTrue(facade.run('ft.answer_remember', {'ask_id': self.req.ask_id, 'choice': 'never'})[0])
            self.assertFalse(facade.run('ft.answer_remember', {'ask_id': self.req.ask_id, 'choice': 'never'})[0])
        remember.assert_called_once_with('MD1ABC', False)
        self.assertTrue(any('UI audit: local sysop' in line and 'ft.answer_remember' in line for line in logs.output))
        self.assertEqual(facade.calls[-1][3], 'ft_ask_gone')


class TestConfigCommands(unittest.TestCase):
    def test_remember_call_checked(self):
        with Facade() as facade, mock.patch.object(ft_ask, 'remember_call', return_value=True) as remember:
            for bad in ('', '../MD1', 'MD1ABC/X', 'MD1\x00', 'A' * 20, 'MD1ÄBC', 'MD1 ABC'):
                self.assertFalse(facade.run('ft.remember_call', {'call': bad, 'allow': True})[0], repr(bad))
            self.assertFalse(facade.run('ft.remember_call', {'call': 'MD1ABC', 'allow': 'yes'})[0])
            remember.assert_not_called()
            with self.assertLogs('PoPT', 'INFO') as logs:
                self.assertTrue(facade.run('ft.remember_call', {'call': 'md1abc-7', 'allow': True})[0])
        remember.assert_called_once_with('MD1ABC', True)
        self.assertIn('UI audit: local sysop (admin) ft.remember_call: MD1ABC allowed', '\n'.join(logs.output))

    def test_history_clear_audit(self):
        with Facade() as facade, mock.patch.object(ft_history, 'clear') as clear, \
                self.assertLogs('PoPT', 'INFO') as logs:
            self.assertTrue(facade.run('ft.history_clear', {})[0])
        clear.assert_called_once_with()
        self.assertIn('ft.history_clear', '\n'.join(logs.output))
        with Facade(role='operator') as facade, mock.patch.object(ft_history, 'clear') as clear:
            self.assertFalse(facade.run('ft.history_clear', {})[0])
        clear.assert_not_called()


class TestUploadDiscard(unittest.TestCase):
    """ a real quarantine in a temp folder: only regular files of the call's folder go, nothing outside """

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_r58_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.qroot = os.path.join(self.base, 'ft_share_upload')
        os.makedirs(os.path.join(self.qroot, 'MD1ABC'))
        patch = mock.patch.object(share_upload, 'UPLOAD_ROOT', self.qroot)
        patch.start()
        self.addCleanup(patch.stop)
        self.outside = os.path.join(self.base, 'secret.txt')
        self.write(self.outside)

    @staticmethod
    def write(path, data=b'data'):
        with open(path, 'wb') as fh:
            fh.write(data)

    def test_deletes_one_upload_with_audit(self):
        path = os.path.join(self.qroot, 'MD1ABC', 'up.bin')
        self.write(path)
        with Facade() as facade, self.assertLogs('PoPT', 'INFO') as logs:
            self.assertEqual(facade.run('ft.upload_discard', {'call': 'MD1ABC', 'name': 'up.bin'}), (True, ''))
        self.assertFalse(os.path.exists(path))
        self.assertIn("ft.upload_discard: MD1ABC/'up.bin' deleted", '\n'.join(logs.output))

    def test_traversal_and_bad_names_refused(self):
        with Facade() as facade, mock.patch.object(share_upload, 'discard', wraps=share_upload.discard) as discard:
            for call, name in (('MD1ABC', '../../secret.txt'), ('MD1ABC', '..'), ('MD1ABC', 'a/b'),
                               ('MD1ABC', 'a\\b'), ('MD1ABC', 'x\x00y'), ('MD1ABC', ''), ('../MD1', 'secret.txt'),
                               ('..', 'secret.txt'), ('MD1ABC', 'n' * 300)):
                self.assertFalse(facade.run('ft.upload_discard', {'call': call, 'name': name})[0], (call, name))
            discard.assert_not_called()
        self.assertTrue(os.path.isfile(self.outside))

    def test_link_and_folder_stay(self):
        link = os.path.join(self.qroot, 'MD1ABC', 'link.bin')
        try:
            os.symlink(self.outside, link)
        except (OSError, NotImplementedError) as ex:
            self.skipTest(f'no symlinks here: {ex}')
        os.makedirs(os.path.join(self.qroot, 'MD1ABC', 'sub'))
        with Facade() as facade:
            for name in ('link.bin', 'sub', 'missing.bin'):
                self.assertFalse(facade.run('ft.upload_discard', {'call': 'MD1ABC', 'name': name})[0], name)
        self.assertTrue(os.path.islink(link) and os.path.isfile(self.outside))

    def test_uploads_listed_slow_and_bounded(self):
        for n in range(3):
            self.write(os.path.join(self.qroot, 'MD1ABC', f'u{n}.bin'), b'x' * (n + 1))
        with Facade() as facade:
            got = []
            facade.core_query_then('main', 'ft.uploads', lambda ok, error, answer: got.append((ok, answer)))
        ok, answer = got[0]
        self.assertTrue(ok)
        self.assertEqual(sorted((u['call'], u['name'], u['size']) for u in answer['uploads']),
                         [('MD1ABC', 'u0.bin', 1), ('MD1ABC', 'u1.bin', 2), ('MD1ABC', 'u2.bin', 3)])
        many = [('MD1ABC', SimpleNamespace(name=f'{n}', size=1, mtime=0)) for n in range(ft_ui_port.ROWS_MAX + 9)]
        with Facade() as facade, mock.patch.object(share_upload, 'list_uploads', return_value=many):
            self.assertEqual(len(facade.core_query('main', 'ft.uploads')['uploads']), ft_ui_port.ROWS_MAX)


class TestTransferCommands(unittest.TestCase):
    def setUp(self):
        self.ft = transfer()
        self.conns = {1: connection(1, self.ft)}

    def test_key_must_hit_a_transfer(self):
        with Facade(self.conns) as facade:
            self.assertTrue(facade.run('ft.abort', {'key': id(self.ft)})[0])
            self.assertTrue(facade.run('ft.pause', {'key': id(self.ft)})[0])
            self.assertTrue(facade.run('ft.wait', {'key': id(self.ft), 'seconds': 3600})[0])
            self.assertEqual(facade.run('ft.abort', {'key': 12345}), (False, 'ft_no_transfer'))
        self.assertEqual(self.ft.got, ['abort', 'pause', ('wait', 3600)])

    def test_seconds_and_types(self):
        with Facade(self.conns) as facade:
            for args in ({'key': id(self.ft), 'seconds': -1}, {'key': id(self.ft), 'seconds': 3601},
                         {'key': id(self.ft), 'seconds': '5'}, {'key': str(id(self.ft)), 'seconds': 5},
                         {'key': id(self.ft)}, {'key': id(self.ft), 'seconds': 5, 'more': 1}):
                self.assertFalse(facade.run('ft.wait', args)[0], args)
        self.assertEqual(self.ft.got, [])


if __name__ == '__main__':
    unittest.main()
