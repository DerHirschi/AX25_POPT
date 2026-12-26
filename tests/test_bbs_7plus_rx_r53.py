"""PRIO 88 stage 2: incoming 7PLUS parts are collected and stored (bbs/bbs_7plus_rx.py).

Spec: doc/protokolle/bbs_forward.md 3.10. Checks: only PN to own calls, not held, bounded; parts in any order and
over a restart; damaged part waits for a good copy; plain name, never overwritten, not executable; limits per
sender and in all; expiry; ZIP stored as it came, unpacked only on request and only within the limits; the hooks
in the forward receive and the facade.
"""
import io
import os
import stat
import tempfile
import time
import unittest
import zipfile
from unittest.mock import MagicMock, patch

from bbs import bbs_7plus_rx as rx
from fnc import sevenplus

DATA = bytes((i * 13 + 5) % 256 for i in range(20000))      # 3 parts


def mail(body, bid='1_MD2BBS', sender='MD2XYZ', receiver='MD1ABC', typ='P', **kw):
    return dict(message_type=typ, sender=sender, receiver=receiver, bid_mid=bid, msg=body, **kw)


def parts(data=DATA, name='logbook.adi'):
    return sevenplus.encode(data, name)


def zip_bytes(entries, link=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
        if link:
            info = zipfile.ZipInfo(link)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, '/etc/passwd')
    return out.getvalue()


class Base(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self._tmp.name, 'files')
        self.now = [1_800_000_000.0]
        self.unzip = [False]
        self.box = self.inbox()

    def tearDown(self):
        self._tmp.cleanup()

    def inbox(self):
        return rx.SevenPlusInbox(self.root, lambda: ['MD1ABC-2', 'MD1SYS'], unzip_on=lambda: self.unzip[0],
                                 clock=lambda: self.now[0], worker=False)

    def feed(self, texts, box=None, **kw):
        box = box or self.box
        for n, text in enumerate(texts, 1):
            self.assertTrue(box.offer(mail(text, bid=f'{n}_{kw.get("tag", "A")}', **kw.get('mail', {}))))
        box.process()

    def stored(self, name):
        with open(os.path.join(self.root, name), 'rb') as fh:
            return fh.read()


class TestOffer(Base):

    def test_only_pn_to_own_calls_not_held_bounded(self):
        body = parts()[0]
        for msg in (mail(body, typ='T'), mail(body, receiver='MD9OTH'), mail(body, flag='H'),   # B: R69 test
                    mail(body, hold=True), mail(b'hello'), mail(b' go_7+.' + b'x' * rx.MAX_MAIL_BYTES)):
            self.assertFalse(self.box.offer(msg), msg.get('receiver'))
        self.assertTrue(self.box.offer(mail(body, receiver='MD1ABC-5')))
        self.assertTrue(self.box.offer(mail(body.decode('latin-1'), receiver='md1sys')))

    def test_queue_bounded(self):
        with patch.object(rx, 'QUEUE_MAX', 2), self.assertLogs('BBS', 'WARNING'):
            results = [self.box.offer(mail(parts()[0], bid=str(n))) for n in range(4)]
        self.assertEqual(results, [True, True, False, False])


class TestCollect(Base):

    def test_parts_in_any_order_give_the_file(self):
        p = parts()
        self.feed([p[2], p[0], p[1]])
        self.assertEqual(self.stored('logbook.adi'), DATA)
        self.assertFalse(os.path.exists(os.path.join(self.root, rx.SPOOL_DIR, 'MD2XYZ')))
        [entry] = self.box.files()
        self.assertEqual((entry['name'], entry['bytes'], entry['sender'], entry['receiver']),
                         ('logbook.adi', len(DATA), 'MD2XYZ', 'MD1ABC'))
        self.assertEqual(entry['bids'], ['1_A', '2_A', '3_A'])
        self.assertEqual(self.box.pending(), [])

    def test_waiting_parts_survive_a_restart(self):
        p = parts()
        self.feed(p[:2])
        [wait] = self.box.pending()
        self.assertEqual((wait['name83'], wait['total'], wait['parts']), ('LOGBOOK.ADI', 3, [1, 2]))
        box2 = self.inbox()
        self.feed([p[2]], box=box2, tag='B')
        self.assertEqual(self.stored('logbook.adi'), DATA)
        self.assertEqual(box2.files()[0]['name'], 'logbook.adi')

    def test_same_bid_twice_spooled_once(self):
        p = parts()
        for _ in range(2):
            self.box.offer(mail(p[0], bid='7_X'))
        self.box.process()
        folder = os.path.join(self.root, rx.SPOOL_DIR, 'MD2XYZ')
        [group] = os.listdir(folder)
        self.assertEqual(sorted(os.listdir(os.path.join(folder, group))), ['0001.7p', 'meta.json'])

    def test_damaged_part_waits_for_a_good_copy(self):
        p = parts()
        bad = bytearray(p[1])
        line = bad.index(b'\r') + 1                 # first code line: two characters changed, not repairable
        bad[line + 3] ^= 0x01
        bad[line + 9] ^= 0x01
        with self.assertLogs('BBS', 'INFO') as logs:
            self.feed([p[0], bytes(bad), p[2]])
        self.assertTrue(any('damaged lines' in line for line in logs.output))
        self.assertEqual(self.box.files(), [])
        self.feed([p[1]], tag='B')
        self.assertEqual(self.stored('logbook.adi'), DATA)

    def test_plain_name_never_overwritten_not_executable(self):
        self.feed(parts(b'first', '../../bin/run.sh'))
        self.feed(parts(b'second', 'C:\\x\\run.sh'), tag='B')
        self.assertEqual(sorted(n for n in os.listdir(self.root) if not n.startswith('.')), ['run.sh', 'run_1.sh'])
        self.assertEqual((self.stored('run.sh'), self.stored('run_1.sh')), (b'first', b'second'))
        self.assertEqual(os.stat(os.path.join(self.root, 'run.sh')).st_mode & 0o111, 0)

    def test_expiry(self):
        self.feed(parts()[:1])
        self.now[0] += (rx.KEEP_DAYS - 1) * 86400
        self.assertEqual(self.box.expire(), 0)
        self.now[0] += 2 * 86400
        with self.assertLogs('BBS', 'INFO') as logs:
            self.assertEqual(self.box.expire(), 1)
        self.assertIn('parts missing: [2, 3]', logs.output[0])
        self.assertEqual(self.box.pending(), [])


class TestLimits(Base):

    def test_file_size_from_header(self):
        with patch.object(rx, 'MAX_RX_FILE', 1000), self.assertLogs('BBS', 'INFO'):
            self.feed(parts()[:1])
        self.assertEqual(self.box.pending(), [])

    def test_open_files_per_sender(self):
        with patch.object(rx, 'MAX_GROUPS_PER_SENDER', 1), self.assertLogs('BBS', 'WARNING'):
            self.feed([parts()[0], parts(DATA, 'other.bin')[0]])
        self.assertEqual([w['name83'] for w in self.box.pending()], ['LOGBOOK.ADI'])

    def test_spool_bytes_per_sender(self):
        with patch.object(rx, 'MAX_SPOOL_PER_SENDER', 15000), self.assertLogs('BBS', 'WARNING'):
            self.feed(parts()[:2])
        self.assertEqual(self.box.pending()[0]['parts'], [1])

    def test_files_per_sender_a_day_and_folder_full(self):
        with patch.object(rx, 'FILES_PER_SENDER_DAY', 1), self.assertLogs('BBS', 'WARNING'):
            self.feed(parts(b'one', 'a.txt'))
            self.feed(parts(b'two', 'b.txt'), tag='B')
        self.assertEqual([e['name'] for e in self.box.files()], ['a.txt'])
        with patch.object(rx, 'MAX_STORED', 5), self.assertLogs('BBS', 'WARNING'):
            self.feed(parts(b'three', 'c.txt'), mail={'sender': 'MD3XYZ'}, tag='C')
        self.assertEqual([e['name'] for e in self.box.files()], ['a.txt'])


class TestSecurityFixes(Base):
    """ SECURITY>KOORDINATION-253: M1 disk counted from the disk, files a day from all senders; M2 one global
        repair budget, the sender table never emptied; S3 decode tries per file; S4 mails without BID """

    def test_files_a_day_from_all_senders(self):
        with patch.object(rx, 'FILES_PER_DAY', 2), self.assertLogs('BBS', 'WARNING'):
            for n in range(3):
                self.feed(parts(bytes([n]) * 40, f'f{n}.txt'), tag=f'D{n}', mail={'sender': f'MD{n + 2}XYZ'})
        self.assertEqual([e['name'] for e in self.box.files()], ['f0.txt', 'f1.txt'])

    def test_disk_counts_files_not_in_the_index(self):
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, 'old.bin'), 'wb') as fh:
            fh.write(b'x' * 100)
        self.assertEqual(rx.disk_usage(self.root), (1, 100))
        with patch.object(rx, 'INDEX_MAX', 1), self.assertLogs('BBS', 'WARNING'):
            self.feed(parts(b'abc', 'a.txt'))
        self.assertEqual(self.box.files(), [])

    def test_unzip_only_into_the_room_left(self):
        folder = os.path.join(self.root, 'u')
        archive = zip_bytes([('a.txt', b'a' * 1000), ('b.txt', b'b' * 1000)])
        self.assertEqual(rx.unzip(archive, folder, room_bytes=1500), (rx.UNZIP_REFUSED, 'file folder full'))
        self.assertEqual(rx.unzip(archive, folder, room_files=1), (rx.UNZIP_REFUSED, 'file folder full'))
        self.assertEqual(rx.unzip(archive, folder, room_bytes=2000, room_files=2)[0], rx.UNZIP_OK)

    def test_global_budget_and_sender_table(self):
        with patch.object(rx, 'BUDGET_SENDERS', 3):
            first = self.box._budget('MD2AAA')
            taken = 0
            while first.take():
                taken += 1
            self.assertEqual(taken, sevenplus.MAX_REPAIRS)
            for n in range(5):
                self.box._budget(f'MD3X{n}')
            self.assertEqual(len(self.box._budgets), 3)              # the oldest dropped, never all
            self.assertFalse(self.box._budget('MD4NEW').take())       # the global budget is spent

    def test_decode_tries_per_file(self):
        p = parts()
        bad = bytearray(p[1])
        line = bad.index(b'\r') + 1
        bad[line + 3] ^= 0x01
        bad[line + 9] ^= 0x01
        with patch.object(rx, 'DECODE_TRIES', 2), patch.object(sevenplus, 'decode_mails',
                                                                wraps=sevenplus.decode_mails) as dec, \
                self.assertLogs('BBS', 'INFO'):
            self.feed([p[0], bytes(bad), p[2]])
            for n in range(4):                                   # more damaged copies: no new part number
                self.feed([bytes(bad)[:-1] + bytes([n + 48]) + b'\r'], tag=f'C{n}')
        self.assertEqual(dec.call_count, 2)
        self.assertEqual(self.box.files(), [])

    def test_mail_without_bid_once(self):
        p = parts()
        for _ in range(3):
            self.assertTrue(self.box.offer(mail(p[0], bid='')))
        self.box.process()
        folder = os.path.join(self.root, rx.SPOOL_DIR, 'MD2XYZ')
        [group] = os.listdir(folder)
        self.assertEqual(sorted(os.listdir(os.path.join(folder, group))), ['0001.7p', 'meta.json'])


class TestZip(Base):

    def test_stored_as_it_came_by_default(self):
        archive = zip_bytes([('qso.log', b'x' * 3000)])
        self.feed(parts(archive, 'qso.zip'))
        [entry] = self.box.files()
        self.assertEqual((entry['name'], entry['unpacked'], entry['unzip']), ('qso.zip', [], ''))
        self.assertEqual(self.stored('qso.zip'), archive)

    def test_unpacked_on_request_with_plain_names(self):
        self.unzip[0] = True
        archive = zip_bytes([('logs/qso.log', b'x' * 3000), ('../../evil.sh', b'echo'), ('dir/', b'')])
        self.feed(parts(archive, 'qso.zip'))
        [entry] = self.box.files()
        self.assertEqual(entry['unzip'], rx.UNZIP_OK)
        self.assertEqual(sorted(entry['unpacked']), ['qso_zip/evil.sh', 'qso_zip/qso.log'])
        with open(os.path.join(self.root, 'qso_zip', 'qso.log'), 'rb') as fh:
            self.assertEqual(fh.read(), b'x' * 3000)

    def test_refused_archives_stay_packed(self):
        folder = os.path.join(self.root, 'out')
        cases = {'encrypted entry': None, 'link entry': zip_bytes([('a', b'1')], link='lnk'),
                 'packing ratio too high': zip_bytes([('zeros', b'\0' * (2 * 1024 * 1024))]),
                 'not a readable ZIP': b'PK\x03\x04 broken'}
        raw = bytearray(zip_bytes([('a.txt', b'secret' * 50)]))
        for sig, off in ((b'PK\x03\x04', 6), (b'PK\x01\x02', 8)):
            raw[raw.find(sig) + off] |= 1
        cases['encrypted entry'] = bytes(raw)
        for reason, data in cases.items():
            self.assertEqual(rx.unzip(data, folder), (rx.UNZIP_REFUSED, reason), reason)
        with patch.object(rx, 'UNZIP_ENTRIES', 2):
            self.assertEqual(rx.unzip(zip_bytes([('a', b'1'), ('b', b'2'), ('c', b'3')]), folder)[0],
                             rx.UNZIP_REFUSED)
        with patch.object(rx, 'UNZIP_TOTAL', 100):
            self.assertEqual(rx.unzip(zip_bytes([('a', os.urandom(200))]), folder),
                             (rx.UNZIP_REFUSED, 'too big unpacked'))
        self.assertFalse(os.path.exists(folder))

    def test_refusal_is_noted_in_the_index(self):
        self.unzip[0] = True
        bomb = zip_bytes([('zeros', b'\0' * (2 * 1024 * 1024))])
        with self.assertLogs('BBS', 'WARNING'):
            self.feed(parts(bomb, 'bomb.zip'))
        [entry] = self.box.files()
        self.assertEqual(entry['unzip'], 'refused: packing ratio too high')
        self.assertEqual(self.stored('bomb.zip'), bomb)


class TestWorkerAndHooks(unittest.TestCase):

    def test_worker_thread_takes_the_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = rx.SevenPlusInbox(tmp, lambda: ['MD1ABC'])
            try:
                for n, text in enumerate(parts(), 1):
                    box.offer(mail(text, bid=str(n)))
                deadline = time.time() + 20
                while not box.files() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual([e['name'] for e in box.files()], ['logbook.adi'])
            finally:
                box.stop()

    def test_forward_receive_hands_the_mail_over(self):
        from bbs.bbs_fwd_connection import BBSConnection
        conn = BBSConnection.__new__(BBSConnection)
        conn._bbs = MagicMock()
        msg = mail(b'text')
        conn._rx_msg_header = {'1_A': msg}
        conn._dest_bbs_call = 'MD2BBS'
        conn._after_rx_stored('1_A', [], 'tag> ')
        conn._bbs.note_rx_mail.assert_called_once_with(msg)

    def test_bbs_note_never_raises(self):
        from bbs.bbs_main import BBS
        box = MagicMock()
        box.sevenplus_inbox.side_effect = RuntimeError('x')
        box._logTag = 'BBS> '
        with self.assertLogs('BBS', 'ERROR'):
            BBS.note_rx_mail(box, mail(b'x'))

    def test_facade_lists_files_and_pending(self):
        from bbs.bbs_center_facade import BbsCenterRead
        bbs = MagicMock()
        bbs.sevenplus_inbox.return_value.files.return_value = [{'name': 'a.txt'}]
        bbs.sevenplus_inbox.return_value.pending.return_value = [{'name83': 'B.TXT'}]
        read = BbsCenterRead(lambda: bbs)
        self.assertEqual(read.attachments(), [{'name': 'a.txt'}])
        self.assertEqual(read.attachments_pending(), [{'name83': 'B.TXT'}])


if __name__ == '__main__':
    unittest.main()
