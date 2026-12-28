"""
PRIO 115 (live 2.127.91): the BBS forward over the own node never got its onward connect.

The node's C-text had grown past the box user's side stop (cli_sidestop 20). The node CLI stopped the greeting with
'(A)=Cancel, (O)=continue ..., (Return)=continue -->' and the box's 'C <partner>' landed in that stop: swallowed, no
onward connect, the forward task saw MD1NOD as the other end ('Conn-Script Dest-Call != BBS Dest-Call') or ran into
t_o_script. The same for the sysop's local connect from the GUI.

Now: the C-text of a connect never stops for the side stop, and a forward / connect script session never pages at
all (cliMain.no_sidestop, script_session). The stop of long command output for a person stays.

Replay of the real way: real NodeCLI on the node side, real LocalLinkSession pair (core/routing/local_link), the real
AutoConnTask with ScriptCLI; only the AX.25 connect of the node is a recorder. Invented calls (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_netrom import l4_session
from bbs import bbs_fwd_backoff
from cfg.constant import TASK_TYP_FWD
from cfg.default_config import getNew_station_cfg
from cfg.popt_config import POPT_CFG
from cli.cli_main import cliMain
from core.routing import local_link
from schedule.tasks import AutoConnTask as act

BOX, NODE, PARTNER, HOP = 'MD2BOX', 'MD1NOD', 'MD3CCC', 'MD4HHH'
STATIONS = {NODE: dict(stat_parm_cli='NODE'), BOX: dict(stat_parm_cli='BOX')}
ROUTING = dict(local=[dict(call=BOX, alias='BBS')])
LONG_CTEXT = '\r'.join(f'net scheme line {i:02d}' for i in range(1, 41))     # 40 lines > cli_sidestop 20
STOP_MARK = b'-->'


class _User(l4_session._DummyUser):
    """ the box's user DB entry at the node: known, CP437, side stop after 20 lines (live) """
    Name = 'Box'
    Encoding = 'CP437'
    cli_sidestop = 20
    is_new = False


def _stat(call):
    base = str(call).upper().split('-')[0]
    if base not in STATIONS:
        return None
    return dict(getNew_station_cfg(), stat_parm_Call=base, **STATIONS[base])


class Base(unittest.TestCase):
    def setUp(self):
        texts = {'ctx': LONG_CTEXT}
        patches = [
            mock.patch.object(POPT_CFG, 'get_stat_CFGs', lambda: dict(STATIONS)),
            mock.patch.object(POPT_CFG, 'get_routing_cfg', lambda: dict(ROUTING)),
            mock.patch.object(POPT_CFG, 'get_stat_CFG_fm_call', _stat),
            mock.patch.object(POPT_CFG, 'get_BBS_FWD_cfg', lambda call: {}, create=True),
            mock.patch.object(cliMain.DefaultCLI, 'load_station_text', lambda cli_, kind: texts.get(kind, '')),
            mock.patch.object(bbs_fwd_backoff, 'BACKOFF', bbs_fwd_backoff.FwdBackoff()),     # no shared count
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.calls = []
        popt = mock.MagicMock()
        self.cm = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None, end_connection=lambda conn: None,
                                  insert_new_connection_PH=lambda new_conn, ind=1, is_service=False: None,
                                  accept_new_connection=lambda conn: None, link_connections={},
                                  new_outgoing_connection=self._new_out)
        popt.connection_manager = self.cm
        self.user = _User()
        popt.userDB = SimpleNamespace(get_entry=lambda call, add_new=True: self.user if call == BOX else None)
        popt.get_gui = lambda: None
        bbs = mock.MagicMock()
        bbs.get_fwd_connections = lambda: {}
        bbs.get_pms_cfg = lambda: {'user': BOX}
        popt.get_bbs = lambda: bbs
        self.eng = SimpleNamespace(node_call=NODE, alias='POPTNO', popt=popt, in_core_thread=lambda: True,
                                   post_session_call=lambda *a, **k: None, enabled=False)
        popt.get_routing_engine = lambda: self.eng
        self.popt = popt

    def _new_out(self, **kw):
        """ the node CLI's 'C <call>': recorded, refused (no port here) """
        self.calls.append(kw['dest_call'])
        return False, 'test: no port'

    def run_core(self, rounds=6, tasks=()):
        for _ in range(rounds):
            for session in list(self.cm.l4_sessions.values()):
                if not session.is_disco():
                    session.cron()
                    session.cli.cli_cron()
            for task in tasks:
                task.crone()

    def fwd_task(self, script=()):
        conf = dict(task_typ=TASK_TYP_FWD, port_id=1, own_call=BOX, dest_call=PARTNER, via_calls=[],
                    via_node=True, conn_script=list(script), node_port=False)
        task = act.AutoConnTask(self.popt, conf)
        self.assertIsNotNone(task._connection)
        return task


class TestForwardOverTheOwnNode(Base):
    def test_empty_script_connect_reaches_the_node(self):
        task = self.fwd_task()
        self.run_core(tasks=[task])
        greeting = bytes(task._connection.rx_buf_rawData)
        self.assertIn(b'net scheme line 40', greeting)          # the whole C-text, no stop in between
        self.assertNotIn(STOP_MARK, greeting)
        self.assertEqual(self.calls, [PARTNER])                 # 'C MD3CCC' ran in the node CLI

    def test_script_partner_steps_reach_the_node(self):
        task = self.fwd_task([{'cmd': f'c {HOP}', 'dest_call': HOP, 'wait': 20},
                              {'cmd': f'c {PARTNER}', 'dest_call': PARTNER, 'wait': 5}])
        self.run_core(tasks=[task])
        self.assertEqual(self.calls, [HOP])
        self.assertNotIn(STOP_MARK, bytes(task._connection.rx_buf_rawData))

    def test_three_tasks_at_once(self):
        tasks = [self.fwd_task() for _ in range(3)]
        self.run_core(tasks=tasks)
        self.assertEqual(self.calls, [PARTNER] * 3)

    def test_forward_session_never_pages(self):
        task = self.fwd_task()
        self.run_core(tasks=[task])
        target = task._connection._wire
        self.assertTrue(cliMain.script_session(target))
        self.assertTrue(target.cli.no_sidestop())


class TestSysopLocalConnect(Base):
    def connect(self):
        uplink, err = local_link.connect_outgoing(self.eng, BOX, channel=1, dest=NODE, popt=self.popt)
        self.assertEqual(err, '')
        self.run_core()
        return uplink

    def test_greeting_whole_and_command_runs(self):
        uplink = self.connect()
        greeting = bytes(uplink.rx_buf_rawData)
        self.assertIn(b'net scheme line 40', greeting)
        self.assertNotIn(STOP_MARK, greeting)
        uplink.send_data(f'C {PARTNER}\r'.encode())
        self.run_core()
        self.assertEqual(self.calls, [PARTNER])

    def test_person_keeps_the_stop_of_long_output(self):
        uplink = self.connect()
        target = uplink._wire
        self.assertFalse(cliMain.script_session(target))      # a person at the box's terminal
        # PRIO 116: an own station never pages - here the other end counts as a foreign station
        stop = mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', lambda: [NODE])
        stop.start()
        self.addCleanup(stop.stop)
        before = len(uplink.rx_buf_rawData)
        target.cli.send_output('\r'.join(f'output line {i}' for i in range(1, 41)) + '\r', env_vars=False)
        self.run_core()
        out = bytes(uplink.rx_buf_rawData[before:])
        self.assertIn(STOP_MARK, out)                           # stopped after 20 lines, as before
        self.assertNotIn(b'output line 40', out)


class TestScriptSession(unittest.TestCase):
    def test_flags(self):
        self.assertTrue(cliMain.script_session(SimpleNamespace(cli_type='Task: FWD')))
        self.assertTrue(cliMain.script_session(SimpleNamespace(cli_type='USER', bbs_connection=object())))
        self.assertFalse(cliMain.script_session(SimpleNamespace(cli_type='USER', bbs_connection=False)))
        self.assertFalse(cliMain.script_session(SimpleNamespace(cli_type='NODE')))
        self.assertFalse(cliMain.script_session(None))


if __name__ == '__main__':
    unittest.main()
