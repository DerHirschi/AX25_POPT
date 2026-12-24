"""Fern-GUI S2 order 8: the message center over DEV-BBS' facade names (BBS>KOORDINATION-235, bbs/bbs_ui_port_center.py)
against a stand-in: the names registered, the answers given here from the small mailbox of
test_gui_msgcenter_window (FakeFacade) in the new formats. Switched for real with the R54 merge. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs
from core.ui_port.client import UiClient
from core.ui_port.streams import pack
from gui.msgcenter import port_model as pm

NAMES = ('bbs.folders', 'bbs.msg_list', 'bbs.msg_read', 'bbs.rubrics', 'bbs.queue_partners', 'bbs.route_why',
         'bbs.center_status', 'bbs.compose_cfg')


def _registered():
    from core.ui_port.queries import QUERIES
    return mock.patch.dict(QUERIES, {n: object() for n in NAMES})


class PortClient(UiClient):
    """ the facade as DEV-BBS' module gives it, answered from a FakeFacade; commands recorded, job ids counted """
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self, facade, refuse=()):
        self.facade, self.refuse = facade, set(refuse)
        self.queries, self.calls = [], []

    def snapshot_version(self, name):
        return len(self.queries) + 1

    def query(self, name, /, **a):
        self.queries.append((name, a))
        f = self.facade
        if name == 'bbs.folders':
            return [{'folder': r['id'], 'new': r['new'], 'total': r['count']} for r in f.folders()]
        if name == 'bbs.msg_list':
            return pack(f.list(a['folder'], a['before_id'] or None, a['limit'], a['rubric'] or None,
                               a['partner'] or None, a['query'] or None))
        if name == 'bbs.msg_read':
            key = tuple(a['key']) if isinstance(a['key'], list) else a['key']
            return pack(f.read(a['folder'], key))
        if name == 'bbs.rubrics':
            return f.rubrics()
        if name == 'bbs.queue_partners':
            return f.queue_partners()
        if name == 'bbs.route_why':
            return {}
        if name == 'bbs.center_status':
            return f.status()
        if name == 'bbs.compose_cfg':
            return {'user': 'MD1HST'}
        raise AssertionError(f'unknown name {name}')

    def call(self, name, /, **args):
        if name in self.refuse:
            return 0
        self.calls.append((name, args))
        return len(self.calls)


def owner(client):
    return SimpleNamespace(ui_client=client, ui_collector=SimpleNamespace(job_waiters={}))


class TestPortRead(unittest.TestCase):
    def setUp(self):
        from test_gui_msgcenter_window import FakeFacade
        self.client = PortClient(FakeFacade(None))
        self.read = pm.PortRead(owner(self.client))

    def test_folders_in_the_old_form(self):
        rows = self.read.folders()
        self.assertEqual(rows[0], {'id': 'pms_in', 'count': 2, 'new': 1})
        from gui.msgcenter import data_model as dm
        self.assertEqual(dm.tree_counts(rows)['fwd_q'], (0, 3))

    def test_list_arguments_none_is_zero_or_empty(self):
        self.read.list('fwd_q', partner='MD2BBS')
        self.assertEqual(self.client.queries[-1], ('bbs.msg_list', {
            'folder': 'fwd_q', 'before_id': 0, 'limit': 50, 'rubric': '', 'partner': 'MD2BBS', 'query': {}}))
        self.read.list('pms_in', before_id=7, query={'from': 'MD2ABC'})
        self.assertEqual(self.client.queries[-1][1]['query'], {'from': 'MD2ABC'})
        self.assertEqual(self.client.queries[-1][1]['before_id'], 7)

    def test_read_gives_bytes_back(self):
        mail = self.read.read('pms_in', 2)
        self.assertIsInstance(mail['msg'], bytes)
        self.assertIn(b'Samstag passt.', mail['msg'])
        self.assertEqual(mail['subject'], b'Treffen')

    def test_trash_key_goes_as_a_list(self):
        self.read.read('trash', (5, 'IN'))
        self.assertEqual(self.client.queries[-1][1]['key'], [5, 'IN'])

    def test_failure_is_no_data(self):
        client = mock.Mock(spec=UiClient)
        client.query.side_effect = ValueError('unknown folder')
        self.assertIsNone(pm.PortRead(owner(client)).list('nope'))
        client.query.side_effect = None
        client.query.return_value = None                  # not answered: as the old facade's "not available"
        self.assertIsNone(pm.PortRead(owner(client)).folders())

    def test_own_call_asked_again_after_a_while(self):
        now = [100.0]
        read = pm.PortRead(owner(self.client), clock=lambda: now[0])
        self.assertEqual(read.own_call(), 'MD1HST')
        read.own_call()
        self.assertEqual(sum(1 for q in self.client.queries if q[0] == 'bbs.compose_cfg'), 1)
        now[0] += pm.OWN_CALL_S
        read.own_call()
        self.assertEqual(sum(1 for q in self.client.queries if q[0] == 'bbs.compose_cfg'), 2)

    def test_bytes_unpacked_times_stay_numbers(self):
        self.assertEqual(pm.unpack_bytes({'a': {'__bytes__': '4142'}, 't': {'__time__': 5.0}, 'l': [1]}),
                         {'a': b'AB', 't': 5.0, 'l': [1]})
        self.assertEqual(pm.unpack_bytes({'__bytes__': 'zz'}), b'')


class TestPortWriter(unittest.TestCase):
    def setUp(self):
        self.client = PortClient(None, refuse=('bbs.msg_release',))
        self.owner = owner(self.client)
        self.timers = []
        self.writer = pm.PortWriter(self.owner, lambda ms, fnc: self.timers.append((ms, fnc)))
        self.result = []

    def done(self, job, ok=True, error=''):
        self.owner.ui_collector.job_waiters.pop(job)(ok, error)

    def test_steps_one_after_the_other(self):
        plan = [('set_flag', ('1_MD2BBS', 'I', True)), ('delete', ('trash', [(5, 'IN'), (6, 'OUT')]))]
        self.writer.run(plan, lambda res, err: self.result.append((res, err)))
        self.assertEqual(self.client.calls, [('bbs.msg_flag', {'bid': '1_MD2BBS', 'mark': 'I', 'on': True})])
        self.done(1)
        self.assertEqual(self.client.calls[1], ('bbs.msg_delete', {'folder': 'trash', 'keys': [[5, 'IN'], [6, 'OUT']]}))
        self.assertEqual(self.result, [])
        self.done(2)
        self.assertEqual(self.result, [((True, ''), None)])

    def test_first_error_reported_the_rest_still_runs(self):
        plan = [('set_new', ('1_MD2BBS', False)), ('set_new', ('2_MD2BBS', False))]
        self.writer.run(plan, lambda res, err: self.result.append(res))
        self.done(1, False, 'mail not found')
        self.done(2, False, 'other')
        self.assertEqual(self.result, [(False, 'mail not found')])

    def test_refused_counts_as_failed(self):
        self.writer.run([('release', (['7_MD4BBS'],)), ('send_now', ('MD2BBS',))],
                        lambda res, err: self.result.append(res))
        self.assertEqual(self.client.calls, [('bbs.fwd_start', {'call': 'MD2BBS'})])
        self.done(1)
        self.assertEqual(self.result, [(False, '')])

    def test_no_answer_counts_as_failed_once(self):
        self.writer.run([('dequeue', ([9],)), ('reroute', (9, 'MD3BBS'))], lambda res, err: self.result.append(res))
        self.timers[0][1]()                               # no job_done for the first step
        self.assertEqual(self.client.calls[1], ('bbs.msg_reroute', {'fwd_id': '9', 'partner': 'MD3BBS'}))
        self.done(1)                                      # the late answer changes nothing
        self.done(2)
        self.assertEqual(self.result, [(False, '')])

    def test_hold_stays_grey(self):
        from gui.msgcenter import folder_model as fm
        from gui.msgcenter import write_model as wm
        self.assertFalse(wm.can(self.writer, fm.A_HOLD))
        self.assertTrue(all(wm.can(self.writer, a) for a in wm.METHOD if a != fm.A_HOLD))
        with self.assertRaises(RuntimeError):
            self.writer.delete('pms_in', [1])


class TestWindowOverTheFacade(unittest.TestCase):
    """ the window with the names registered: no BbsCenterRead/Write, everything through the client """

    def setUp(self):
        import test_gui_msgcenter_window as tw
        self.tw = tw
        self.base = tw._Base('open')
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)
        self.client = PortClient(tw.FakeFacade(None))
        self.base.root_win.ui_client = self.client
        self.base.root_win.ui_collector = SimpleNamespace(job_waiters={})
        for target in ('bbs.bbs_center_facade.BbsCenterRead', 'bbs.bbs_center_facade.BbsCenterWrite'):
            p = mock.patch(target, side_effect=AssertionError('old facade'))
            p.start()
            self.addCleanup(p.stop)

    def test_tree_list_preview(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self.base.open()
        self.assertTrue(win._port)
        tree = win._tree
        self.assertTrue(tree.exists('pms_in') and tree.exists('rubric:TECHNIK') and tree.exists('partner:MD2BBS'))
        self.assertIn('(1)', tree.item('pms_in', 'text'))
        self.assertEqual(len(win._list.get_children()), 2)
        self.assertEqual(self.tw.cell(win, '0', 'from'), 'MD2ABC@MD2BBS')
        win._list.selection_set('0')
        self.base.pump(win, until=lambda: win._mail is not None)
        self.assertIn('Samstag passt.', win._preview.get('1.0', 'end'))
        self.assertIn('Treffen', win._head_subj.cget('text'))
        self.assertEqual([h['bbs'] for h in win.routes[0]], ['MD2BBS', 'MD1HST'])   # own call: bbs.compose_cfg
        self.base.bbs.get_pms_cfg.assert_not_called()

    def test_delete_goes_out_as_command(self):
        win = self.base.open()
        win._list.selection_set('0', '1')
        win.update()
        from gui.msgcenter import folder_model as fm
        with mock.patch('tkinter.messagebox.askyesno', return_value=True):
            win._write(fm.A_DELETE)
        self.assertEqual(self.client.calls[1:], [('bbs.msg_delete', {'folder': 'pms_in', 'keys': [2, 1]})])
        self.base.root_win.ui_collector.job_waiters.pop(2)(False, 'mail not found')     # 1: alarm.reset
        self.assertEqual(win._write_error, 'mail not found')

    def test_read_delay_marks_read_by_command(self):
        win = self.base.open()
        win._list.selection_set('0')
        self.base.pump(win, until=lambda: win._mail is not None)
        win._read_due(win._rows[0]['mid'])
        self.assertEqual(self.client.calls[1:], [('bbs.msg_set_new', {'bid': '2_MD2BBS', 'on': False})])
        self.base.root_win.ui_collector.job_waiters.pop(2)(True, '')                    # 1: alarm.reset
        win.update()
        self.assertFalse(win._rows[0]['new'])
        self.base.bbs.set_in_msg_notNew.assert_not_called()


class TestRerouteOverTheFacade(unittest.TestCase):
    def test_reroute_is_a_command_step(self):
        from gui.msgcenter.reroute_win import RerouteDialog
        runs = []
        center = SimpleNamespace(_port=True, _writer=lambda: pm.PortWriter(None, None),
                                 _run_write=lambda plan, on_done: runs.append(plan),
                                 _submit=lambda *a, **k: self.fail('helper thread'))
        dlg = SimpleNamespace(chosen=lambda: 'MD3BBS', _center=center, _row={'fwd_id': 9},
                              _do_btn=mock.Mock(), _done=None)
        RerouteDialog.do_reroute(dlg)
        self.assertEqual(runs, [[('reroute', (9, 'MD3BBS'))]])


if __name__ == '__main__':
    unittest.main()
