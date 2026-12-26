"""PRIO 88 stage 1: a file as 7PLUS mails (bbs/bbs_attach.py, BbsCenterWrite.send_7plus).

Spec: doc/protokolle/bbs_forward.md 3.9. Checks: the parts decode back to the file, subject scheme and limits,
nothing stored on a bad request, part 1 checks the route (flag DL, nothing else), a later failure reports the parts
that went, other types than P/B refused (bulletins: R69), strings in all languages. ZIP before coding (KOORDINATION>BBS-92): only
when smaller, never for packed formats, several files in one ZIP with plain names, encrypted ZIPs refused.
"""
import io
import os
import random
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock, patch

from bbs import bbs_attach as attach
from bbs.bbs_center_write import BbsCenterWrite
from fnc import sevenplus

DATA = bytes((i * 7 + 3) % 256 for i in range(20000))       # 3 parts of 8556 bytes
TEXT = b'2026-12-24 MD2XYZ 145.250 FM QSO ok\r\n' * 400       # packs well
NOISE = random.Random(88).getrandbits(8 * 5000).to_bytes(5000, 'big')     # does not pack (Python 3.8: no randbytes)


def zip_of(*entries, encrypted=False):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    raw = bytearray(out.getvalue())
    if encrypted:                                   # set bit 0 of the flags in the local and central header
        for sig, off in ((b'PK\x03\x04', 6), (b'PK\x01\x02', 8)):
            pos = raw.find(sig)
            raw[pos + off] |= 1
    return bytes(raw)


def unzip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {i.filename: zf.read(i) for i in zf.infolist()}


def fake_bbs(queued=None):
    """ queued: list of results of add_local_msg_to_fwd_by_id per call (default: all True) """
    bbs = MagicMock()
    bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': '#BLN.DEU.EU'}
    mids = iter(range(100, 200))
    bbs.new_msg.side_effect = lambda struc: next(mids)
    results = list(queued) if queued is not None else None
    bbs.add_local_msg_to_fwd_by_id.side_effect = (lambda *a: results.pop(0)) if results is not None \
        else (lambda *a: True)
    return bbs


def center(bbs):
    return BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC'])


ROW = dict(from_call='MD1ABC', to_call='MD2XYZ', to_bbs='MD2BBS.#HH.DEU.EU', typ='P')


class TestPlan(unittest.TestCase):

    def test_parts_decode_back_to_the_file(self):
        parts = attach.plan(DATA, 'logbook.adi', when=0)
        self.assertEqual(len(parts), 3)
        found = sevenplus.decode_mails([body for _subject, body in parts])
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].complete)
        self.assertEqual(found[0].data, DATA)
        self.assertEqual(found[0].name, 'logbook.adi')

    def test_subject_scheme(self):
        parts = attach.plan(DATA, 'logbook.adi', prefix='Log  Dezember')
        self.assertEqual([s for s, _b in parts], ['Log Dezember logbook.adi 01/03 7+',
                                                  'Log Dezember logbook.adi 02/03 7+',
                                                  'Log Dezember logbook.adi 03/03 7+'])
        self.assertEqual(attach.subject('a.bin', 7, 120), 'a.bin 007/120 7+')

    def test_subject_at_most_80_characters_and_plain_name(self):
        title = attach.subject('../../etc/' + 'x' * 100 + '.zip', 1, 2, prefix='p' * 60)
        self.assertLessEqual(len(title), attach.SUBJECT_MAX)
        self.assertTrue(title.endswith(' 01/02 7+'))
        self.assertNotIn('/', title.replace('01/02', ''))

    def test_empty_and_too_big_raise_before_encoding(self):
        with self.assertRaises(attach.AttachError) as ctx:
            attach.plan(b'', 'a.bin')
        self.assertEqual(ctx.exception.args[0], attach.EMPTY)
        with self.assertRaises(attach.AttachError) as ctx:
            attach.plan(b'x' * 101, 'a.bin', max_size=100)
        self.assertEqual(ctx.exception.args[0], attach.TOO_BIG)

    def test_dos_time_packs_date_high(self):
        stamp = attach.dos_time(0)
        self.assertGreaterEqual(stamp >> 25, 0)                 # 1980 or later
        self.assertIn((stamp >> 21) & 0x0F, range(1, 13))       # month


class TestPack(unittest.TestCase):

    def test_one_file_packed_when_smaller(self):
        name, data = attach.pack([('qso.log', TEXT)], when=0)
        self.assertEqual(name, 'qso.zip')
        self.assertLess(len(data), len(TEXT))
        self.assertEqual(unzip(data), {'qso.log': TEXT})

    def test_one_file_kept_when_not_smaller_packed_or_off(self):
        self.assertEqual(attach.pack([('noise.bin', NOISE)]), ('noise.bin', NOISE))
        self.assertEqual(attach.pack([('photo.JPG', TEXT)]), ('photo.JPG', TEXT))
        self.assertEqual(attach.pack([('qso.log', TEXT)], use_zip=False), ('qso.log', TEXT))
        archive = zip_of(('a.txt', TEXT))
        self.assertEqual(attach.pack([('old.zip', archive)]), ('old.zip', archive))

    def test_several_files_one_zip_with_plain_unique_names(self):
        name, data = attach.pack([('../etc/qso.log', TEXT), ('C:\\x\\qso.log', b'two'), ('pic.png', NOISE)],
                                 use_zip=False)
        self.assertEqual(name, 'qso.zip')
        self.assertEqual(unzip(data), {'qso.log': TEXT, 'qso_2.log': b'two', 'pic.png': NOISE})
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertTrue(all(i.flag_bits & 1 == 0 and (i.external_attr >> 16) == 0o644 for i in zf.infolist()))

    def test_encrypted_or_damaged_zip_refused(self):
        for data in (zip_of(('a.txt', TEXT), encrypted=True), b'PK\x03\x04 broken'):
            with self.assertRaises(attach.AttachError) as ctx:
                attach.pack([('x.zip', data)])
            self.assertEqual(ctx.exception.args[0], attach.ENCRYPTED)

    def test_limits(self):
        for files, want in (([], attach.NO_FILE), ([('a', b'x')] * (attach.MAX_FILES + 1), attach.TOO_MANY),
                            ([('a', b'')], attach.EMPTY), ([('a', b''), ('b', b'')], attach.EMPTY)):
            with self.assertRaises(attach.AttachError) as ctx:
                attach.pack(files)
            self.assertEqual(ctx.exception.args[0], want, files)
        with patch.object(attach, 'MAX_INPUT', 10), self.assertRaises(attach.AttachError) as ctx:
            attach.pack([('a', b'x' * 6), ('b', b'y' * 5)])
        self.assertEqual(ctx.exception.args[0], attach.TOO_BIG)


class TestReadFile(unittest.TestCase):

    def test_regular_file_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'my file.txt')
            with open(path, 'wb') as fh:
                fh.write(b'abc')
            self.assertEqual(attach.read_file(path), ('my_file.txt', b'abc'))
            with self.assertRaises(attach.AttachError) as ctx:
                attach.read_file(path, max_size=2)
            self.assertEqual(ctx.exception.args[0], attach.TOO_BIG)
            for bad in (tmp, os.path.join(tmp, 'missing.bin'), None):
                with self.assertRaises(attach.AttachError) as ctx:
                    attach.read_file(bad)
                self.assertEqual(ctx.exception.args[0], attach.NO_FILE)


class TestQueue(unittest.TestCase):
    BASE = dict(sender='MD1ABC', receiver='MD2XYZ', recipient_bbs='MD2BBS', message_type='P')

    def test_all_parts_queued(self):
        bbs = fake_bbs()
        key, mids = attach.queue(bbs, dict(self.BASE), attach.plan(DATA, 'a.bin'))
        self.assertEqual((key, mids), (attach.OK, [100, 101, 102]))
        stored = [c.args[0] for c in bbs.new_msg.call_args_list]
        self.assertEqual([s['subject'] for s in stored], ['a.bin 01/03 7+', 'a.bin 02/03 7+', 'a.bin 03/03 7+'])
        self.assertTrue(all(s['message_type'] == 'P' and s['msg'].startswith(b' go_7+.') for s in stored))
        bbs.add_local_msg_to_fwd_by_id.assert_called_with(102)

    def test_home_bbs_is_passed(self):
        bbs = fake_bbs()
        attach.queue(bbs, dict(self.BASE), attach.plan(b'abc', 'a.bin'), home_bbs='MD5BBS')
        bbs.add_local_msg_to_fwd_by_id.assert_called_once_with(100, 'MD5BBS')

    def test_no_route_on_part_one_stores_nothing_else(self):
        bbs = fake_bbs(queued=[False])
        key, mids = attach.queue(bbs, dict(self.BASE), attach.plan(DATA, 'a.bin'))
        self.assertEqual((key, mids), (attach.NO_ROUTE, []))
        self.assertEqual(bbs.new_msg.call_count, 1)
        bbs.get_db.return_value.bbs_set_out_flag_by_MID.assert_called_once_with(100, 'DL')

    def test_later_failure_reports_the_parts_that_went(self):
        bbs = fake_bbs(queued=[True, False])
        key, mids = attach.queue(bbs, dict(self.BASE), attach.plan(DATA, 'a.bin'))
        self.assertEqual((key, mids), (attach.PARTIAL, [100]))
        self.assertEqual(bbs.new_msg.call_count, 2)
        bbs.get_db.return_value.bbs_set_out_flag_by_MID.assert_called_once_with(101, 'DL')

    def test_other_type_refused(self):
        bbs = fake_bbs()             # R69: P and B go (tests/test_bbs_attach_bulletin_r69.py), NTS 'T' not
        key, mids = attach.queue(bbs, dict(self.BASE, message_type='T'), attach.plan(b'abc', 'a.bin'))
        self.assertEqual((key, mids), (attach.BULLETIN, []))
        bbs.new_msg.assert_not_called()


class TestFacade(unittest.TestCase):

    def test_send_data(self):
        bbs = fake_bbs()
        key, mids = center(bbs).send_7plus(dict(ROW, name='a.bin', data=DATA, home_bbs='AUTO', zip=False))
        self.assertEqual((key, mids), (attach.OK, [100, 101, 102]))
        struc = bbs.new_msg.call_args_list[0].args[0]
        self.assertEqual((struc['sender'], struc['sender_bbs'], struc['receiver'], struc['recipient_bbs']),
                         ('MD1ABC', 'MD1BBS.#BLN.DEU.EU', 'MD2XYZ', 'MD2BBS.#HH.DEU.EU'))
        bbs.add_local_msg_to_fwd_by_id.assert_called_with(102)

    def test_bad_requests_store_nothing(self):
        for row, want in ((dict(ROW, from_call='MD9OTH', name='a', data=b'x'), attach.FAILED),
                          (dict(ROW, typ='T', name='a', data=b'x'), attach.FAILED),     # unknown type
                          (dict(ROW, name='a', data='text'), attach.NO_FILE),
                          (dict(ROW, name='a', data=b''), attach.EMPTY),
                          (dict(ROW, path='/nonexistent/x.bin'), attach.NO_FILE)):
            bbs = fake_bbs()
            self.assertEqual(center(bbs).send_7plus(row), (want, []), row)
            bbs.new_msg.assert_not_called()

    def test_zip_on_by_default_and_off(self):
        bbs = fake_bbs()
        key, mids = center(bbs).send_7plus(dict(ROW, files=[('qso.log', TEXT)]))
        self.assertEqual((key, len(mids)), (attach.OK, 1))
        self.assertEqual(bbs.new_msg.call_args.args[0]['subject'], 'qso.zip 01/01 7+')
        bbs = fake_bbs()
        center(bbs).send_7plus(dict(ROW, files=[('qso.log', TEXT)], zip=False))
        self.assertEqual(bbs.new_msg.call_args_list[0].args[0]['subject'], 'qso.log 01/02 7+')

    def test_several_paths_and_result_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, data in (('a.log', TEXT), ('b.log', b'second')):
                paths.append(os.path.join(tmp, name))
                with open(paths[-1], 'wb') as fh:
                    fh.write(data)
            bbs = fake_bbs()
            self.assertEqual(center(bbs).send_7plus(dict(ROW, paths=paths))[0], attach.OK)
            body = bbs.new_msg.call_args.args[0]['msg']
            found = sevenplus.decode_mails([body])[0]
            self.assertEqual(unzip(found.data), {'a.log': TEXT, 'b.log': b'second'})
            big = os.path.join(tmp, 'big.bin')
            with open(big, 'wb') as fh:
                fh.write(random.Random(1).getrandbits(8 * (attach.MAX_FILE + 10)).to_bytes(attach.MAX_FILE + 10,
                                                                                            'big'))
            bbs = fake_bbs()
            self.assertEqual(center(bbs).send_7plus(dict(ROW, path=big)), (attach.TOO_BIG, []))
            bbs.new_msg.assert_not_called()

    def test_too_big_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'big.bin')
            with open(path, 'wb') as fh:
                fh.truncate(attach.MAX_INPUT + 1)
            bbs = fake_bbs()
            self.assertEqual(center(bbs).send_7plus(dict(ROW, path=path)), (attach.TOO_BIG, []))
            bbs.new_msg.assert_not_called()

    def test_error_in_the_bbs_is_a_key(self):
        bbs = fake_bbs()
        bbs.new_msg.side_effect = RuntimeError('db')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(center(bbs).send_7plus(dict(ROW, name='a', data=b'x')), (attach.FAILED, []))


class TestStrings(unittest.TestCase):

    def test_every_result_key_in_all_languages(self):
        from cfg import string_tab_bbs as tab
        for key in attach.RESULT_KEYS + ('bbs_lbl_7p_zip', 'bbs_tip_7p_zip'):
            self.assertEqual(len(tab._DE_EN[key]), 2, key)
            self.assertEqual(len(tab._TR_BBS[key]), 9, key)
            self.assertTrue(all(tab._TR_BBS[key]), key)


if __name__ == '__main__':
    unittest.main()
