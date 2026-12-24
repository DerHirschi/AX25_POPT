"""
PRIO 46: DAMA diagnosis model (gui/dama/model.py) on real snapshots of DamaSlave / DamaMaster with a sim clock,
the MH marks of our own ports, the string table and the thread safety of the master snapshot.
Calls are free inventions (MD<n>xxx).
"""
import threading
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_ports.dama_master import DamaMaster
from ax25.ax25_ports.dama_slave import DamaSlave
from cfg.string_tab_dama import STR_TABLE_DAMA
from ax25.ax25_ports import dama_diag as m   # the model (R40: moved out of gui/ for the CLI)

OWN = ('MD1AAA',)


def tr(key):
    return STR_TABLE_DAMA[key][1] if key in STR_TABLE_DAMA else f'?{key}?'


def conf(src, dst='MD7XYZ', flag='UI', cmd=True, pf=False):
    return dict(from_call_str=src, to_call_str=dst, ctl_flag=flag, ctl_cmd=cmd, ctl_pf=pf, dama=True)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def slave_snapshot(clock, taken=True):
    slave = DamaSlave(dict(dama_slave_mode='fixed', dama_masters=['MD9DIG']), own_calls=OWN, clock=clock)
    frames = [conf('MD9DIG', 'MD1AAA', 'RR', pf=True), conf('MD9DIG'), conf('MD9DIG')] if taken else []
    frames += [conf('MD8OTH')] * 4          # heard, never answered us, not in the list
    for c in frames:
        clock.now += 5.0
        slave.rx_frame(c)
    snap = slave.snapshot()
    snap.update(held=2, blocked='')
    return snap


def master_snapshot(clock):
    master = DamaMaster(dict(dama_pause_every_s=0), clock=clock)
    master.add_link('MD2BBB:MD1AAA', 'MD2BBB')
    master.add_link('MD3CCC-1:MD1AAA', 'MD3CCC-1')
    step = master.next_step()
    master.polled(step[1], airtime_s=0.4)
    snap = master.snapshot()
    snap['blocked'] = ''
    return snap


class TestStrings(unittest.TestCase):
    def test_complete_rows_and_all_keys_used_exist(self):
        for key, row in STR_TABLE_DAMA.items():
            self.assertEqual(len(row), 11, key)
            self.assertEqual(row[0].count('{}'), row[1].count('{}'), key)
        keys = set(m.SLAVE_REASONS.values()) | set(m.USER_STATES.values())
        import re
        with open(m.__file__, encoding='utf-8') as f:
            src = f.read()
        keys |= set(re.findall(r"'(dd_[a-z_]+)'", src))
        self.assertEqual(sorted(k for k in keys if k not in STR_TABLE_DAMA), [])

    def test_merged_into_string_table(self):
        from cfg.string_tab import STR_TABLE
        self.assertEqual(STR_TABLE['dd_title'][1], 'DAMA diagnosis')


class TestModel(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def test_slave_tab(self):
        snap = slave_snapshot(self.clock)
        head = dict(m.slave_head(tr, snap))
        self.assertEqual(head['Active master'], 'MD9DIG')
        self.assertEqual(head['Held back'], '2')
        self.assertEqual(head['Blocked'], '-')
        rows = {r[0]: r for r in m.slave_rows(tr, snap)}
        self.assertEqual(rows['MD9DIG'][3:5], ('yes', 'yes'))
        self.assertEqual(rows['MD8OTH'][3:6], ('no', '', 'never polled or answered us'))
        self.assertEqual(m.slave_head(tr, None), [])

    def test_slave_without_master(self):
        snap = slave_snapshot(self.clock, taken=False)
        head = dict(m.slave_head(tr, snap))
        self.assertEqual((head['Active master'], head['Active for'], head['Lost in']), ('-', '-', '-'))
        self.assertEqual(m.port_summary(tr, dict(port_id=1, slave=snap, master=None)), 'Slave: no master')

    def test_master_tab(self):
        snap = master_snapshot(self.clock)
        head = dict(m.master_head(tr, snap))
        self.assertEqual(head['Polled now'], 'MD2BBB:MD1AAA')
        self.assertTrue(head['Poll load (empty polls)'].endswith(' %'))
        self.assertTrue(head['TX feedback'].startswith('no'))
        rows = m.master_rows(tr, snap)
        self.assertEqual([(r[0], r[1]) for r in rows], [('MD2BBB', 'polled'), ('MD3CCC-1', 'waiting')])
        self.assertEqual(m.port_summary(tr, dict(port_id=2, slave=None, master=snap)),
                         'Master: 2 users, cycle 0.0 s')

    def test_unknown_reason_and_state_shown_raw(self):
        self.assertEqual(m.reason_text(tr, 'something new'), 'something new')
        self.assertEqual(m.state_text(tr, 'neu'), 'neu')

    def test_blocked_port(self):
        snap = slave_snapshot(self.clock)
        snap['blocked'] = 'port group (not checked yet)'
        self.assertEqual(m.port_summary(tr, dict(port_id=3, slave=snap, master=None)),
                         'blocked: port group (not released yet)')

    def test_events_newest_first_both_sides(self):
        s_snap, m_snap = slave_snapshot(self.clock), master_snapshot(self.clock)
        rows = m.event_rows(tr, s_snap, m_snap)
        self.assertEqual({r[1] for r in rows}, {'Slave', 'Master'})
        ages = [float(r[0].split()[0]) for r in rows]
        self.assertEqual(ages, sorted(ages))
        self.assertEqual(len(m.event_rows(tr, s_snap, m_snap, limit=2)), 2)
        self.assertEqual(m.event_rows(tr, None, None), [])

    def test_port_list(self):
        s_snap, m_snap = slave_snapshot(self.clock), master_snapshot(self.clock)

        class Port:
            def __init__(self, name, slave=None, master=None, broken=False):
                self.portname, self._s, self._m, self._b = name, slave, master, broken

            def dama_snapshot(self):
                if self._b:
                    raise RuntimeError('port thread busy')
                return self._s

            def dama_master_snapshot(self):
                return self._m

        ports = {0: Port('VHF', slave=s_snap), 1: Port('HF'), 2: Port('NODE', master=m_snap),
                 3: Port('X', broken=True), 4: None}
        snaps = m.port_snapshots(ports)
        self.assertEqual([s[0] for s in snaps], [0, 1, 2, 3])
        diag = m.diag_ports(snaps, {1: ['MD9DIG']})
        self.assertEqual([p['port_id'] for p in diag], [0, 1, 2])          # 3: off and nothing heard
        self.assertEqual(m.port_label(tr, diag[1]), '1 HF: Master heard (MD9DIG), slave off')
        self.assertEqual(m.port_label(tr, diag[0]), '0 VHF: Slave: master MD9DIG active')

    def test_mh_masters_by_port(self):
        db = {0: {'MD9DIG': SimpleNamespace(m=True), 'MD2BBB': SimpleNamespace(m=False)},
              1: {'MD2BBB': SimpleNamespace(m=False)}}
        self.assertEqual(m.mh_masters_by_port(db, lambda e: e.m), {0: ['MD9DIG']})


class TestMhLabel(unittest.TestCase):
    def setUp(self):
        clock = Clock()
        self.own = m.own_dama([(0, 'VHF', slave_snapshot(clock), None), (2, 'NODE', None, master_snapshot(clock)),
                               (5, 'HF', None, None)])

    def test_own_table(self):
        self.assertEqual(self.own, {0: ('MD9DIG', set()), 2: ('', {'MD2BBB', 'MD3CCC-1'})})

    def test_four_cases(self):
        self.assertEqual(m.mh_dama_label('DAMA-M', 'MD9DIG', 0, self.own), 'DAMA-M●')
        self.assertEqual(m.mh_dama_label('EAX DAMA-M', 'MD9DIG-0', 0, self.own), 'EAX DAMA-M●')
        self.assertEqual(m.mh_dama_label('DAMA-M', 'MD8OTH', 0, self.own), 'DAMA-M')       # heard only
        self.assertEqual(m.mh_dama_label('DAMA-S?', 'MD2BBB', 2, self.own), 'DAMA-S')      # our user: sure
        self.assertEqual(m.mh_dama_label('', 'MD3CCC-1', 2, self.own), 'DAMA-S')
        self.assertEqual(m.mh_dama_label('DAMA-S?', 'MD7ZZZ', 2, self.own), 'DAMA-S?')

    def test_other_port_unchanged(self):
        self.assertEqual(m.mh_dama_label('DAMA-S?', 'MD2BBB', 0, self.own), 'DAMA-S?')     # port 0: no master
        self.assertEqual(m.mh_dama_label('EAX', 'MD2BBB', 5, self.own), 'EAX')
        self.assertEqual(m.mh_dama_label('EAX', 'MD2BBB', 1, {}), 'EAX')

    def test_mh_window_hook(self):
        """ guiMH builds the table once per refresh from the port manager; no port manager: no marks """
        from gui.guiMH import guiMH
        clock = Clock()

        class Port:
            portname = 'VHF'

            def dama_snapshot(self):
                return slave_snapshot(clock)

            def dama_master_snapshot(self):
                raise RuntimeError('port shutting down')

        from dama_facade_fake import dama_facade
        ui = dama_facade(lambda: {0: Port()}, lambda: None)                 # Fern-S2: query dama.ports
        root = SimpleNamespace(get_ui_client=lambda: ui)
        with self.assertLogs('PoPT', 'WARNING'):                            # the failing master snapshot
            self.assertEqual(guiMH._dama_own(root), {0: ('MD9DIG', set())})
        self.assertEqual(guiMH._dama_own(None), {})
        self.assertEqual(guiMH._dama_own(SimpleNamespace(get_ui_client=lambda: None)), {})
        del ui.queries['dama.ports']
        self.assertEqual(guiMH._dama_own(root), {})                         # refused: no marks


class TestMasterSnapshotThreads(unittest.TestCase):
    def test_snapshot_while_port_thread_changes_users(self):
        """ the GUI reads the snapshot while the port thread adds and removes users """
        master = DamaMaster(dict(dama_pause_every_s=0))
        stop = threading.Event()
        errors = []

        def port_thread():
            i = 0
            while not stop.is_set():
                uid = f'MD{i % 9}U{i % 50:02d}:MD1AAA'
                master.add_link(uid, uid.split(':')[0])
                if i % 3:
                    master.remove_link(uid)
                i += 1

        th = threading.Thread(target=port_thread, daemon=True)
        th.start()
        try:
            for _ in range(3000):
                try:
                    master.snapshot()
                except RuntimeError as ex:
                    errors.append(ex)
                    break
        finally:
            stop.set()
            th.join(5)
        self.assertEqual(errors, [])


class TestSnapshotErrors(unittest.TestCase):
    def test_failing_port_counts_as_off_and_is_logged_throttled(self):
        """ CLEANUP>R39: a port whose snapshot raises is off in the window, but no longer silently """
        def boom():
            raise RuntimeError('r39 snapshot')
        port = SimpleNamespace(portname='P1', dama_snapshot=boom, dama_master_snapshot=lambda: None)
        from unittest import mock
        from cfg.log_helpers import Throttle
        with mock.patch('cfg.log_helpers._THROTTLE', Throttle()), self.assertLogs('PoPT', 'WARNING') as logs:
            for _ in range(5):
                self.assertEqual(m.port_snapshots({7: port}), [(7, 'P1', None, None)])
        self.assertEqual(len([o for o in logs.output if 'r39 snapshot' in o]), 1)


if __name__ == '__main__':
    unittest.main()
