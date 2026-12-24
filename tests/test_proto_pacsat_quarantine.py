"""
PACSAT quarantine and names (doc/protokolle/PACSAT_BROADCAST.md 3.4, 6.2). Against the implementation (skipped
until bound in tests/pacsat_spec_adapter.py). Only properties the spec fixes are checked, never the exact output
of the shared sanitiser:
  - complete files land in data/ft_pacsat/in/<SOURCE_BASECALL>/, PFH stripped, <name>.pfh.json beside them with
    all items (unknown items as hex);
  - name = item 0x26, else <0x02 trimmed>.<0x03 trimmed>, else pacsat_<file_id hex>;
  - names from the PFH are data, never a path: traversal, absolute paths, drive letters, backslashes, ':',
    control characters, Windows reserved names, overlong names;
  - an existing file is never overwritten (counter appended);
  - side file: 'source' = item 0x10, 'heard_from' = AX.25 source of the frames, SHA-256 of the body (3.4);
  - FT history: one line per complete file, call = source, size = body size, also for a duplicate body (3.4);
    hook history(call, name, size, path) from DEV-FileTransfer (contract make_receiver_hooks).
"""
import hashlib
import json
import os
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter

SERVER = adapter.SERVER
RESERVED = {'con', 'prn', 'aux', 'nul'} | {'com%d' % i for i in range(1, 10)} | {'lpt%d' % i for i in range(1, 10)}
NASTY = [
    b'../../../../etc/passwd', b'..\\..\\boot.ini', b'/abs/path.txt', b'C:\\Windows\\evil.exe', b'C:evil.txt',
    b'sub/dir/file.txt', b'a:b.txt', b'\x00\x1b[31mred.txt', b'CON', b'nul.txt', b'COM1.log', b'lpt9',
    b'..', b'.', b'   ', b'name.txt.', b'x' * 250 + b'.txt', b'\xff\xfe\x80name.txt', b'tab\tname.txt',
]


def make_file(body, file_number, user_name=None, name=b'FILE', ext=b'TXT', extra=()):
    items = list(extra)
    if user_name is not None:
        items.insert(0, (0x26, user_name))
    return ref.build_file(body, items, file_number=file_number, name=name, ext=ext)


@adapter.skip_unless('make_receiver')
class QuarantineTest(adapter.RxBase):

    def receive(self, file_bytes, file_id, src=SERVER):
        self.feed_file(file_bytes, file_id, 120, src=src)
        self.assertEqual(self.rx.state(src, '0', file_id), 'complete')

    def assertSafeName(self, name):
        self.assertNotIn('/', name)
        self.assertNotIn('\\', name)
        self.assertNotIn(':', name)
        self.assertNotIn(name, ('', '.', '..'))
        self.assertFalse(any(ord(ch) < 0x20 for ch in name), repr(name))
        self.assertNotIn(name.split('.')[0].strip().lower(), RESERVED, name)
        self.assertLessEqual(len(name.encode('utf-8')), 255)

    def test_pfh_stripped_and_side_file(self):
        body = b'payload ' * 30
        self.receive(make_file(body, 0x123, b'data.bin', extra=[(0x8001, b'\xde\xad\xbe\xef')]), 0x123)
        self.assertEqual(self.quarantine(), {'data.bin': body})
        with open(os.path.join(self.in_dir(), 'data.bin.pfh.json'), encoding='utf-8') as fh:
            text = fh.read()
        json.loads(text)
        self.assertIn('deadbeef', text.lower(), 'unknown items as hex (3.4)')

    def test_base_call_folder(self):
        body = b'ssid ' * 20
        self.receive(make_file(body, 0x123, b'ssid.txt'), 0x123, src='MD2ABC-7')
        self.assertEqual(self.quarantine('MD2ABC'), {'ssid.txt': body})

    def test_name_from_8_3(self):
        body = b'eight three ' * 10
        self.receive(make_file(body, 0x123, None, name=b'README', ext=b'TXT'), 0x123)
        self.assertEqual(self.quarantine(), {'README.TXT': body})

    def test_name_fallback_file_id(self):
        body = b'no name ' * 10
        self.receive(make_file(body, 0x1A2B, None, name=b'        ', ext=b'   '), 0x1A2B)
        names = list(self.quarantine())
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith('pacsat_'), names)
        self.assertIn('1a2b', names[0].lower())

    def test_nasty_names_stay_in_quarantine(self):
        for n, raw in enumerate(NASTY):
            body = b'body %d ' % n * 8
            self.receive(make_file(body, 0x500 + n, raw), 0x500 + n)
        files = self.quarantine()
        self.assertEqual(len(files), len(NASTY), sorted(files))
        for name in files:
            self.assertSafeName(name)
        prefix = os.path.join('data', 'ft_pacsat') + os.sep
        for rel in self.all_files():
            self.assertTrue(rel.startswith(prefix), 'written outside data/ft_pacsat: %s' % rel)
        self.assertFalse(os.path.exists(os.path.join(self.root, 'etc')))

    def test_nasty_8_3_name(self):
        body = b'dos ' * 10
        self.receive(make_file(body, 0x123, None, name=b'../../AU', ext=b'X/Y'), 0x123)
        for name in self.quarantine():
            self.assertSafeName(name)

    def test_collision_never_overwrites(self):
        bodies = [b'first ' * 10, b'second ' * 10, b'third ' * 10]
        for n, body in enumerate(bodies):
            self.receive(make_file(body, 0x600 + n, b'same.txt'), 0x600 + n)
        files = self.quarantine()
        self.assertEqual(files.get('same.txt'), bodies[0])
        self.assertEqual(sorted(files.values()), sorted(bodies))
        for name in files:
            self.assertTrue(name.startswith('same'), name)

    def test_collision_with_reserved_after_sanitising(self):
        bodies = [b'one ' * 10, b'two ' * 10]
        for n, (raw, body) in enumerate(zip((b'a:b.txt', b'a_b.txt'), bodies)):
            self.receive(make_file(body, 0x700 + n, raw), 0x700 + n)
        self.assertEqual(sorted(self.quarantine().values()), sorted(bodies))

    def test_side_file_source_heard_from_sha(self):
        body = b'side file ' * 20
        extra = [(0x10, b'MD5ABC'), (0x11, b'MD5ABC'), (0x12, b'\x00' * 4), (0x13, b'\x00'), (0x14, b'ALL'),
                 (0x15, b'      '), (0x16, b'\x00' * 4), (0x17, b'\xff\xff\xff\x7f'), (0x18, b'\x00')]
        self.receive(make_file(body, 0x123, b'side.txt', extra=extra), 0x123, src='MD2ABC-7')
        with open(os.path.join(self.in_dir('MD2ABC'), 'side.txt.pfh.json'), encoding='utf-8') as fh:
            text = fh.read()
        doc = json.loads(text)
        self.assertEqual(doc.get('source'), 'MD5ABC', "'source' is item 0x10")
        self.assertEqual(str(doc.get('heard_from', '')).upper(), 'MD2ABC-7', "'heard_from' the AX.25 source")
        self.assertIn(hashlib.sha256(body).hexdigest(), text.lower(), 'SHA-256 of the body')

    def test_history_line_per_file(self):
        lines = []
        self.rx = self.new_receiver(hooks={'history': lambda *a: lines.append(a)})
        body = b'history ' * 25
        self.receive(make_file(body, 0x123, b'hist.txt'), 0x123, src='MD2ABC-3')
        self.assertEqual(len(lines), 1)
        call, name, size, path = lines[0]
        self.assertEqual(adapter.base_call(call), 'MD2ABC', 'call = source')
        self.assertEqual(size, len(body), 'size = body size (PFH stripped)')
        self.assertEqual(name, 'hist.txt')
        self.assertTrue(os.path.isfile(path))
        with open(path, 'rb') as fh:
            self.assertEqual(fh.read(), body)
        # 3.4: a duplicate body is not stored again, the history line is written all the same
        self.receive(make_file(body, 0x124, b'other.txt'), 0x124, src='MD3ABC')
        self.assertEqual(len(lines), 2)
        self.assertEqual(adapter.base_call(lines[1][0]), 'MD3ABC')
        self.assertEqual(lines[1][2], len(body))
        self.assertEqual(self.quarantine('MD3ABC'), {})

    def test_history_not_written_for_refused_or_partial(self):
        lines = []
        self.rx = self.new_receiver(hooks={'history': lambda *a: lines.append(a)}, pb_rx_deny_calls=['MD4ABC'])
        file_bytes = make_file(b'p' * 500, 0x123, b'part.txt')
        self.feed_file(file_bytes, 0x123, 120, src='MD4ABC')
        self.feed_pieces(file_bytes, 0x123, [(0, 300)])
        self.assertEqual(lines, [])

    def test_side_file_name_from_pfh_cannot_escape(self):
        self.receive(make_file(b'z' * 50, 0x123, b'../x.pfh.json'), 0x123)
        own = os.path.join('data', 'ft_pacsat', 'in', SERVER) + os.sep
        for rel in self.all_files():
            self.assertTrue(rel.startswith(os.path.join('data', 'ft_pacsat') + os.sep), rel)
            if os.path.basename(rel).startswith('x.') or os.path.basename(rel).endswith('x.pfh.json'):
                self.assertTrue(rel.startswith(own), rel)


if __name__ == '__main__':
    unittest.main()
