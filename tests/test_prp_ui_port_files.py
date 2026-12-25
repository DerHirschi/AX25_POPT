"""
R56 step 2a (KOORDINATION>PRP-58 point 3): prp.file_save - the core writes a file the PRP admin window downloads,
with the rules of cfg.export (absolute path, never into the data folder, no silent overwrite, 0600), and checks
every part itself (offset, CRC, source unchanged). Real PRPremote pair (tests/test_prp_ui_port._Step1); the parts
are finished admin jobs whose answer the test sets. Calls MD<n>xxx.
"""
import base64
import json
import os
import shutil
import stat
import tempfile
import unittest
import zlib

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import prp.prp_ui_port_files as F
from core.ui_port import COMMANDS
from core.ui_port.jobs import JobFailed
from prp.prp_admin.prpAdmin_client import get_admin_client
from prp.prp_admin.prpAdmin_v2 import RAW_KEY
from tests.test_prp_admin_station_list import _connect_idents, _setup
from tests.test_prp_ui_port import NODE, SYSOP, _Step1, _core
from ui_port_area_check import AreaContract

DATA = bytes(range(256)) * 20           # 5120 bytes
META = {'call': 'MD2BBS', 'path': 'blob.bin', 'size': len(DATA), 'mtime': 123}


def _crc(raw):
    return format(zlib.crc32(raw) & 0xFFFFFFFF, '08x')


class TestPrpUiPortFilesContract(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_ui_port_files'
    AREA = 'prp'
    SAMPLE_ARGS = {'ch_id': 1, 'uid': 'MD1ABC-uid', 'path': '/nonexistent/blob.bin', 'op': 'keep'}

    def make_core(self):
        a, b = _setup(SYSOP, NODE)
        _connect_idents(a, b, SYSOP, NODE)
        return _core(a, b)


class _Files(_Step1):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix='popt_file_save_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(F._SAVES.clear)
        self.target = os.path.join(self.tmp, 'blob.bin')
        self.uid = str(self.a.prp.uid)
        self.n = 0

    def save(self, op, **args):
        args.setdefault('path', self.target)
        args.setdefault('ch_id', 1)
        args.setdefault('uid', self.uid)
        for k, v in (('overwrite', False), ('meta', {}), ('resume', False), ('token', '')):
            args.setdefault(k, v)
        return F._file_save(self.core, op=op, **args)

    def part(self, result):
        """ a finished FILE_CHUNK_REQ job with this answer -> its token """
        self.n += 1
        client = get_admin_client(self.a.prp)
        job = client.request('PING', {}, label='part')        # fails at once (no handshake): a final job
        job.facade_token, job.sub_op, job.state = f'f{self.n}', 'FILE_CHUNK_REQ', 'done'
        job.result = dict(result, status='ok')
        self.last_job = job
        return job.facade_token

    def range_part(self, off, length, **over):
        raw = DATA[off:off + length]
        return self.part(dict({RAW_KEY: raw, 'off': off, 'crc32': _crc(raw), 'size': META['size'],
                               'mtime': META['mtime'], 'eof': off + length >= len(DATA)}, **over))


class TestFileSave(_Files):
    def test_range_download_written_0600(self):
        self.assertEqual(self.save('open', meta=META, resume=True), {'have': 0})
        part = self.target + F.PART_SUFFIX
        self.assertEqual(stat.S_IMODE(os.stat(part).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(part + '.json').st_mode), 0o600)
        have = 0
        while have < len(DATA):
            got = self.save('write', token=self.range_part(have, 2000))
            have = got['have']
        self.assertTrue(got['eof'])
        self.assertEqual(self.save('commit'), {'bytes': len(DATA)})
        with open(self.target, 'rb') as fh:
            self.assertEqual(fh.read(), DATA)
        self.assertEqual(stat.S_IMODE(os.stat(self.target).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(self.tmp)), ['blob.bin'], 'no part left')

    def test_resume_only_for_the_same_source(self):
        self.save('open', meta=META, resume=True)
        self.save('write', token=self.range_part(0, 1200))
        self.save('keep')
        self.assertEqual(self.save('open', meta=META, resume=True), {'have': 1200})
        self.save('keep')
        for other in (dict(META, mtime=124), dict(META, size=1000), dict(META, call='MD3ABC')):
            with self.subTest(other=other):
                self.assertEqual(self.save('open', meta=other, resume=True), {'have': 0})
                self.save('keep')

    def test_v1_chunks(self):
        self.save('open', meta=META)
        for idx in range(3):
            raw = DATA[idx * 2000:(idx + 1) * 2000]
            got = self.save('write', token=self.part({'chunk': idx, 'data': base64.b64encode(raw).decode(),
                                                      'crc32': _crc(raw), 'last': idx == 2}))
        self.assertEqual(got, {'have': len(DATA), 'eof': True})
        self.save('commit')
        with open(self.target, 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_bad_parts(self):
        self.save('open', meta=META, resume=True)
        cases = [(self.range_part(0, 100, crc32='00000000'), 'file_save_crc'),
                 (self.range_part(100, 100), 'file_save_crc'),                   # not at the offset
                 (self.part({'chunk': 0, 'data': '!!', 'crc32': ''}), 'file_save_crc')]
        for token, code in cases:
            with self.subTest(code=code), self.assertRaises(JobFailed) as ctx:
                self.save('write', token=token)
            self.assertTrue(str(ctx.exception).startswith(code), ctx.exception)
        with self.assertRaises(JobFailed) as ctx:
            self.save('write', token=self.range_part(0, 100, mtime=999))
        self.assertTrue(str(ctx.exception).startswith('file_save_changed'))
        self.assertEqual(os.listdir(self.tmp), [], 'changed at the source: the part is gone')
        with self.assertRaises(JobFailed):
            self.save('write', token=self.range_part(0, 100))                   # the save ended

    def test_no_data_of_other_jobs(self):
        self.save('open', meta=META, resume=True)
        token = self.range_part(0, 100)
        self.last_job.sub_op = 'GET_LOGS'
        with self.assertRaises(JobFailed) as ctx:
            self.save('write', token=token)
        self.assertTrue(str(ctx.exception).startswith('file_save_no_data'))
        with self.assertRaises(JobFailed):
            self.save('write', token='nope')

    def test_another_station_cannot_write(self):
        self.save('open', meta=META, resume=True)
        with self.assertRaises(JobFailed) as ctx:
            self.save('write', uid='MD9XXX-other', token=self.range_part(0, 100))
        self.assertTrue(str(ctx.exception).startswith('file_save_not_open'))


class TestTarget(_Files):
    def assert_refused(self, code, **args):
        with self.assertRaises(JobFailed) as ctx:
            self.save('open', meta=META, **args)
        self.assertTrue(str(ctx.exception).startswith(code), ctx.exception)

    def test_absolute_path_in_an_existing_folder(self):
        self.assert_refused('file_save_path', path='blob.bin')
        self.assert_refused('file_save_path', path=os.path.join(self.tmp, 'no', 'blob.bin'))

    def test_never_into_the_data_folder(self):
        from cfg.constant import CFG_data_path
        os.makedirs(CFG_data_path, exist_ok=True)
        self.assert_refused('file_save_data_dir', path=os.path.abspath(os.path.join(CFG_data_path, 'x.bin')))
        link = os.path.join(self.tmp, 'link')
        os.symlink(os.path.abspath(CFG_data_path), link)
        self.assert_refused('file_save_data_dir', path=os.path.join(link, 'x.bin'))
        self.assertFalse(os.path.exists(os.path.join(CFG_data_path, 'x.bin.part')))

    def test_no_silent_overwrite(self):
        with open(self.target, 'wb') as fh:
            fh.write(b'old')
        self.assert_refused('file_save_exists')
        self.assertEqual(self.save('open', meta=META, overwrite=True), {'have': 0})
        with open(self.target, 'rb') as fh:
            self.assertEqual(fh.read(), b'old', 'replaced only on commit')

    def test_links_are_not_files(self):
        other = os.path.join(self.tmp, 'other')
        with open(other, 'wb') as fh:
            fh.write(b'keep')
        os.symlink(other, self.target)
        self.assert_refused('file_save_exists', overwrite=True)
        os.remove(self.target)
        os.symlink(other, self.target + F.PART_SUFFIX)
        self.assert_refused('file_save_exists', overwrite=True)
        with open(other, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')

    def test_bad_meta_and_op(self):
        for meta in ({}, dict(META, size=-1), dict(META, mtime='x'), dict(META, call=1)):
            with self.subTest(meta=meta), self.assertRaises(ValueError):
                self.save('open', meta=meta)
        with self.assertRaises(ValueError):
            self.save('rename')

    def test_resume_reads_only_its_own_json(self):
        with open(self.target + F.PART_SUFFIX + '.json', 'w') as fh:
            json.dump(META, fh)
        with open(self.target + F.PART_SUFFIX, 'wb') as fh:
            fh.write(DATA[:700])
        self.assertEqual(self.save('open', meta=META, resume=True), {'have': 700})

    def test_role(self):
        cmd = COMMANDS['prp.file_save']
        self.assertEqual((cmd.role, cmd.local_only, cmd.slow, cmd.result), ('admin', True, True, True))


class TestSizeLimitSecurity267(_Files):
    """ SECURITY>KOORDINATION-267 M1: a wrong or hostile remote never writes more than meta.size; K2 and the
    DEV-Core hints: the part only through no link, no file replaced that came up after open """
    def assert_size(self, token):
        with self.assertRaises(JobFailed) as ctx:
            self.save('write', token=token)
        self.assertTrue(str(ctx.exception).startswith('file_save_size'), ctx.exception)
        self.assertEqual(os.listdir(self.tmp), [], 'the part is dropped')

    def test_v2_range_past_the_size(self):
        self.save('open', meta=META)
        raw = DATA * 2                                              # 10240 bytes for size 5120
        self.assert_size(self.part({RAW_KEY: raw, 'off': 0, 'crc32': _crc(raw), 'size': META['size'],
                                    'mtime': META['mtime'], 'eof': False}))
        with self.assertRaises(JobFailed):
            self.save('write', token=self.range_part(0, 100))       # the save ended

    def test_v1_chunks_past_the_size(self):
        self.save('open', meta=META)
        for idx in range(2):
            raw = DATA[:2000]
            self.save('write', token=self.part({'chunk': idx, 'data': base64.b64encode(raw).decode(),
                                                'crc32': _crc(raw), 'last': False}))
        raw = DATA[:2000]                                           # 6000 > 5120, 'last' never came
        self.assert_size(self.part({'chunk': 2, 'data': base64.b64encode(raw).decode(), 'crc32': _crc(raw),
                                    'last': False}))

    def test_end_before_the_size(self):
        self.save('open', meta=META)
        self.assert_size(self.range_part(0, 1000, eof=True))
        self.save('open', meta=META)
        raw = DATA[:1000]
        self.assert_size(self.part({'chunk': 0, 'data': base64.b64encode(raw).decode(), 'crc32': _crc(raw),
                                    'last': True}))

    def test_exactly_the_size_ends_it(self):
        self.save('open', meta=META)
        got = self.save('write', token=self.range_part(0, len(DATA), eof=False))
        self.assertEqual(got, {'have': len(DATA), 'eof': True}, 'all of meta.size is the end')

    def test_commit_only_complete(self):
        self.save('open', meta=META)
        self.save('write', token=self.range_part(0, 1000))
        with self.assertRaises(JobFailed) as ctx:
            self.save('commit')
        self.assertTrue(str(ctx.exception).startswith('file_save_size'), ctx.exception)
        self.assertFalse(os.path.exists(self.target))

    def test_too_big_or_no_room(self):
        from unittest import mock
        with self.assertRaises(JobFailed) as ctx:
            self.save('open', meta=dict(META, size=F.FILE_MAX + 1))
        self.assertTrue(str(ctx.exception).startswith('file_save_size'), ctx.exception)
        usage = shutil.disk_usage(self.tmp)
        with mock.patch.object(F.shutil, 'disk_usage', return_value=usage._replace(free=F.SPACE_RESERVE + 100)), \
                self.assertRaises(JobFailed) as ctx:
            self.save('open', meta=META)
        self.assertTrue(str(ctx.exception).startswith('file_save_space'), ctx.exception)
        self.assertEqual(os.listdir(self.tmp), [], 'nothing written without room')

    def test_part_swapped_for_a_link(self):
        self.save('open', meta=META)
        other = os.path.join(self.tmp, 'other')
        with open(other, 'wb') as fh:
            fh.write(b'keep')
        os.remove(self.target + F.PART_SUFFIX)
        os.symlink(other, self.target + F.PART_SUFFIX)
        with self.assertRaises(JobFailed) as ctx:
            self.save('write', token=self.range_part(0, 100))
        self.assertTrue(str(ctx.exception).startswith('file_save_write'), ctx.exception)
        with open(other, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')

    def test_no_replace_of_a_file_that_came_up(self):
        self.save('open', meta=META)
        self.save('write', token=self.range_part(0, len(DATA)))
        with open(self.target, 'wb') as fh:
            fh.write(b'came up')
        with self.assertRaises(JobFailed) as ctx:
            self.save('commit')
        self.assertTrue(str(ctx.exception).startswith('file_save_exists'), ctx.exception)
        with open(self.target, 'rb') as fh:
            self.assertEqual(fh.read(), b'came up')
        self.assertTrue(os.path.exists(self.target + F.PART_SUFFIX), 'the part is kept')


class TestLogsFetchR56(_Files):
    """ R56 2b: 'Logs holen' in the core - prp.logs_fetch / logs_answer / logs_stop, snapshot prp.logs_fetches """
    def setUp(self):
        super().setUp()
        F._FETCHES.clear()              # fetches of GUI tests before this one in the same process
        self.addCleanup(F._FETCHES.clear)

    def fetch(self, token='L1', folder=None, since=''):
        return F._logs_fetch(self.core, 1, self.uid, token, folder or self.tmp, since)

    def test_folder_rules(self):
        from cfg.constant import CFG_data_path
        os.makedirs(CFG_data_path, exist_ok=True)
        cases = [(os.path.join(self.tmp, 'missing'), 'logs_fetch_path'), ('relative', 'logs_fetch_path'),
                 (os.path.abspath(CFG_data_path), 'logs_fetch_data_dir')]
        for folder, code in cases:
            with self.subTest(folder=folder), self.assertRaises(JobFailed) as ctx:
                self.fetch(folder=folder)
            self.assertTrue(str(ctx.exception).startswith(code), ctx.exception)
        with self.assertRaises(ValueError):
            self.fetch(since='gestern')
        with self.assertRaises(ValueError):
            self.fetch(token='bad token')
        self.assertEqual(F._FETCHES, {})

    def test_started_row_answer_and_stop(self):
        self.fetch()
        with self.assertRaises(ValueError):
            self.fetch()                                    # token in use
        rows = F._logs_fetches(self.core)
        self.assertEqual(set(rows), {'L1'})
        row = rows['L1']
        self.assertEqual((row['ch_id'], row['uid']), (1, self.uid))
        self.assertIn(row['state'], ('listing', 'failed'))
        with self.assertRaises(JobFailed):
            F._logs_answer(self.core, 1, self.uid, 'L1', True)      # not waiting for an answer
        with self.assertRaises(JobFailed):
            F._logs_stop(self.core, 1, 'MD9XXX-other', 'L1')        # another station
        F._logs_stop(self.core, 1, self.uid, 'L1')
        self.assertFalse(F._logs_fetches(self.core)['L1']['active'])
        with self.assertRaises(JobFailed):
            F._logs_stop(self.core, 1, self.uid, 'nope')

    def test_jobs_carry_a_facade_token(self):
        self.fetch(token='L7')
        jobs = [j for j in get_admin_client(self.a.prp).get_jobs() if j.sub_op == 'GET_LOGS']
        self.assertEqual([j.facade_token for j in jobs], ['L7-1'])

    def test_running_fetches_bounded(self):
        for n in range(F.FETCHES_RUNNING_MAX):
            self.fetch(token=f'L{n}')
            F._FETCHES[f'L{n}']['fetch'].state = 'fetching'
        with self.assertRaises(JobFailed) as ctx:
            self.fetch(token='Lx')
        self.assertTrue(str(ctx.exception).startswith('logs_fetch_busy'))

    def test_roles(self):
        for name in ('prp.logs_fetch', 'prp.logs_answer', 'prp.logs_stop'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)
        from core.ui_port import QUERIES
        self.assertEqual((QUERIES['prp.logs_fetches'].role, QUERIES['prp.logs_fetches'].local_only), ('admin', True))


if __name__ == '__main__':
    unittest.main()
