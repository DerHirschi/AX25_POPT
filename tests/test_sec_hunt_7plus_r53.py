"""
Security hunt R53, PRIO 88 (7PLUS attachments, stage 1+2): attacks on collecting, storing and unpacking.
Taken over from DEV-Security/jagd_r53 (SECURITY>KOORDINATION-253); the two red ones were M1/M2.
Free inventions only (MD<n>xxx). Temp folders, no Tk.
"""
import io
import os
import stat
import zipfile

from bbs import bbs_7plus_rx as rx
from fnc import sevenplus
from test_bbs_7plus_rx_r53 import Base, mail


def zbytes(entries, method=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', method) as zf:
        for name, data in entries:
            if isinstance(name, zipfile.ZipInfo):
                zf.writestr(name, data)
            else:
                zf.writestr(name, data)
    return out.getvalue()


def all_files(root):
    out = []
    for base, dirs, files in os.walk(root):
        for f in files:
            out.append(os.path.relpath(os.path.join(base, f), root))
    return out


class TestUnzip(Base):
    def test_path_names_stay_inside(self):
        dest = os.path.join(self.root, 'u')
        data = zbytes([('../../evil.txt', b'a'), ('/abs/evil2.txt', b'b'), ('..\\..\\evil3.txt', b'c'),
                       ('C:\\x\\evil4.txt', b'd'), ('.files.json', b'[]'), ('sub/../..', b'e')])
        res, names = rx.unzip(data, dest)
        self.assertEqual(res, rx.UNZIP_OK, names)
        for n in all_files(self._tmp.name):
            self.assertTrue(n.startswith('files' + os.sep + 'u' + os.sep), n)
        self.assertFalse(os.path.exists(os.path.join(self.root, '.files.json')))

    def test_lying_sizes(self):
        """ an entry announcing 10 bytes but holding 5 MB: the counter stops it """
        payload = b'\0' * (5 * 1024 * 1024)
        data = bytearray(zbytes([('a.bin', payload)]))
        zf = zipfile.ZipFile(io.BytesIO(bytes(data)))
        info = zf.infolist()[0]
        # patch file_size in central directory and local header
        cd = data.rfind(b'PK\x01\x02')
        data[cd + 24:cd + 28] = (10).to_bytes(4, 'little')
        data[22:26] = (10).to_bytes(4, 'little')
        res, detail = rx.unzip(bytes(data), os.path.join(self.root, 'u'))
        self.assertEqual(res, rx.UNZIP_REFUSED, detail)
        self.assertEqual(all_files(self._tmp.name), [])

    def test_many_small_ratio_entries(self):
        """ 64 entries each 60 kB of zeros (under the 64 kB per-entry ratio check): total ratio must hold """
        data = zbytes([(f'z{i}.bin', b'\0' * 60000) for i in range(64)])
        res, detail = rx.unzip(data, os.path.join(self.root, 'u'))
        self.assertEqual(res, rx.UNZIP_REFUSED, f'{len(data)} packed bytes unpacked into {detail}')

    def test_aes_or_unknown_method_refused(self):
        data = bytearray(zbytes([('a.txt', b'hello')], zipfile.ZIP_STORED))
        cd = data.rfind(b'PK\x01\x02')
        data[cd + 10:cd + 12] = (99).to_bytes(2, 'little')     # AES method id
        data[8:10] = (99).to_bytes(2, 'little')
        res, _ = rx.unzip(bytes(data), os.path.join(self.root, 'u'))
        self.assertEqual(res, rx.UNZIP_REFUSED)

    def test_symlink_and_dir_entries(self):
        link = zipfile.ZipInfo('l')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        res, _ = rx.unzip(zbytes([(link, '/etc/passwd')]), os.path.join(self.root, 'u'))
        self.assertEqual(res, rx.UNZIP_REFUSED)
        setuid = zipfile.ZipInfo('s.sh')
        setuid.external_attr = (stat.S_IFREG | 0o4755) << 16
        res, names = rx.unzip(zbytes([(setuid, '#!/bin/sh\n')]), os.path.join(self.root, 'v'))
        self.assertEqual(res, rx.UNZIP_OK)
        mode = os.stat(os.path.join(self.root, 'v', names[0])).st_mode
        self.assertFalse(mode & 0o7111, oct(mode))


class TestInbox(Base):
    def test_budget_not_reset_by_sender_rotation(self):
        """ the mail's From is chosen by whoever writes the mail: rotating it must not give fresh repair budgets """
        first = self.box._budget('MD2AAA')
        while first.take():
            pass
        for i in range(1100):
            self.box._budget(f'MD{i % 9}X{i:03d}')
        self.assertFalse(self.box._budget('MD2AAA').take(), 'budget of MD2AAA was renewed')
        self.assertFalse(self.box._budget('MD3NEW').take(), 'a new sender name brings a fresh budget')

    def test_tiny_files_beyond_index(self):
        """ MAX_STORED is counted from the index only; the index keeps INDEX_MAX entries: more files than that
            must still be bounded (count or bytes on disk) """
        old = rx.INDEX_MAX, rx.FILES_PER_SENDER_DAY
        rx.INDEX_MAX, rx.FILES_PER_SENDER_DAY = 5, 1000
        try:
            for i in range(12):
                texts = sevenplus.encode(bytes([i]) * 50, f'f{i}.txt')
                self.feed(texts, tag=f'T{i}', mail=dict(sender=f'MD2X{i:02d}'))
        finally:
            rx.INDEX_MAX, rx.FILES_PER_SENDER_DAY = old
        stored = [n for n in os.listdir(self.root) if not n.startswith('.')]
        self.assertLessEqual(len(stored), 5, f'{len(stored)} files on disk, index forgets the rest')

    def test_unpacked_bytes_count_against_folder_limit(self):
        self.unzip[0] = True
        old = rx.MAX_STORED
        rx.MAX_STORED = 600 * 1024
        try:
            for i in range(3):
                z = zbytes([(f'a{i}.bin', bytes(range(256)) * 1200)])     # ~300 kB unpacked, well packed
                self.feed(sevenplus.encode(z, f'p{i}.zip'), tag=f'Z{i}', mail=dict(sender=f'MD2Z{i}'))
        finally:
            rx.MAX_STORED = old
        total = sum(os.path.getsize(os.path.join(self._tmp.name, 'files', n)) for n in all_files(self.root)
                    if not os.path.basename(n).startswith('.'))
        self.assertLessEqual(total, 600 * 1024, f'{total} bytes stored under a limit of 600 kB')

    def test_name_from_header_is_plain(self):
        for bad in ('..\\x.txt', '.files.json', 'CON.txt'):
            texts = sevenplus.encode(b'abc' * 30, bad)
            self.feed(texts, tag=bad, mail=dict(sender='MD2NAM'))
        names = os.listdir(self.root)
        self.assertNotIn('CON.txt', names)
        for n in all_files(self._tmp.name):
            self.assertTrue(n.startswith('files'), n)
        idx = rx._read_json(os.path.join(self.root, rx.INDEX_FILE), None)
        self.assertIsInstance(idx, list, 'index overwritten by a received file')
