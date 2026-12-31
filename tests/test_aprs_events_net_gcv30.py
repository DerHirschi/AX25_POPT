""" GCV-30 (TESTWACHE-204, KOORDINATION>CORE-GCV30 31.12.): the APRS events reach remote clients. They were in
roles.NOT_FOR_CLIENTS 'until U8d' (rx_time a datetime). Now a client's subscription gets them in the wire form of
the APRS queries (ax25aprs/aprs_wire: recipient keys renamed, core/ui_port/streams.pack: datetime and bytes
tagged), the net client turns them back - the remote handler sees the local types. Roles: aprs_monitor, aprs_tree,
aprs_tab viewer; aprs_msg operator. Real packets of the APRS core (tests/aprs_fakes), invented calls MD<n>xxx. """
import datetime
import json
import threading
import time
import unittest
from types import SimpleNamespace

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from core.ui_port import roles
from core.ui_port.events import WIRE_KINDS, UiEvents, from_client_wire, to_client_wire
from core.ui_port.net.client import NetClient

KINDS = ('aprs_monitor', 'aprs_tree', 'aprs_tab', 'aprs_msg')


class _Core(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.handler.ui_events = UiEvents()
        self.local = []
        self.handler.ui_events.subscribe(lambda kind, f: self.local.append((kind, f)), name='tk')
        self.main, _ = make_aprs_main(self.handler)
        self.got = {}

    def net(self, label, role, plain=False, origin='net'):
        self.got[label] = []
        record = SimpleNamespace(role=role, plain=plain, origin=origin)
        self.handler.ui_events.subscribe(lambda kind, f, lb=label: self.got[lb].append((kind, f)), name=label,
                                         client=f'c-{label}', role=role, origin=origin, record=record)

    def traffic(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APZPOP', ['WIDE1-1'], '!5000.00N/00800.00E>test'))
        self.main.gui_add_igate_mon_pack({'from': 'MD1AAA', 'rx_time': datetime.datetime(2026, 12, 31, 8, 0, 1)})
        self.main.aprs_sms.send_pn_msg({'from': 'MD9OWN', 'addresse': 'MD1AAA', 'port_id': '0',
                                        'path': ['WIDE1-1']}, 'hallo')


class TestRoles(_Core):
    def test_kinds_released_with_roles(self):
        self.assertFalse(set(KINDS) & roles.NOT_FOR_CLIENTS)
        self.assertEqual(set(KINDS), set(WIRE_KINDS))
        self.assertEqual({k: roles.KIND_ROLE[k] for k in KINDS},
                         {'aprs_monitor': 'viewer', 'aprs_tree': 'viewer', 'aprs_tab': 'viewer',
                          'aprs_msg': 'operator'})

    def test_each_role_gets_its_kinds(self):
        for role in ('viewer', 'operator', 'admin'):
            self.net(role, role)
        self.traffic()
        local_kinds = {k for k, _f in self.local if k in KINDS}
        self.assertEqual(local_kinds, set(KINDS))
        for role in ('viewer', 'operator', 'admin'):
            kinds = {k for k, _f in self.got[role]}
            want = {k for k in KINDS if roles.rank(role) >= roles.rank(roles.KIND_ROLE[k])}
            self.assertEqual(kinds & set(KINDS), want, role)


class TestTypes(_Core):
    def _remote(self, label):
        """ what a remote handler sees: the wire (JSON), then the net client's way back """
        out = []
        for kind, fields in self.got[label]:
            if kind in KINDS:
                out.append((kind, from_client_wire(kind, json.loads(json.dumps(fields)))))
        return out

    def test_wire_is_json_and_types_come_back(self):
        self.net('adm', 'admin', plain=True)
        self.traffic()
        remote = self._remote('adm')
        local = [(k, f) for k, f in self.local if k in KINDS]
        self.assertEqual(len(remote), len(local))
        mon = next(f for k, f in remote if k == 'aprs_monitor')['pack']
        self.assertIsInstance(mon['rx_time'], datetime.datetime)
        loc = next(f for k, f in local if k == 'aprs_monitor')['pack']
        self.assertEqual(mon['rx_time'], loc['rx_time'])
        self.assertEqual(mon['from'], 'MD1AAA')
        tree = next(f for k, f in remote if k == 'aprs_tree')['pack']
        self.assertEqual(tree['rx_time'], datetime.datetime(2026, 12, 31, 8, 0, 1))
        msg = next(f for k, f in remote if k == 'aprs_msg')['pack']
        self.assertEqual(msg['addresse'], 'MD1AAA')               # renamed on the wire, back here

    def test_recipient_not_masked_without_standing(self):
        """ 'addresse' is a call: renamed before the redaction, the operator without standing reads it """
        self.net('op', 'operator')
        self.traffic()
        msg = next(f for k, f in self._remote('op') if k == 'aprs_msg')['pack']
        self.assertEqual((msg['addresse'], msg['from']), ('MD1AAA', 'MD9OWN'))
        raw = next(f for k, f in self.got['op'] if k == 'aprs_msg')['pack']
        self.assertNotIn('addresse', raw)
        self.assertEqual(raw['dest'], 'MD1AAA')

    def test_net_client_turns_back(self):
        nc = NetClient.__new__(NetClient)
        seen = []
        nc._put = lambda kind, fields: seen.append((kind, fields))
        wire = to_client_wire('aprs_monitor', {'pack': {'rx_time': datetime.datetime(2026, 12, 31, 9, 0),
                                                        'addresse': 'MD2BBB'}})
        NetClient._take_event(nc, 'aprs_monitor', json.loads(json.dumps(wire)))
        self.assertEqual(seen, [('aprs_monitor', {'pack': {'rx_time': datetime.datetime(2026, 12, 31, 9, 0),
                                                           'addresse': 'MD2BBB'}})])

    def test_other_kinds_untouched(self):
        self.assertIs(to_client_wire('alarm', {'a': 1}).__class__, dict)
        fields = {'name': 'x'}
        self.assertIs(to_client_wire('snapshot_changed', fields), fields)
        self.assertIs(from_client_wire('snapshot_changed', fields), fields)


class TestFlood(_Core):
    """ x10 APRS flood (live ~5 packets/s, here 50/s for 10 s worth at once): publishing never blocks on a slow
    remote client, its queue stays bounded and ends in a resync like every other kind """

    def test_flood_bounded(self):
        owner_done = threading.Event()
        subs = {}

        def owner():
            subs['s'] = self.handler.ui_events.subscribe(lambda kind, f: None, name='slow', client='c-slow',
                                                         role='viewer', origin='net',
                                                         record=SimpleNamespace(role='viewer'))
            owner_done.wait(30)
        thr = threading.Thread(target=owner, daemon=True)
        thr.start()
        while 's' not in subs:
            time.sleep(0.01)
        sub = subs['s']
        pack = {'from': 'MD1AAA', 'rx_time': datetime.datetime(2026, 12, 31, 8, 0), 'path': ['WIDE1-1'] * 3,
                'message_text': 'x' * 60, 'raw': b'\x00' * 40}
        t0 = time.monotonic()
        n = 500 + sub.maxlen
        for i in range(n):
            self.handler.ui_events.publish('aprs_monitor', pack=dict(pack, N=i))
        took = time.monotonic() - t0
        owner_done.set()
        thr.join(5)
        self.assertLessEqual(sub.waiting(), sub.maxlen)
        self.assertGreater(sub.dropped, 0)
        self.assertLess(took / n, 0.002, f'{took:.2f} s for {n} packets')


if __name__ == '__main__':
    unittest.main()
