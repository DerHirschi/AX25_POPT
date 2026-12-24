"""
PACSAT receiver acceptance rules and safety (doc/protokolle/PACSAT_BROADCAST.md 3.2, 6.1, 6.7, 11;
section 10 points 6 and 7). Against the implementation (skipped until bound in tests/pacsat_spec_adapter.py).
  - section 11: every planned key with its default, all switches off;
  - shipped defaults: nothing received, stored or sent;
  - each rule of 3.2 refuses on its own (the other rules permissive); refused keys forgotten after
    rx_refused_keep_h (virtual clock); rule 4 is a refusal, not an invalid PFH (PB-SPEC-3); rule 8: 32 active
    keys allowed, the 33rd refused (PB-SPEC-5); rule 7 disk < 5 % free (hook disk_low, DEV-FileTransfer);
  - nothing sent with only the receiver on, whatever is heard [PB-21];
  - nothing executed, opened or unpacked; .exe/.com and compressed bodies stored as received [PB-23].
Refuse reasons as counters refused_<reason> (call, size, type, expired, store, active): names from
DEV-FileTransfer, not the spec (3.2 names only the 'store' reason). Not testable here: the marking of
.exe/.com in the list (PB-23, GUI).
"""
import os
import struct
import subprocess
import unittest
from unittest import mock

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter

SERVER = adapter.SERVER
T0 = 1798070400
MIB = 1024 * 1024

DEFAULTS = {
    'pb_rx_enabled': False, 'pb_monitor': False, 'pb_rx_ports': [], 'pb_rx_allow_calls': [],
    'pb_rx_deny_calls': [], 'pb_rx_max_size': 2 * MIB, 'pb_rx_deny_types': [6, 7], 'pb_rx_max_active': 32,
    'pb_store_budget': 50 * MIB, 'pb_part_keep_days': 3, 'rx_unknown_budget': 1 * MIB, 'rx_unknown_keep_min': 60,
    'rx_refused_keep_h': 24, 'pfh_max': 1024, 'pb_max_intervals': 4096,
    'pb_req_enabled': False, 'pb_req_ports': [], 'pb_req_idle_s': 120, 'pb_req_delay_min': 10,
    'pb_req_delay_max': 60, 'pb_req_min_gap_s': 300, 'pb_req_max_per_hour': 6, 'pb_req_min_hole': 32,
    'pb_req_server_seen_min': 10, 'pb_req_dest': {},
    'pb_tx_enabled': False, 'pb_tx_ports': [], 'pb_tx_pfh_every': 32, 'pb_quiet_s': 5, 'pb_tx_airtime_pct': 20,
    'pb_tx_hole_gap_s': 60, 'pb_tx_req_per_call_h': 12, 'pb_tx_path': '', 'pb_tx_max_size': 2 * MIB,
}
KEYS_WITHOUT_DEFAULT = ()


def make_file(size_body=600, file_number=0x123, file_type=0, extra=(), name=b'file.txt', seed=3):
    body = bytes(((i * 13) ^ seed) & 0xFF for i in range(size_body))
    items = [(0x26, name)] + list(extra)
    return ref.build_file(body, items, file_number=file_number, file_type=file_type, create=T0, modified=T0), body


def extended(expire):
    return [(0x10, b'MD2ABC'), (0x11, b'MD2ABC'), (0x12, struct.pack('<I', T0 - 600)), (0x13, b'\x00'),
            (0x14, b'ALL'), (0x15, b'      '), (0x16, b'\x00' * 4), (0x17, struct.pack('<I', expire)),
            (0x18, b'\x00')]


@adapter.skip_unless('config_defaults')
class ConfigDefaultsTest(unittest.TestCase):
    def test_all_keys_and_defaults(self):
        cfg = adapter.get('config_defaults')()
        for key, value in DEFAULTS.items():
            self.assertIn(key, cfg)
            got = cfg[key]
            if isinstance(value, list):
                got = sorted(got)
            self.assertEqual(got, value, key)
        for key in KEYS_WITHOUT_DEFAULT:
            self.assertIn(key, cfg)

    def test_all_switches_off(self):
        cfg = adapter.get('config_defaults')()
        for key in ('pb_rx_enabled', 'pb_monitor', 'pb_req_enabled', 'pb_tx_enabled'):
            self.assertFalse(cfg[key], key)
        for key in ('pb_rx_ports', 'pb_req_ports', 'pb_tx_ports'):
            self.assertFalse(cfg[key], key)


@adapter.skip_unless('make_receiver')
class ShippedDefaultsTest(adapter.RxBase):
    CFG_BASE = {}

    def test_nothing_received_or_sent(self):
        file_bytes, _ = make_file()
        self.feed_file(file_bytes, 0x123, 200)
        self.feed(ref.encode_request(0x123, 200, [(0, 10)]), src='MD3ABC', dest=SERVER)
        self.run_for(3600, step=10)
        self.assertNotIn(self.state(0x123), ('active', 'complete'))
        self.assertEqual(self.quarantine(), {})
        self.assertEqual(self.sent.frames, [])


@adapter.skip_unless('make_receiver')
class AcceptanceRulesTest(adapter.RxBase):
    """Base: receiver on, port 0; each test changes one rule."""

    def receive(self, file_bytes, file_id=0x123, src=SERVER, port='0'):
        self._before = self.quarantine(adapter.base_call(src))
        self.feed_file(file_bytes, file_id, 200, src=src, port=port)
        return self.rx.state(src, port, file_id)

    def assertRefused(self, state, call=SERVER):
        self.assertNotIn(state, ('active', 'complete'))
        self.assertEqual(self.quarantine(call), self._before, 'nothing new in the quarantine')

    def test_base_accepts(self):
        file_bytes, body = make_file()
        self.assertEqual(self.receive(file_bytes), 'complete')
        self.assertEqual(self.quarantine(), {'file.txt': body})

    def test_1_rx_disabled(self):
        self.rx = self.new_receiver(pb_rx_enabled=False)
        self.assertRefused(self.receive(make_file()[0]))

    def test_2_port_not_listed(self):
        self.rx = self.new_receiver(pb_rx_ports=['0'])
        self.assertRefused(self.receive(make_file()[0], port='1'))
        self.rx = self.new_receiver(pb_rx_ports=[])
        self.assertRefused(self.receive(make_file()[0], port='0'))

    def test_3_deny_call_base_call(self):
        self.rx = self.new_receiver(pb_rx_deny_calls=['MD2ABC'])
        self.assertRefused(self.receive(make_file()[0], src='MD2ABC-5'))
        self.assertRefused(self.receive(make_file(file_number=0x124)[0], file_id=0x124, src='MD2ABC'))

    def test_3_allow_list(self):
        self.rx = self.new_receiver(pb_rx_allow_calls=['MD3ABC'])
        self.assertRefused(self.receive(make_file()[0], src='MD2ABC'))
        self.assertEqual(self.receive(make_file(file_number=0x124)[0], file_id=0x124, src='MD3ABC-2'), 'complete')

    def test_3_deny_wins_over_allow(self):
        self.rx = self.new_receiver(pb_rx_allow_calls=['MD2ABC'], pb_rx_deny_calls=['MD2ABC'])
        self.assertRefused(self.receive(make_file()[0]))

    def test_refuse_reasons_counted(self):
        """One refusal per rule 3-6, each counted under its own reason (names refused_*: DEV-FileTransfer)."""
        self.rx = self.new_receiver(pb_rx_deny_calls=['MD4ABC'], pb_rx_max_size=5000)
        self.receive(make_file(file_number=0x1)[0], file_id=0x1, src='MD4ABC')
        self.receive(make_file(6000, file_number=0x2)[0], file_id=0x2)
        self.receive(make_file(file_number=0x3, file_type=6)[0], file_id=0x3)
        self.receive(make_file(file_number=0x4, extra=extended(T0 - 10))[0], file_id=0x4)
        counters = self.rx.counters()
        for reason in ('call', 'size', 'type', 'expired'):
            self.assertEqual(counters.get('refused_' + reason), 1, reason)
        for fid, src in ((1, 'MD4ABC'), (2, SERVER), (3, SERVER), (4, SERVER)):
            self.assertEqual(self.rx.state(src, '0', fid), 'refused')
        self.assertEqual(self.quarantine(), {})

    def test_4_max_size(self):
        small, _ = make_file(500)
        self.rx = self.new_receiver(pb_rx_max_size=len(small))
        self.assertEqual(self.receive(small), 'complete')
        big, _ = make_file(501, file_number=0x124)
        # PB-SPEC-3: a valid PFH of a larger file is refused (rule 4), not collected again as invalid
        state = self.receive(big, file_id=0x124)
        self.assertRefused(state)
        self.assertEqual(state, 'refused')
        counters = self.rx.counters()
        self.assertEqual(counters.get('refused_size'), 1, 'refused_size (DEV-FileTransfer)')
        self.assertEqual(counters.get('pfh_bad', 0), 0, 'not an invalid PFH (PB-SPEC-3)')

    def test_4_default_2_mib_refused_not_invalid(self):
        # PFH of a 3 MiB file: valid for the parser (<= 2^24), refused by the default pb_rx_max_size 2 MiB
        body = make_file(100)[1]
        items = ref.mandatory_items(file_number=0x123, create=T0, modified=T0) + [(0x26, b'big.bin')]
        pfh = ref.fix_pfh(items, body, file_size=3 * MIB)
        self._before = {}
        self.feed(ref.encode_broadcast(0x123, 0, 0, pfh))
        self.assertEqual(self.state(0x123), 'refused')
        self.assertEqual(self.rx.counters().get('pfh_bad', 0), 0)
        # raised limit: the same PFH is accepted
        self.rx = self.new_receiver(pb_rx_max_size=4 * MIB)
        self.feed(ref.encode_broadcast(0x124, 0, 0, ref.fix_pfh(
            ref.mandatory_items(file_number=0x124, create=T0, modified=T0), body, file_size=3 * MIB)))
        self.assertEqual(self.state(0x124), 'active')

    def test_4_over_2_24_is_invalid_not_refused(self):
        # file size > 2^24: PB-9 (invalid PFH, collected again), never a refusal
        body = make_file(100)[1]
        items = ref.mandatory_items(file_number=0x123, create=T0, modified=T0)
        pfh = ref.fix_pfh(items, body, file_size=(1 << 24) + 1)
        self.feed(ref.encode_broadcast(0x123, 0, 0, pfh))
        self.assertNotEqual(self.state(0x123), 'refused')
        self.assertNotIn(self.state(0x123), ('active', 'complete'))
        self.assertEqual(self.rx.counters().get('refused_size', 0), 0)
        self.assertGreaterEqual(self.rx.counters().get('pfh_bad', 0), 1, 'pfh_bad (DEV-FileTransfer)')

    def test_5_deny_types_default(self):
        for ftype in (6, 7):
            file_bytes, _ = make_file(file_number=0x200 + ftype, file_type=ftype, name=b'prog.exe')
            self.assertRefused(self.receive(file_bytes, file_id=0x200 + ftype))
        self.assertEqual(self.receive(make_file(file_number=0x300, file_type=0x0A)[0], file_id=0x300), 'complete')

    def test_5_deny_types_empty(self):
        self.rx = self.new_receiver(pb_rx_deny_types=[])
        file_bytes, body = make_file(file_type=6, name=b'prog.exe')
        self.assertEqual(self.receive(file_bytes), 'complete')
        self.assertEqual(list(self.quarantine().values()), [body])

    def test_6_expired(self):
        old, _ = make_file(extra=extended(T0 - 1))
        self.assertRefused(self.receive(old))
        fresh, _ = make_file(file_number=0x124, extra=extended(T0 + 86400))
        self.assertEqual(self.receive(fresh, file_id=0x124), 'complete')

    def test_6_expire_uses_clock(self):
        file_bytes, _ = make_file(extra=extended(T0 + 3600))
        self.clock.advance(7200)
        self.assertRefused(self.receive(file_bytes))

    def test_7_store_budget(self):
        file_bytes, _ = make_file(5000)
        self.rx = self.new_receiver(pb_store_budget=3000)
        state = self.receive(file_bytes)
        self.assertRefused(state)
        self.assertEqual(state, 'refused')
        self.assertEqual(self.rx.counters().get('refused_store'), 1, 'refused_store (DEV-FileTransfer)')

    def test_7_disk_low(self):
        """3.2 rule 7: less than 5 % free disk -> refuse ('store' reason). Hook disk_low from DEV-FileTransfer."""
        self.rx = self.new_receiver(hooks={'disk_low': lambda: True})
        file_bytes, _ = make_file(600)
        state = self.receive(file_bytes)
        self.assertRefused(state)
        self.assertEqual(state, 'refused')
        self.assertEqual(self.rx.counters().get('refused_store'), 1)
        # enough disk again: a new key is accepted (the refused one stays refused for rx_refused_keep_h)
        self.rx = self.new_receiver(hooks={'disk_low': lambda: False})
        self.assertEqual(self.receive(make_file(600, file_number=0x124, seed=4)[0], file_id=0x124), 'complete')

    def test_7_budget_counts_quarantine(self):
        f1, _ = make_file(3000, file_number=0x1, seed=1)
        f2, _ = make_file(3000, file_number=0x2, seed=2)
        self.rx = self.new_receiver(pb_store_budget=5000)
        self.assertEqual(self.receive(f1, file_id=0x1), 'complete')
        self.assertRefused(self.receive(f2, file_id=0x2))

    def test_8_default_32_active_33rd_refused(self):
        """3.2 rule 8 (PB-SPEC-5): 32 may be active, the 33rd is refused."""
        for n in range(1, 34):
            file_bytes = make_file(300, file_number=n, seed=n)[0]
            plen = ref.parse_pfh(file_bytes)['body_offset']
            self.feed_pieces(file_bytes, n, [(0, plen)])
            if n <= 32:
                self.assertEqual(self.state(n), 'active', 'key %d of 32' % n)
        self.assertEqual(self.state(33), 'refused')
        self.assertEqual(self.rx.counters().get('refused_active'), 1, 'refused_active (DEV-FileTransfer)')

    def test_8_max_active(self):
        self.rx = self.new_receiver(pb_rx_max_active=2)
        files = [make_file(2000, file_number=n, seed=n)[0] for n in (1, 2, 3)]
        for n, file_bytes in zip((1, 2), files):
            plen = ref.parse_pfh(file_bytes)['body_offset']
            self.feed_pieces(file_bytes, n, [(0, plen)])
            self.assertEqual(self.state(n), 'active')
        plen = ref.parse_pfh(files[2])['body_offset']
        self.feed_pieces(files[2], 3, [(0, plen)])
        self.assertNotEqual(self.state(3), 'active', 'pb_rx_max_active 2: a third active key refused')

    def test_refused_forgotten_after_keep_time(self):
        self.rx = self.new_receiver(pb_rx_deny_calls=['MD2ABC'])
        file_bytes, _ = make_file()
        self.assertEqual(self.receive(file_bytes), 'refused')
        self.run_for(23 * 3600, step=300)
        self.feed_file(file_bytes, 0x123, 200)
        self.assertEqual(self.state(0x123), 'refused')
        self.run_for(25 * 3600, step=300)
        self.assertIsNone(self.state(0x123), 'rx_refused_keep_h 24: forgotten')
        self.assertEqual(self.quarantine(), {})

    def test_refused_frames_not_stored(self):
        self.rx = self.new_receiver(pb_rx_deny_calls=['MD2ABC'])
        file_bytes, _ = make_file(20000)
        self.receive(file_bytes)
        part = os.path.join(self.data_dir, 'ft_pacsat', 'part')
        size = sum(os.path.getsize(os.path.join(b, n)) for b, _, fs in os.walk(part) for n in fs
                   if not n.endswith('.json'))
        self.assertLess(size, 1000, 'refused key: frames only counted')


@adapter.skip_unless('make_receiver')
class NothingSentTest(adapter.RxBase):
    """PB-21: only the receiver on, all kinds of traffic heard for hours of virtual time."""
    CFG = {'pb_rx_ports': ['0', '1'], 'pb_monitor': True}

    def test_nothing_sent(self):
        file_bytes, _ = make_file(3000)
        for port in ('0', '1'):
            self.feed_pieces(file_bytes, 0x123, [(0, 400), (1200, 200)], port=port)
            self.feed(ref.encode_request(0x123, 200, [(400, 800)]), src='MD3ABC', dest=SERVER, port=port)
            self.feed(ref.encode_request(0x123, 200, cc=0), src='MD3ABC', dest=adapter.MYCALL, port=port)
            self.feed(ref.encode_request(0x123, 200, [(0, 10)]), src='MD3ABC', dest=adapter.MYCALL, port=port)
            self.feed(b'\x00' * 20, pid=0xBD, port=port)
            self.feed(b'\x00' * 20, pid=0xBD, dest=adapter.MYCALL, port=port)
        self.run_for(6 * 3600, step=5)
        self.assertEqual(self.sent.frames, [])


@adapter.skip_unless('make_receiver')
class NoExecutionTest(adapter.RxBase):
    """PB-23 / 6.1: nothing executed, opened or unpacked; stored as received."""
    CFG = {'pb_rx_deny_types': []}

    def test_exe_and_compressed_untouched(self):
        mz = b'MZ' + bytes(range(256)) * 4
        pk = b'PK\x03\x04' + b'\x14\x00' + bytes(range(200))
        exe = ref.build_file(mz, [(0x26, b'tool.exe')], file_number=0x10, file_type=6)
        zipped = ref.build_file(pk, [(0x26, b'pack.zip'), (0x19, b'\x02')], file_number=0x11, file_type=0x0A)
        guards = [mock.patch.object(subprocess, 'Popen'), mock.patch.object(subprocess, 'run'),
                  mock.patch.object(subprocess, 'call'), mock.patch.object(os, 'system'),
                  mock.patch('shutil.unpack_archive'), mock.patch('zipfile.ZipFile'), mock.patch('tarfile.open'),
                  mock.patch('webbrowser.open'), mock.patch('gzip.open'), mock.patch('zlib.decompress'),
                  mock.patch('lzma.open'), mock.patch('bz2.open')]
        if hasattr(os, 'startfile'):
            guards.append(mock.patch.object(os, 'startfile'))
        mocks = [g.start() for g in guards]
        try:
            self.feed_file(exe, 0x10, 200)
            self.feed_file(zipped, 0x11, 200)
            self.run_for(60, step=5)
        finally:
            for g in guards:
                g.stop()
        self.assertEqual(self.state(0x10), 'complete')
        self.assertEqual(self.state(0x11), 'complete')
        for m in mocks:
            self.assertFalse(m.called, m)
        files = self.quarantine()
        self.assertIn(mz, files.values())
        self.assertIn(pk, files.values())
        self.assertEqual(len(files), 2, 'compressed body not unpacked into further files')


if __name__ == '__main__':
    unittest.main()
