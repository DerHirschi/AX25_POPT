"""Fern-GUI S2 Auftrag 4 (KOORDINATION>CONFIG-72, SKIZZE_FERN_GUI §3.3): the settings windows write the config through
a transaction of the config mirror (DEV-Config).

* cfg/cfg_mirror.CfgTransaction: Main_CFG writers on a copy (no file or logging side effects), one cfg.set_many
  (or cfg.set per area) at the end of the outermost block, commands after it, callbacks for the GUI.
* cfg/popt_config.request_save: writes the port files too when port_cfgs changed (cfg.set has no
  save_PORT_CFG_to_file).
* gui/settings/cfg_write.py: finds the main window's mirror, waits for job_done (CfgJobWatch).
"""
import cli  # noqa: F401  (test convention: import cli first)
import ast
import builtins
import os
import pickle
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from test_popt_config_lock import _main_cfg_class

from cfg import cfg_mirror as M
from cfg import popt_config as PC
from cfg.cfg_versions import WRITER_AREAS
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from gui.settings import cfg_write as W

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, 'cfg', 'popt_config.py')


class Refused(Exception):
    """ stands for core.ui_port.commands.CommandRefused """


class FakeClient:
    """ UiClient: records call(); set_many=False refuses cfg.set_many like a core without it """

    client_id = 'gui1'

    def __init__(self, set_many=True, refuse=()):
        self.calls = []
        self.set_many = set_many
        self.refuse = set(refuse)
        self.subs = []

    def call(self, name, **args):
        if name in self.refuse or (name == 'cfg.set_many' and not self.set_many):
            raise Refused(f'{name}: unknown command')
        self.calls.append((name, args))
        return len(self.calls)

    def subscribe(self, handler, kinds=None, name=None):
        sub = SimpleNamespace(handler=handler, queue=[], drain=None)
        sub.drain = lambda: [handler(*ev) for ev in sub.queue] and sub.queue.clear()
        self.subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        self.subs.remove(sub)


class Base(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.saves = []
        self.cfg.request_save = lambda: self.saves.append(1) or True


class Transaction(Base):

    def test_writes_go_to_a_copy_and_leave_as_one_set_many(self):
        client = FakeClient()
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        before = self.cfg.versions.snapshot()
        with mirror.transaction() as tx:
            tx.set_digi_CFG({'MD1XYZ': dict(self.cfg.get_digi_default_CFG(), digi_enabled=True)})
            tx.set_prp_cfg(dict(self.cfg.prp_cfg, handshake_timeout=120))
            self.assertIn('MD1XYZ', tx.get_digi_CFG())                 # reads see the writes
            self.assertNotIn('MD1XYZ', self.cfg.get_digi_CFG())         # the real config is untouched
            self.assertEqual(client.calls, [])
        self.assertEqual(self.cfg.versions.snapshot(), before)          # nothing counted on the real config
        self.assertEqual([c[0] for c in client.calls], ['cfg.set_many'])
        items = {i['area']: i for i in client.calls[0][1]['items']}
        self.assertEqual(sorted(items), ['digi_cfg', 'prp_cfg'])
        self.assertEqual(items['digi_cfg']['base_version'], before.get('digi_cfg', 0))
        self.assertTrue(items['digi_cfg']['value']['MD1XYZ']['digi_enabled'])
        self.assertEqual(tx.jobs, {1: 'digi_cfg+prp_cfg'})

    def test_one_cfg_set_per_area_without_set_many(self):
        client = FakeClient(set_many=False)
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.set_db_cfg(dict(self.cfg.get_db_cfg()))
            tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
        self.assertEqual([(n, a['area']) for n, a in client.calls], [('cfg.set', 'digi_cfg')])     # db unchanged
        with mirror.transaction() as tx:
            tx.set_digi_CFG({'MD2XYZ': self.cfg.get_digi_default_CFG()})
            tx.set_MCast_CFG(dict(self.cfg.get_MCast_CFG(), mcast_member_timeout=7))
        self.assertEqual([a['area'] for _n, a in client.calls[1:]], ['digi_cfg', 'mcast_cfg'])

    def test_nested_blocks_share_one_transaction(self):
        client = FakeClient()
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with mirror.transaction() as outer:
            with mirror.transaction() as inner:
                self.assertIs(inner, outer)
                inner.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
            self.assertEqual(client.calls, [])                          # inner end: nothing sent yet
        self.assertEqual(len(client.calls), 1)
        with mirror.transaction() as again:
            self.assertIsNot(again, outer)                              # a new one after the commit

    def test_an_exception_discards_everything(self):
        client = FakeClient()
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with self.assertRaises(KeyError):
            with mirror.transaction() as tx:
                tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
                raise KeyError('form')
        self.assertEqual(client.calls, [])
        with mirror.transaction() as tx2:
            pass
        self.assertIsNot(tx2, tx)

    def test_commands_follow_the_cfg_set(self):
        client = FakeClient(refuse={'beacon.reinit'})
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.call('port.apply_cfg', port_id=1)
            tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
            tx.call('beacon.reinit')
        self.assertEqual([c[0] for c in client.calls], ['cfg.set', 'port.apply_cfg'])
        self.assertEqual(client.calls[1][1], {'port_id': 1})
        self.assertEqual(tx.failed(), ['beacon.reinit'])                # refused: the window learns it

    def test_gui_areas_stay_local(self):
        client = FakeClient()
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.set_guiPARM_main({'gui_parm_text_size': 15})
        self.assertEqual(client.calls, [])
        self.assertEqual(self.cfg.load_guiPARM_main()['gui_parm_text_size'], 15)

    def test_no_side_effects_on_the_copy(self):
        """ file and logging functions of the writers are switched off on the copy (the core does them) """
        call = 'MD1XYZ'
        self.cfg.set_stat_CFG_fm_conf(dict(getNew_station_cfg(), stat_parm_Call=call))
        mirror = M.CfgMirror(client=FakeClient(), cfg=self.cfg)
        with mock.patch.object(PC, 'del_user_data') as dud, mock.patch.object(PC, 'apply_logging_cfg') as alc, \
                mock.patch.object(PC, 'save_station_CFG_to_file') as ssf:
            with mirror.transaction() as tx:
                tx.set_logging_cfg(tx.get_logging_cfg())
                tx.set_stat_CFG_fm_conf(dict(getNew_station_cfg(), stat_parm_Call='MD2XYZ'))
                tx.del_stat_CFG_fm_call(call)
                self.assertNotIn(call, tx.get_stat_CFGs())
            dud.assert_not_called()
            alc.assert_not_called()
            ssf.assert_not_called()
            self.cfg.del_stat_CFG_fm_call(call)                         # counter-check: the real one does
            dud.assert_called_once_with(call=call)
        self.assertEqual(self.saves, [])

    def test_removing_a_record_is_refused_without_client(self):
        """ no UI port: applied here with the checks of cfg.set - a station is never removed by it """
        self.cfg.set_stat_CFG_fm_conf(dict(getNew_station_cfg(), stat_parm_Call='MD1XYZ'))
        mirror = M.CfgMirror(cfg=self.cfg)
        with mock.patch.object(PC, 'del_user_data'):
            with mirror.transaction() as tx:
                tx.del_stat_CFG_fm_call('MD1XYZ')
        self.assertEqual(tx.failed(), ['stat_cfgs'])
        self.assertIn('MD1XYZ', self.cfg.get_stat_CFGs())

    def test_without_client_applied_here_with_one_save(self):
        mirror = M.CfgMirror(cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
            tx.set_prp_cfg(dict(self.cfg.prp_cfg, handshake_timeout=120))
        self.assertIn('MD1XYZ', self.cfg.get_digi_CFG())
        self.assertEqual(self.cfg.prp_cfg['handshake_timeout'], 120)
        self.assertEqual(self.saves, [1])
        self.assertEqual(tx.failed(), [])

    def test_stale_without_client(self):
        """ the area changed after the transaction started: refused, the newer value stays """
        mirror = M.CfgMirror(cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.set_prp_cfg(dict(self.cfg.prp_cfg, handshake_timeout=120))
            self.cfg.set_prp_cfg(dict(self.cfg.prp_cfg, handshake_timeout=300))       # someone else
        self.assertEqual(tx.failed(), ['prp_cfg'])
        self.assertEqual(self.cfg.prp_cfg['handshake_timeout'], 300)

    def test_meta_area_is_refused(self):
        mirror = M.CfgMirror(client=FakeClient(), cfg=self.cfg)
        with self.assertRaises(M.MirrorWriteError):
            with mirror.transaction() as tx:
                tx.set_CFG_by_key('cli_rights', {})


class SetMany(Base):
    """ apply_set_many / POPT_CFG.set_areas: DEV-Core's cfg.set_many, all or nothing """

    def _items(self, **values):
        return [{'area': a, 'value': v, 'base_version': self.cfg.versions.get(a)} for a, v in values.items()]

    def test_all_written_one_save(self):
        prp = dict(self.cfg.prp_cfg, handshake_timeout=120)
        ok, err, got = M.apply_set_many(self._items(prp_cfg=prp, digi_cfg={'MD1XYZ': self.cfg.get_digi_default_CFG()}),
                                        cfg=self.cfg)
        self.assertEqual((ok, err), (True, ''))
        self.assertEqual(got, {'prp_cfg': 1, 'digi_cfg': 1})
        self.assertEqual(self.cfg.prp_cfg['handshake_timeout'], 120)
        self.assertEqual(self.saves, [1])

    def test_stale_writes_nothing_and_names_every_stale_area(self):
        items = self._items(prp_cfg=dict(self.cfg.prp_cfg, handshake_timeout=120), digi_cfg={}, db_cfg=self.cfg.get_db_cfg())
        self.cfg.set_prp_cfg(dict(self.cfg.prp_cfg))
        self.cfg.set_db_cfg(self.cfg.get_db_cfg())
        before = self.cfg.versions.snapshot()
        ok, err, _got = M.apply_set_many(items, cfg=self.cfg)
        self.assertEqual((ok, err), (False, 'stale: prp_cfg, db_cfg'))
        self.assertEqual(self.cfg.versions.snapshot(), before)
        self.assertNotEqual(self.cfg.prp_cfg['handshake_timeout'], 120)
        with self.assertRaises(M.StaleVersion) as ctx:
            self.cfg.set_areas(items)
        self.assertEqual(str(ctx.exception), 'prp_cfg, db_cfg')
        self.assertEqual(self.saves, [])

    def test_wrong_kind_checked_before_anything_is_written(self):
        items = self._items(prp_cfg=dict(self.cfg.prp_cfg, handshake_timeout=120), digi_cfg=['no dict'])
        ok, err, _got = M.apply_set_many(items, cfg=self.cfg)
        self.assertEqual((ok, err), (False, 'invalid: digi_cfg'))
        self.assertNotEqual(self.cfg.prp_cfg['handshake_timeout'], 120)
        self.assertEqual(self.cfg.versions.get('prp_cfg'), 0)
        with self.assertRaises(ValueError):
            self.cfg.set_areas(items)

    def test_refused_by_a_setter_restores_the_ones_before(self):
        old = dict(self.cfg.prp_cfg)
        items = self._items(prp_cfg=dict(old, handshake_timeout=120), digi_cfg={'MD1XYZ': {}})
        real = M._apply

        def apply(cfg, area, value):
            if area == 'digi_cfg':
                raise ValueError('normalizer says no')
            return real(cfg, area, value)
        with mock.patch.object(M, '_apply', apply):
            ok, err, got = M.apply_set_many(items, cfg=self.cfg)
        self.assertEqual((ok, err), (False, 'invalid: digi_cfg'))
        self.assertEqual(self.cfg.prp_cfg, old)
        self.assertEqual(got['prp_cfg'], 2)                             # written and set back: readers read again

    def test_refusals(self):
        prp = dict(self.cfg.prp_cfg)
        for items, error in (([], 'invalid'),
                             (self._items(prp_cfg=prp) * 2, 'invalid: area twice'),
                             (self._items(no_such_area={}), 'unknown_area: no_such_area'),
                             (self._items(gui_main_parm={}), 'not_settable: gui_main_parm')):
            with self.subTest(error=error):
                self.assertEqual(M.apply_set_many(items, cfg=self.cfg)[:2], (False, error))


class SideEffectGuard(unittest.TestCase):
    """ a writer that calls a new module function: it must be pure or switched off on the copy (TX_NOOP_FUNCS) """

    PURE = {'_valid_port_id', 'cfg_from_links', 'remove_port_from_groups', 'dualport_cfg_from_portgroup',
            '_normalize_alias_cfg', 'is_safe_call_dirname', '_cfg_sizes',
            'refused_adevice',      # R77 (cfg/ext_process_cfg.py): only compares two lists
            'check_cfg', 'area_refusal',    # CORE-264/266 (core/pipe/paths.py): check pipe paths, write nothing
            '_dir_kept', 'dir_refusal',     # R83 (cfg/dir_rule): check a target folder, write nothing
            'limit_problems'}               # E13.102 (cfg/pipe_cfg.py): compares numbers and lengths

    def test_writer_callees(self):
        with open(SRC, encoding='utf-8') as f:
            cls = _main_cfg_class(ast.parse(f.read()))
        methods = {f.name: f for f in cls.body if isinstance(f, ast.FunctionDef)}
        todo, seen, unknown, self_calls = [w for w in WRITER_AREAS if w in methods], set(), set(), set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            for node in ast.walk(methods[name]):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == 'self':
                    if f.attr in methods:
                        todo.append(f.attr)
                    else:
                        self_calls.add(f.attr)
                elif isinstance(f, ast.Name):
                    n = f.id
                    if not (hasattr(builtins, n) or n in self.PURE or n in M.TX_NOOP_FUNCS
                            or n.startswith(('normalize_', 'getNew_'))):
                        unknown.add(n)
        self.assertEqual(unknown, set(), 'pure? then PURE here, else TX_NOOP_FUNCS in cfg/cfg_mirror.py')
        saving = {n for n in seen | self_calls if n.startswith(('save_', 'request_save', '_request_', '_save_'))
                  and n not in WRITER_AREAS}        # save_guiPARM_main & co. are setters (counted, no file)
        self.assertLessEqual(saving, set(M.TX_NOOP_METHODS))


class Wire(Base):
    """ the facade carries plain data only (core/ui_port/plain); the config has bytes (KISS commands) and tuples
    (parm_PortParm: a socket address) that must come back as they were """

    def _port(self, port_id=1):
        return dict(getNew_port_cfg(), parm_PortNr=port_id, parm_PortTyp='KISSTCP', parm_PortName='P1',
                    parm_PortParm=('192.0.2.1', 10093))

    def test_round_trip_keeps_bytes_and_tuples(self):
        from core.ui_port import wire
        from core.ui_port.plain import plain
        value = {1: self._port(), 'odd': {M.WIRE_BYTES: 'zz'}, 'odd2': {M.WIRE_TUPLE: 5}, 'empty': (), 'b': b''}
        with self.assertRaises(TypeError):
            plain(value)                                                # counter-check: not plain as it is
        sent = wire.loads(wire.dumps(plain(M.to_wire(value))))          # what a client gets over the network
        back = M.from_wire(sent)
        self.assertEqual(back, value)
        self.assertIs(type(back[1]['parm_PortParm']), tuple)
        self.assertIs(type(back[1]['parm_kiss_init_cmd'][0]), tuple)
        self.assertIs(type(back[1]['parm_kiss_init_cmd'][0][0]), bytes)
        self.assertEqual(M.from_wire(self._port()), self._port())       # a value without tags stays as it is

    def test_get_area_is_plain_and_set_area_takes_it_back(self):
        from core.ui_port.plain import plain
        self.cfg.set_port_CFG_fm_id(1, self._port())
        version, value = self.cfg.get_area('port_cfgs')
        plain(value)
        self.cfg.set_area('port_cfgs', value, version)
        port = self.cfg.get_port_CFGs()[1]
        self.assertEqual(port['parm_PortParm'], ('192.0.2.1', 10093))
        self.assertIs(type(port['parm_PortParm']), tuple)
        self.assertEqual(port['parm_kiss_init_cmd'], getNew_port_cfg()['parm_kiss_init_cmd'])
        ok, err, _v = M.apply_set('port_cfgs', {1: {M.WIRE_BYTES: 'no hex'}}, self.cfg.versions.get('port_cfgs'),
                                  cfg=self.cfg)
        self.assertEqual((ok, err), (False, M.ERR_INVALID))

    def test_transaction_sends_plain_data_the_core_takes_back(self):
        """ the real way: check_args runs plain() on the arguments, cfg.set_many calls POPT_CFG.set_areas """
        from core.ui_port.plain import plain
        cfg = self.cfg

        class CoreLike(FakeClient):
            def call(self, name, **args):
                args = plain(args)                                      # CommandRefused (TypeError) before
                if name == 'cfg.set_many':
                    cfg.set_areas(args['items'])
                return super().call(name, **args)

        client = CoreLike()
        mirror = M.CfgMirror(client=client, cfg=cfg)
        with mirror.transaction() as tx:
            tx.set_port_CFG_fm_id(1, self._port())
            tx.set_digi_CFG({'MD1XYZ': cfg.get_digi_default_CFG()})
        self.assertEqual([c[0] for c in client.calls], ['cfg.set_many'])
        port = cfg.get_port_CFGs()[1]
        self.assertIs(type(port['parm_PortParm']), tuple)
        self.assertIs(type(port['parm_kiss_end_cmd'][0][0]), bytes)
        self.assertIn('MD1XYZ', cfg.get_digi_CFG())


class PortFiles(TmpDataDirMixin, unittest.TestCase):
    """ cfg.set(port_cfgs) has no save_PORT_CFG_to_file: request_save writes the port files when they changed """

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()

    def tearDown(self):
        self.cfg.close_saves()
        super().tearDown()

    def _port(self, port_id=1, name='P1'):
        return dict(getNew_port_cfg(), parm_PortNr=port_id, parm_PortTyp='KISSTCP', parm_PortName=name)

    def test_written_only_after_a_change(self):
        path = os.path.join('data', 'port1.popt')
        self.assertTrue(self.cfg.request_save())
        self.assertTrue(self.cfg.flush_saves())
        self.assertFalse(os.path.exists(path))                          # nothing changed: no port file
        M.apply_set('port_cfgs', {1: self._port()}, self.cfg.versions.get('port_cfgs'), cfg=self.cfg)
        self.assertTrue(self.cfg.flush_saves())
        with open(path, 'rb') as file:
            self.assertEqual(pickle.load(file)['parm_PortName'], 'P1')
        os.remove(path)
        self.cfg.request_save()
        self.assertTrue(self.cfg.flush_saves())
        self.assertFalse(os.path.exists(path))                          # same version: not written again

    def test_save_port_cfg_marks_them_written(self):
        self.cfg.set_port_CFG_fm_id(2, self._port(2, 'P2'))
        self.cfg.save_PORT_CFG_to_file()
        path = os.path.join('data', 'port2.popt')
        os.remove(path)
        self.cfg.request_save()
        self.assertTrue(self.cfg.flush_saves())
        self.assertFalse(os.path.exists(path))

    def test_after_close_written_at_once(self):
        self.cfg.close_saves()
        self.cfg.set_port_CFG_fm_id(3, self._port(3, 'P3'))
        self.cfg.request_save()
        self.assertTrue(os.path.exists(os.path.join('data', 'port3.popt')))


class GuiHelper(Base):

    def test_mirror_of_finds_the_main_window(self):
        mirror = M.CfgMirror(client=FakeClient(), cfg=self.cfg)
        main = SimpleNamespace(cfg_mirror=mirror)
        settings = SimpleNamespace(_root_win=main)
        tab = SimpleNamespace(_settings_win=settings)
        self.assertIs(W.mirror_of(tab), mirror)

    def test_local_mirror_uses_the_module_config(self):
        """ no main window: the POPT_CFG of the owner's module (tests put their own there) """
        owner = SimpleNamespace()
        with mock.patch.object(W, '_module_cfg', return_value=self.cfg):
            first = W.mirror_of(owner)
            self.assertIs(first.cfg, self.cfg)
            self.assertIs(W.mirror_of(owner), first)                     # nested blocks find the same one

    def test_cfg_tx_waits_for_the_answer(self):
        """ the outermost cfg_tx block commits and watches: callbacks once the core answered """
        client = FakeClient()
        main = SimpleNamespace(cfg_mirror=M.CfgMirror(client=client, cfg=self.cfg))
        polls = []
        widget = SimpleNamespace(after=lambda ms, fn, *a: polls.append(fn))
        got = []
        with mock.patch.object(W, '_tk_root', return_value=widget):
            with W.cfg_tx(SimpleNamespace(_root_win=main)) as tx:
                with W.cfg_tx(SimpleNamespace(_root_win=main)) as inner:      # a tab inside the window
                    self.assertIs(inner, tx)
                    tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
                    tx.on_done(got.append)
                self.assertEqual(polls, [])                             # inner end: no commit, no watch
        self.assertEqual((got, len(polls), len(client.calls)), ([], 1, 1))
        client.subs[0].queue.append(('job_done', {'id': 1, 'ok': True, 'error': ''}))
        polls.pop()()
        self.assertEqual(got, [[]])

    def test_a_test_double_is_written_directly(self):
        """ a module whose POPT_CFG is a double (no Main_CFG): cfg_tx calls it directly, callbacks at the end """
        double = SimpleNamespace(set_digi_CFG=mock.Mock(), get_digi_CFG=lambda: {})
        got = []
        with mock.patch.object(W, '_module_cfg', return_value=double):
            with W.cfg_tx(SimpleNamespace()) as tx:
                with W.cfg_tx(SimpleNamespace()) as inner:
                    self.assertIs(inner, tx)
                tx.set_digi_CFG({'MD1XYZ': {}})
                tx.on_done(got.append)
                self.assertEqual(got, [])
        double.set_digi_CFG.assert_called_once_with({'MD1XYZ': {}})
        self.assertEqual(got, [[]])
        with mock.patch.object(W, '_module_cfg', return_value=self.cfg):          # counter-check: Main_CFG
            self.assertIsInstance(W.mirror_of(SimpleNamespace()), M.CfgMirror)

    def test_watch_reports_a_refused_job(self):
        client = FakeClient()
        polls = []
        widget = SimpleNamespace(after=lambda ms, fn, *a: polls.append(fn))
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
        got = []
        tx.on_done(got.append)
        watch = W.CfgJobWatch(widget, tx)
        self.assertEqual((got, len(polls)), ([], 1))                    # waits, polls again later
        client.subs[0].queue.append(('job_done', {'id': 1, 'ok': False, 'error': 'StaleVersion: digi_cfg'}))
        polls.pop()()
        self.assertEqual(got, [[('digi_cfg', 'StaleVersion: digi_cfg')]])
        self.assertEqual(client.subs, [])                               # unsubscribed
        self.assertEqual(watch.failed, [('digi_cfg', 'StaleVersion: digi_cfg')])

    def test_watch_without_jobs_runs_at_once(self):
        mirror = M.CfgMirror(cfg=self.cfg)
        with mirror.transaction() as tx:
            tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
        got = []
        tx.on_done(got.append)
        W.CfgJobWatch(SimpleNamespace(after=None), tx)
        self.assertEqual(got, [[]])


if __name__ == '__main__':
    unittest.main()
