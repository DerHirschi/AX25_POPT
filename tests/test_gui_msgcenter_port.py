"""Fern-GUI S2 order 8: the message center over DEV-BBS' facade names (BBS>KOORDINATION-235, bbs/bbs_ui_port_center.py)
against a stand-in: DEV-BBS' registered names (with their slow flag, R55 KOORDINATION>GUI-174), the answers given
here from the small mailbox of test_gui_msgcenter_window (FakeFacade) in the new formats - a slow read gives its job
id, the answer comes as job_done.result in the collector's drain. The real way (LocalClient, DEV-BBS' handlers,
TkUiCollector): test_gui_msgcenter_slow. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import itertools
import unittest
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port_center  # noqa: F401  (registers the center's names)
import bbs.bbs_ui_port_msg  # noqa: F401  (bbs.compose_cfg)
from log_assert import assert_no_logs
from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QUERIES
from core.ui_port.streams import pack
from gui.msgcenter import port_model as pm

NAMES = ('bbs.folders', 'bbs.msg_list', 'bbs.msg_read', 'bbs.rubrics', 'bbs.queue_partners', 'bbs.route_why',
         'bbs.center_status', 'bbs.compose_cfg')
REAL = {n: QUERIES[n] for n in NAMES}       # taken now: the old path tests hide bbs.* for their run
SLOW = frozenset(n for n, q in REAL.items() if q.slow)


def _registered():
    return mock.patch.dict(QUERIES, REAL)


class Collector:
    """ what core_query_then needs of TkUiCollector: result_waiters, a result subscription; job_waiters """
    def __init__(self):
        self.job_waiters, self.result_waiters = {}, {}

    def results_of(self, _client):
        return True


class PortClient(UiClient):
    """ the facade as DEV-BBS' module gives it, answered from a FakeFacade: a slow read gives its job id and keeps
    the answer until deliver(); commands recorded, job ids counted """
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self, facade, refuse=(), fail=None):
        self.facade, self.refuse, self.fail = facade, set(refuse), dict(fail or {})
        self.busy = 0                   # so many slow queries refused as the core does at MAX_OPEN_QUERIES
        self.queries, self.calls, self.waiting = [], [], []
        self._jobs = itertools.count(100)
        self.collector = Collector()

    def snapshot_version(self, name):
        return len(self.queries) + 1

    def query(self, name, /, **a):
        if name in self.refuse:
            raise CommandRefused(f'{name}: role operator needed')
        self.queries.append((name, a))
        if name not in SLOW:
            return self.answer(name, a)
        if self.busy:
            self.busy -= 1
            raise CommandRefused(f'{name}: too many open queries')
        job = next(self._jobs)
        self.waiting.append((job, name, a))
        return job

    def deliver_all(self):
        while self.waiting:
            self.deliver()

    def deliver(self):
        """ the core ran the slow reads: their job_done in the collector's drain """
        waiting, self.waiting = self.waiting, []
        for job, name, a in waiting:
            done = self.collector.result_waiters.pop(job, None)
            if done is None:
                continue
            if name in self.fail:
                done(False, self.fail[name], None)
            else:
                done(True, '', self.answer(name, a))

    def answer(self, name, a):
        f = self.facade
        if name == 'bbs.folders':
            return f.folders()          # as DEV-BBS' handler: BbsCenterRead's rows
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
    return SimpleNamespace(ui_client=client, ui_collector=getattr(client, 'collector', Collector()))


class Widget:
    """ after / after_cancel of a window without Tk: fire() runs the time-outs """
    def __init__(self):
        self.timers, self.cancelled, self._ids = {}, [], itertools.count(1)

    def after(self, ms, fnc):
        after_id = f'after#{next(self._ids)}'
        self.timers[after_id] = (ms, fnc)
        return after_id

    def after_cancel(self, after_id):
        self.cancelled.append(after_id)
        self.timers.pop(after_id, None)

    def fire(self):
        timers, self.timers = self.timers, {}
        for _ms, fnc in timers.values():
            fnc()


class TestPortRead(unittest.TestCase):
    def setUp(self):
        from test_gui_msgcenter_window import FakeFacade
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)
        self.client = PortClient(FakeFacade(None))
        self.widget = Widget()
        self.read = pm.PortRead(owner(self.client), self.widget)
        self.got = []

    def done(self, answer, error):
        self.got.append((answer, error))

    def test_the_center_reads_are_slow_queries(self):
        """ R54/R55: DEV-BBS registers the reads slow - a plain query gives only the job id (the R54 fault) """
        self.assertEqual(SLOW, {'bbs.folders', 'bbs.msg_list', 'bbs.msg_read', 'bbs.rubrics', 'bbs.queue_partners',
                                'bbs.route_why'})

    def test_folders_in_the_old_form(self):
        self.read.folders(self.done)
        self.assertEqual(self.got, [])                    # the job is on its way
        self.assertTrue(self.read.busy)
        self.client.deliver()
        rows, error = self.got[0]
        self.assertIsNone(error)
        self.assertEqual(rows[0], {'id': 'pms_in', 'count': 2, 'new': 1})
        from gui.msgcenter import data_model as dm
        self.assertEqual(dm.tree_counts(rows)['fwd_q'], (0, 3))
        self.assertFalse(self.read.busy)
        self.assertEqual(self.widget.timers, {})          # its time-out went

    def test_list_arguments_none_is_zero_or_empty(self):
        self.read.list(self.done, 'fwd_q', partner='MD2BBS')
        self.assertEqual(self.client.queries[-1], ('bbs.msg_list', {
            'folder': 'fwd_q', 'before_id': 0, 'limit': 50, 'rubric': '', 'partner': 'MD2BBS', 'query': {}}))
        self.client.deliver()
        self.read.list(self.done, 'pms_in', before_id=7, query={'from': 'MD2ABC'})
        self.assertEqual(self.client.queries[-1][1]['query'], {'from': 'MD2ABC'})
        self.assertEqual(self.client.queries[-1][1]['before_id'], 7)

    def test_read_gives_bytes_back(self):
        self.read.read(self.done, 'pms_in', 2)
        self.client.deliver()
        mail = self.got[0][0]
        self.assertIsInstance(mail['msg'], bytes)
        self.assertIn(b'Samstag passt.', mail['msg'])
        self.assertEqual(mail['subject'], b'Treffen')

    def test_trash_key_goes_as_a_list(self):
        self.read.read(self.done, 'trash', (5, 'IN'))
        self.assertEqual(self.client.queries[-1][1]['key'], [5, 'IN'])

    def test_the_tree_asks_one_after_the_other(self):
        """ one slow query open at a time: the client's second one stays for the other windows """
        self.read.tree(self.done)
        self.read.list(self.done, 'pms_in')
        self.read.tree(self.done)                         # still on its way: not twice (the 5 s refresh)
        for _ in range(5):
            self.assertLessEqual(len(self.client.waiting), 1)
            self.client.deliver()
        self.assertEqual([q[0] for q in self.client.queries],
                         ['bbs.folders', 'bbs.rubrics', 'bbs.queue_partners', 'bbs.center_status', 'bbs.msg_list'])
        self.assertEqual(len(self.got), 2)
        answers, error = self.got[0]
        self.assertIsNone(error)
        self.assertEqual(sorted(answers), ['folders', 'partners', 'rubrics', 'status'])
        self.assertEqual(answers['rubrics'], [{'rubric': 'TECHNIK', 'count': 4}])

    def test_the_core_s_reason_comes_as_error(self):
        self.client.fail = {'bbs.folders': 'BBS is off'}
        self.read.tree(self.done)
        self.client.deliver_all()
        answers, error = self.got[0]
        self.assertEqual(error, 'BBS is off')
        self.assertIsNone(answers['folders'])

    def test_refused_is_no_data_at_once(self):
        self.client.refuse = {'bbs.msg_list'}
        with self.assertLogs('PoPT', 'WARNING'):
            self.read.list(self.done, 'pms_in')
        self.assertEqual(self.got, [(None, 'bbs.msg_list: role operator needed')])     # the reason, shown
        self.assertFalse(self.read.busy)

    def retry(self):
        """ the one retry timer runs """
        key, = [k for k, (ms, _f) in self.widget.timers.items() if ms == pm.RETRY_MS]
        self.widget.timers.pop(key)[1]()

    def test_folders_in_the_form_the_module_text_names(self):
        rows = [{'folder': 'pms_in', 'new': 1, 'total': 2}]
        self.read.folders(self.done)
        self.client.collector.result_waiters.popitem()[1](True, '', rows)
        self.assertEqual(self.got, [([{'id': 'pms_in', 'count': 2, 'new': 1}], None)])

    def test_busy_goes_again(self):
        """ refused as busy (another window holds the client's open queries): asked again after RETRY_MS """
        self.client.busy = 2
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.read.read(self.done, 'pms_in', 2)
            self.retry()                                  # refused once more
            self.retry()
            self.client.deliver()
        self.assertEqual(self.got[0][0]['subject'], b'Treffen')
        self.assertEqual(self.widget.timers, {})

    def test_no_answer_after_the_wait(self):
        self.read.read(self.done, 'pms_in', 2)
        (ms, _fnc), = self.widget.timers.values()
        self.assertEqual(ms, pm.READ_WAIT_MS)
        self.widget.fire()
        self.assertEqual(self.got, [(None, pm.NO_ANSWER)])
        self.client.deliver()                             # the late answer changes nothing
        self.assertEqual(len(self.got), 1)

    def test_closed_window_gets_nothing(self):
        self.read.read(self.done, 'pms_in', 2)
        self.read.close()
        self.assertEqual(len(self.widget.cancelled), 1)
        self.client.deliver()
        self.widget.fire()
        self.assertEqual(self.got, [])
        self.assertFalse(self.read.busy)

    def test_a_broken_answer_is_no_data(self):
        self.read.folders(self.done)
        self.client.collector.result_waiters.popitem()[1](True, '', {'__bytes__': 'zz'})     # no list of rows
        self.assertEqual(self.got, [(None, None)])

    def test_own_call_asked_again_after_a_while(self):
        now = [100.0]
        read = pm.PortRead(owner(self.client), self.widget, clock=lambda: now[0])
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
    """ the window with the names registered: no BbsCenterRead/Write, everything through the client; no helper
    thread (R55: the reads are slow queries from the Tk thread) """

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
        self.base.root_win.ui_collector = self.client.collector
        self.base.pump_hooks = [self.client.deliver]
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

    def test_the_reason_shows_in_the_window(self):
        """ R55: a failed read says why in the window (status line, list count, preview), not only in the log """
        self.client.fail = {'bbs.folders': 'limit 1..200', 'bbs.msg_list': 'limit 1..200'}
        win = self.base.open()
        no_data = win._getTabStr('mc_no_data')
        self.assertEqual(win._status.cget('text'), f'{no_data} (limit 1..200)')
        self.assertEqual(win._count_label.cget('text'), no_data)        # GUI-176: the row has no room for why
        self.assertEqual(win._count_tip, f'{no_data} (limit 1..200)')
        self.client.fail = {'bbs.msg_read': 'not available'}       # 'no data' says it (the BBS not ready)
        win.show('pms_in')
        self.base.pump(win)
        win._list.selection_set('0')
        self.base.pump(win)
        self.assertEqual(win._preview.get('1.0', 'end').strip(), no_data)
        self.assertEqual(win._no_data(pm.NO_ANSWER), win._getTabStr('mc_no_answer'))

    def test_no_bbs_reasons_are_dev_bbs_texts(self):
        from bbs import bbs_ui_port_center as bc
        self.assertEqual(pm.NO_BBS, (bc.OFF, bc.NOT_AVAILABLE))

    def test_closed_with_reads_on_their_way(self):
        """ R55: the window goes while its slow reads are out - their answers call nothing, no exception """
        win = self.base.open()
        win._refresh_tree()
        win._list.selection_set('0')
        win.update()
        self.assertTrue(win.busy)
        facade = win._facade
        win.destroy_win()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.client.deliver()
        self.assertFalse(facade.busy)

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


    # GUI-179 (U9): 'mark all as read' on an incoming folder, DEV-BBS' bbs.msg_all_read
    def _all_read_registered(self):
        from core.ui_port.commands import COMMANDS
        if 'bbs.msg_all_read' in COMMANDS:          # DEV-BBS' command is in: take it as it is
            return mock.patch.dict(COMMANDS, {})
        return mock.patch.dict(COMMANDS, {'bbs.msg_all_read': object()})

    def test_all_read_asks_and_goes_out_as_command(self):
        win = self.base.open()
        with self._all_read_registered():
            self.assertTrue(win.can_all_read('pms_in'))
            with mock.patch('tkinter.messagebox.askyesno', return_value=False) as ask:
                self.assertEqual(win.mark_all_read('pms_in'), 0)                      # no: nothing sent
            self.assertIn(' 1 ', ask.call_args[0][1])                                 # the new mails it counts
            with mock.patch('tkinter.messagebox.askyesno', return_value=True):
                job = win.mark_all_read('pms_in')
        self.assertEqual(self.client.calls[1:], [('bbs.msg_all_read', {'folder': 'pms_in'})])  # 1: alarm.reset
        self.base.root_win.ui_collector.job_waiters.pop(job)(False, 'BBS is off')
        self.assertEqual(win._write_error, 'BBS is off')                              # says why, in the window

    def test_all_read_only_where_it_means_something(self):
        win = self.base.open()
        with self._all_read_registered():
            self.assertFalse(win.can_all_read('drafts'))                              # not an incoming folder
            self.assertFalse(win.can_all_read('pms_bl'))                              # no new mail there
            win._port = False                                                         # old facade: no command
            self.assertFalse(win.can_all_read('pms_in'))
            win._port = True
            self.assertEqual(win.mark_all_read('drafts', ask=False), 0)
        from core.ui_port.commands import COMMANDS
        with mock.patch.dict(COMMANDS, {n: c for n, c in COMMANDS.items() if n != 'bbs.msg_all_read'}, clear=True):
            self.assertFalse(win.can_all_read('pms_in'))                              # DEV-BBS' command not in
        self.assertEqual(self.client.calls[1:], [])

    def test_all_read_menu_on_the_folder(self):
        win = self.base.open()
        win.update()
        bbox = win._tree.bbox('pms_in')
        event = SimpleNamespace(y=bbox[1] + 2, x_root=0, y_root=0)
        with self._all_read_registered(), mock.patch('gui.msgcenter.center_win.popup_menu') as pop:
            self.assertEqual(win._tree_popup(event), 'break')
            self.assertEqual(win._tree_menu.entrycget(0, 'state'), 'normal')
            self.assertEqual(win._tree_menu.entrycget(0, 'label'), win._getTabStr('mc_all_read'))
            pop.assert_called_once()
            bbox = win._tree.bbox('drafts')
            self.assertIsNone(win._tree_popup(SimpleNamespace(y=bbox[1] + 2, x_root=0, y_root=0)))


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
