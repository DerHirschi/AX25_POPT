"""
PRIO 17 P4: log download (GET_LOGS op files/fetch on the server, LogFetch on the client).

Server: only plain log files directly in the log folder, login + v2 + own right prp_log_dl, fail closed,
secret values masked, ranges of whole lines. Client: names from the remote station checked, ranges
checked, files in a new folder. Proof: the answers are LZHUF compressed (bytes before/after).
"""
import json
import logging
import os
import shutil
import tempfile
import time
import unittest
import zlib
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from prp.prp_admin.prpAdmin_handler import SUB_OP_OPS, needs_login
from prp.prp_admin.prpAdmin_logfetch import LogFetch, ST_DONE, ST_FAILED, ST_STOPPED, folder_name
from prp.prp_admin.prpAdmin_v2 import (RAW_KEY, ST_OK, encode_response, decode_body, parse_part,
                                       result_to_body)
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from prp.prp_admin.prp_admin_modules.prpAdminMod_log import (AdminLogModule, DL_RANGE_MAX, is_log_name,
                                                             parse_since, scrub_secrets)
from prp.prp_const import PRP_FNC_LOG_DL, PRP_FNC_TAB

LOG_LINE = ('2026-12-21 10:{:02d}:{:02d},123 - INFO - PoPT: Port 1 MD1ABC>MD2XYZ connected, '
            'channel {}, digi MD3QQQ, window 7, paclen 128\n')


def log_text(lines=400):
    return ''.join(LOG_LINE.format(i // 60 % 60, i % 60, i % 10) for i in range(lines)).encode('utf-8')


class _Rights:
    def __init__(self, allowed=True, exc=None):
        self.allowed, self.exc, self.calls = allowed, exc, []

    def is_function_allowed(self, call, fnc):
        self.calls.append((call, fnc))
        if self.exc is not None:
            raise self.exc
        return self.allowed


def make_module(logged_in=True, v2=True, rights=None):
    mod = object.__new__(AdminLogModule)
    mod._prp_admin_root = SimpleNamespace(remote_logged_in=logged_in, remote_key='MD1ABC', has_admin_access=True,
                                          send_nack=lambda **kw: None)
    mod._prp_root = SimpleNamespace(prp_rights=rights if rights is not None else _Rights())
    mod._uid = 'test'
    mod._v2 = v2
    mod._request_seq = 1
    mod._sub_op_id = 6
    mod._response_sent = False
    return mod


def call(mod, **req):
    res = mod.handle(json.dumps(req).encode('utf-8'))
    if isinstance(res, tuple):
        return res
    return json.loads(res.decode('utf-8')), b''


class _LogDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_logdl_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.logs = os.path.join(self.tmp, 'logs')
        os.makedirs(self.logs)
        patcher = mock.patch.object(prpAdminMod_log, 'CFG_logging_path', self.logs + '/')
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, data, mtime=None, folder=None):
        path = os.path.join(folder or self.logs, name)
        with open(path, 'wb') as fh:
            fh.write(data)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path


class TestNamesAndHelpers(unittest.TestCase):
    def test_log_names(self):
        for name in ('popt261220-1619.log', 'admin261220.log', 'popt.log.3', 'ft261221.log.1', 'log_book261220.log'):
            self.assertTrue(is_log_name(name), name)
        for name in ('../popt.log', 'sub/popt.log', '.hidden.log', 'popt_debug_MD1ABC_261221.zip', 'popt.log.1234',
                     'userdb.log', 'popt_cfg.log', 'x.key', 'security.log.txt', '', 'a\\b.log', 'popt.log\n',
                     '/etc/x.log', 'backup.log.bak'):
            self.assertFalse(is_log_name(name), repr(name))

    def test_scrub_secrets(self):
        data = (b'login MD1ABC password=geheim123 ok\n'
                b'cfg {"prp_password": "abc def", "x": 1}\n'
                b"api_key: 'k-1'; token=tok9q, Passwort=hallo\n"
                b'no secret here: port=8093 call=MD2XYZ\n')
        out, n = scrub_secrets(data)
        self.assertEqual(n, 5)
        for secret in (b'geheim123', b'abc def', b'k-1', b'tok9q', b'hallo'):
            self.assertNotIn(secret, out)
        self.assertIn(b'password=***', out)
        self.assertIn(b'no secret here: port=8093 call=MD2XYZ\n', out)

    def test_scrub_pw_as_own_word(self):
        out, n = scrub_secrets(b'PW: geheim1 sys_pw=geheim2 pw="g 3" pwr=5 mpw=x\n')
        self.assertEqual(n, 3)
        self.assertEqual(out, b'PW: *** sys_pw=*** pw=*** pwr=5 mpw=x\n')

    def test_scrub_is_not_quadratic(self):
        line = b'a-' * 8000 + b'\n'
        t0 = time.monotonic()
        out, n = scrub_secrets(line * 2)
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(n, 0)
        out, n = scrub_secrets(b'x' * 100 + b'_password=abc\n')
        self.assertEqual(n, 1)          # a long key name: the value is still masked
        self.assertNotIn(b'abc', out)

    def test_parse_since(self):
        self.assertEqual(parse_since(''), 0)
        self.assertEqual(parse_since(None), 0)
        self.assertEqual(parse_since('2026-12-21'), int(time.mktime((2026, 12, 21, 0, 0, 0, 0, 0, -1))))
        for bad in ('21.12.2026', '2026-13-01', 'x'):
            with self.assertRaises(ValueError):
                parse_since(bad)

    def test_ops_and_login(self):
        self.assertIn('files', SUB_OP_OPS[6][1])
        self.assertIn('fetch', SUB_OP_OPS[6][1])
        self.assertTrue(needs_login(6, 'files'))
        self.assertTrue(needs_login(6, 'fetch'))

    def test_own_right_listed_for_the_rights_editor(self):
        self.assertEqual(PRP_FNC_LOG_DL, 'prp_log_dl')
        self.assertIn(PRP_FNC_LOG_DL, PRP_FNC_TAB)


class TestServerGate(_LogDir):
    def setUp(self):
        super().setUp()
        self.write('popt.log', log_text(5))

    def test_without_login_refused(self):
        rights = _Rights()
        res, _ = call(make_module(logged_in=False, rights=rights), op='files')
        self.assertEqual(res, {'status': 'error', 'reason': 'login required'})
        res, _ = call(make_module(logged_in=False, rights=rights), op='fetch', f='popt.log')
        self.assertEqual(res['reason'], 'login required')
        self.assertEqual(rights.calls, [])

    def test_v1_client_refused(self):
        res, raw = call(make_module(v2=False), op='fetch', f='popt.log')
        self.assertEqual(res['status'], 'error')
        self.assertIn('v2', res['reason'])
        self.assertEqual(raw, b'')

    def test_without_right_refused(self):
        rights = _Rights(allowed=False)
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            res, raw = call(make_module(rights=rights), op='fetch', f='popt.log')
        self.assertEqual(res['status'], 'error')
        self.assertIn(PRP_FNC_LOG_DL, res['reason'])
        self.assertEqual(raw, b'')
        self.assertEqual(rights.calls, [('MD1ABC', PRP_FNC_LOG_DL)])

    def test_truthy_non_bool_is_no_grant(self):
        res, _ = call(make_module(rights=_Rights(allowed='yes')), op='files')
        self.assertEqual(res['status'], 'error')

    def test_raising_rights_check_refuses_and_logs(self):
        log_helpers._THROTTLE.reset()
        rights = _Rights(exc=RuntimeError('db gone'))
        with self.assertLogs(prpAdminMod_log.logger, logging.ERROR) as cm:
            res, raw = call(make_module(rights=rights), op='files')
        self.assertEqual(res['status'], 'error')
        self.assertEqual(raw, b'')
        text = '\n'.join(cm.output)
        self.assertIn('RuntimeError', text)
        self.assertNotIn('db gone', text)


class TestServerFiles(_LogDir):
    def test_lists_only_plain_log_files_oldest_first(self):
        self.write('popt.log', b'a\n', mtime=2000)
        self.write('popt.log.1', b'bb\n', mtime=1000)
        self.write('admin261221.log', b'c\n', mtime=3000)
        self.write('popt_debug_MD1ABC_261221-1000.zip', b'PK')
        self.write('userdb.log', b'secret')
        self.write('notes.txt', b'x')
        os.makedirs(os.path.join(self.logs, 'sub.log'))
        outside = self.write('outside.log', b'other folder\n', folder=self.tmp)
        os.symlink(outside, os.path.join(self.logs, 'link.log'))
        res, raw = call(make_module(), op='files')
        self.assertEqual(res['status'], 'ok')
        self.assertEqual([f[0] for f in res['files']], ['popt.log.1', 'popt.log', 'admin261221.log'])
        self.assertEqual(res['files'][0], ['popt.log.1', 3, 1000])
        self.assertEqual(res['bytes'], 7)
        self.assertEqual(res['range_max'], DL_RANGE_MAX)
        self.assertFalse(res['truncated'])
        self.assertEqual(raw, b'')

    def test_since(self):
        day = parse_since('2026-12-20')
        self.write('old.log', b'a\n', mtime=day - 1)
        self.write('new.log', b'b\n', mtime=day)
        res, _ = call(make_module(), op='files', since='2026-12-20')
        self.assertEqual([f[0] for f in res['files']], ['new.log'])
        res, _ = call(make_module(), op='files', since='20.12.2026')
        self.assertEqual(res['status'], 'error')

    def test_list_is_capped(self):
        for i in range(5):
            self.write(f'p{i}.log', b'x\n', mtime=1000 + i)
        with mock.patch.object(prpAdminMod_log, 'DL_FILES_MAX', 3):
            res, _ = call(make_module(), op='files')
        self.assertEqual([f[0] for f in res['files']], ['p2.log', 'p3.log', 'p4.log'])
        self.assertTrue(res['truncated'])
        self.assertEqual(res['total'], 5)


class TestServerFetch(_LogDir):
    def test_path_escapes_refused(self):
        outside = self.write('outside.log', b'x\n', folder=self.tmp)
        os.symlink(outside, os.path.join(self.logs, 'link.log'))
        self.write('popt_debug_X.zip', b'PK')
        with open(os.path.join(self.tmp, 'popt_cfg.popt'), 'wb') as fh:
            fh.write(b'cfg')
        for name in ('../outside.log', 'link.log', '../popt_cfg.popt', '/etc/passwd', 'popt_debug_X.zip',
                     'missing.log', '', None, 7):
            with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
                res, raw = call(make_module(), op='fetch', f=name)
            self.assertEqual(res['status'], 'error', name)
            self.assertEqual(raw, b'', name)

    def test_symlink_swapped_after_the_check_is_not_followed(self):
        outside = self.write('outside.log', b'secret outside\n', folder=self.tmp)
        self.write('popt.log', b'ok\n')
        real_dl_path = AdminLogModule._dl_path

        def swap(name):
            full = real_dl_path(name)
            os.remove(full)
            os.symlink(outside, full)
            return full
        with mock.patch.object(AdminLogModule, '_dl_path', side_effect=swap), \
                self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            res, raw = call(make_module(), op='fetch', f='popt.log')
        self.assertEqual(res['status'], 'error')
        self.assertEqual(raw, b'')

    def test_bad_offsets(self):
        self.write('popt.log', b'abc\n')
        for off, ln in ((-1, 10), ('0', 10), (True, 10), (0, '5')):
            res, _ = call(make_module(), op='fetch', f='popt.log', off=off, len=ln)
            self.assertEqual(res['status'], 'error', (off, ln))

    def test_offset_behind_the_end_says_rotated(self):
        self.write('popt.log', b'abc\n')
        res, text = call(make_module(), op='fetch', f='popt.log', off=99)
        self.assertEqual((res['status'], res['n'], res['next'], res['size'], res['eof'], text),
                         ('ok', 0, 99, 4, True, b''))

    def test_whole_lines_and_masking(self):
        data = log_text(1000)
        data = data[:20000] + b'login password=geheim99 ok\n' + data[20000:]
        self.write('popt.log', data)
        got, off, masked = b'', 0, 0
        while True:
            res, text = call(make_module(), op='fetch', f='popt.log', off=off, len=10 ** 9)
            self.assertEqual(res['status'], 'ok')
            self.assertEqual(res['off'], off)
            self.assertLessEqual(res['n'], DL_RANGE_MAX)
            self.assertEqual(res['crc32'], format(zlib.crc32(text) & 0xFFFFFFFF, '08x'))
            self.assertTrue(text.endswith(b'\n'))
            got += text
            masked += res['masked']
            off = res['next']
            if res['eof']:
                break
        self.assertEqual(off, len(data))
        self.assertEqual(masked, 1)
        self.assertNotIn(b'geheim99', got)
        self.assertEqual(got, data.replace(b'geheim99', b'***'))

    def test_long_line_is_cut_not_stuck(self):
        """ SECURITY>PRP-16 SOLL-1: the start of an overlong line is sent, the rest skipped, next behind it """
        self.write('popt.log', b'x' * (DL_RANGE_MAX + 100000) + b'\nnext line\n')
        res, text = call(make_module(), op='fetch', f='popt.log', off=0)
        self.assertTrue(res['cut'])
        self.assertEqual(text, b'x' * DL_RANGE_MAX)
        self.assertEqual(res['next'], DL_RANGE_MAX + 100001)
        self.assertEqual(res['n'], res['next'])
        self.assertFalse(res['eof'])
        res, text = call(make_module(), op='fetch', f='popt.log', off=res['next'])
        self.assertTrue(res['eof'])
        self.assertFalse(res['cut'])
        self.assertEqual(text, b'next line\n')

    def test_offset_inside_a_line_refused(self):
        """ SECURITY>PRP-16 MUSS-1: no offset inside a line - otherwise 'word=Geheim123' without the key """
        line = b'2026-12-21 INFO login password=Geheim123 PW: geheim9 sys_pw=geheim8 ok\n'
        data = b'first line\n' + line + b'last\n'
        self.write('popt.log', data)
        starts = {0, len(b'first line\n'), len(b'first line\n') + len(line), len(data)}
        for off in range(len(data) + 1):
            with self.subTest(off=off):
                if off in starts:
                    res, text = call(make_module(), op='fetch', f='popt.log', off=off)
                    self.assertEqual(res['status'], 'ok')
                else:
                    with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
                        res, text = call(make_module(), op='fetch', f='popt.log', off=off)
                    self.assertEqual(res, {'status': 'error', 'reason': 'off: line start'})
                for secret in (b'Geheim123', b'geheim9', b'geheim8'):
                    self.assertNotIn(secret, text)

    def test_secret_at_the_range_border_of_a_long_line(self):
        """ SECURITY>PRP-16 SOLL-1: 20 KiB line, secret across the 16 KiB border - no plain text in any range """
        line = b'a' * (DL_RANGE_MAX - 5) + b'password=Geheim123' + b'b' * 4000 + b'\n'
        self.write('popt.log', line + b'tail token=tok77\n')
        off, got = 0, []
        while True:
            res, text = call(make_module(), op='fetch', f='popt.log', off=off)
            self.assertEqual(res['status'], 'ok')
            got.append(text)
            off = res['next']
            if res['eof']:
                break
        joined = b''.join(got)
        self.assertNotIn(b'Geheim123', joined)
        self.assertNotIn(b'eheim', joined)
        self.assertNotIn(b'tok77', joined)
        self.assertEqual(got[-1], b'tail token=***\n')


class TestCompressed(unittest.TestCase):
    """ P4 proof: a fetch answer goes LZHUF compressed over the link (bytes before/after). """

    def test_range_answer_is_compressed(self):
        raw = log_text(1000)[:DL_RANGE_MAX]
        status, body = result_to_body({'status': 'ok', 'f': 'popt.log', 'off': 0, 'n': len(raw), 'next': len(raw),
                                       'size': 10 ** 6, 'mtime': 1, 'crc32': '0', 'eof': False, 'masked': 0}, raw)
        self.assertEqual(status, ST_OK)
        parts = encode_response(status, body, 256)
        wire = sum(len(p) for p in parts)
        self.assertLess(wire, len(raw) * 0.5, f'{len(raw)} -> {wire} bytes')
        # and the client gets the text back unchanged
        data, first = b'', None
        for p in parts:
            part = parse_part(p)
            first = first or part
            data += part['data']
        self.assertTrue(first['z'])
        result, _h = decode_body(first['status'], first['z'], data)
        self.assertEqual(result[RAW_KEY], raw)


# ======================================================================
# Client
# ======================================================================
class _Job:
    _n = 0

    def __init__(self, args, on_done):
        _Job._n += 1
        self.id, self.args, self.on_done = _Job._n, args, on_done
        self.state, self.result, self.error, self.rx_total = 'sent', None, '', 0

    @property
    def ok(self):
        return self.state == 'done' and (self.result or {}).get('status') == 'ok'

    @property
    def is_final(self):
        return self.state in ('done', 'error', 'cancelled')


class _FakeClient:
    """ Answers from a real AdminLogModule over encode_response (as on the link), synchronously queued. """

    def __init__(self, mod, tamper=None):
        self.mod, self.tamper, self.queue, self.sent, self.cancelled = mod, tamper, [], [], []

    def request(self, sub_op, args, label='', on_done=None, expect_bytes=None):
        assert sub_op == 'GET_LOGS'
        job = _Job(dict(args), on_done)
        self.sent.append(dict(args))
        self.queue.append(job)
        return job

    def cancel(self, job_id):
        self.cancelled.append(job_id)

    def run(self, limit=1000):
        while self.queue and limit:
            limit -= 1
            job = self.queue.pop(0)
            res = self.mod.handle(json.dumps(job.args).encode('utf-8'))
            result, raw = res if isinstance(res, tuple) else (json.loads(res.decode('utf-8')), b'')
            if self.tamper:
                result, raw = self.tamper(job.args, dict(result), raw)
            status, body = result_to_body(dict(result), raw)
            parts = encode_response(status, body, 256)
            job.rx_total = sum(len(p) + 9 for p in parts)
            data, first = b'', None
            for p in parts:
                part = parse_part(p)
                first = first or part
                data += part['data']
            job.result, _h = decode_body(first['status'], first['z'], data)
            job.state = 'done' if job.result.get('status') == 'ok' else 'error'
            job.error = '' if job.state == 'done' else job.result.get('reason', '')
            job.on_done(job)


class TestClientFetch(_LogDir):
    def setUp(self):
        super().setUp()
        self.dest = os.path.join(self.tmp, 'dest')
        os.makedirs(self.dest)

    def test_fetches_all_logs_compressed(self):
        a = log_text(900)                                   # several ranges
        b = log_text(3) + b'token=abc123\n'
        self.write('popt.log.1', a, mtime=1000)
        self.write('admin261221.log', b, mtime=2000)
        self.write('empty.log', b'', mtime=3000)
        client = _FakeClient(make_module())
        changes = []
        fetch = LogFetch(client, self.dest, 'MD1ABC-2', on_change=lambda f: changes.append(f.state)).start()
        client.run()
        self.assertEqual(fetch.state, ST_DONE, fetch.error)
        self.assertEqual(sorted(os.listdir(fetch.dir)), ['admin261221.log', 'empty.log', 'popt.log.1'])
        self.assertTrue(os.path.basename(fetch.dir).startswith('MD1ABC-2_logs_'))
        with open(os.path.join(fetch.dir, 'popt.log.1'), 'rb') as fh:
            self.assertEqual(fh.read(), a)
        with open(os.path.join(fetch.dir, 'admin261221.log'), 'rb') as fh:
            self.assertEqual(fh.read(), b.replace(b'abc123', b'***'))
        self.assertEqual(fetch.masked, 1)
        self.assertEqual(fetch.raw, len(a) + len(b))
        self.assertGreater(sum(1 for s in client.sent if s['op'] == 'fetch'), 3)
        self.assertLess(fetch.ratio, 50, f'{fetch.raw} -> {fetch.wire} bytes')
        self.assertEqual(changes[-1], ST_DONE)

    def test_confirm_no_fetches_nothing(self):
        self.write('popt.log', log_text(10))
        client = _FakeClient(make_module())
        seen = []
        fetch = LogFetch(client, self.dest, 'MD1ABC', confirm=lambda f: seen.append((len(f.files), f.total)) or False)
        fetch.start()
        client.run()
        self.assertEqual(fetch.state, ST_STOPPED)
        self.assertEqual(seen, [(1, len(log_text(10)))])
        self.assertEqual([s['op'] for s in client.sent], ['files'])
        self.assertEqual(os.listdir(self.dest), [])

    def test_since_goes_to_the_server(self):
        self.write('popt.log', b'a\n')
        client = _FakeClient(make_module())
        LogFetch(client, self.dest, 'MD1ABC', since='2026-12-20').start()
        self.assertEqual(client.sent[0], {'op': 'files', 'since': '2026-12-20'})

    def test_bad_names_from_the_remote_are_skipped(self):
        def tamper(args, result, raw):
            if args['op'] == 'files':
                result['files'] = [['../evil.log', 3, 1], ['/tmp/x.log', 3, 1], ['ok.log', 3, 1], ['ok.log', 3, 1]]
            return result, raw
        self.write('ok.log', b'ok\n')
        client = _FakeClient(make_module(), tamper)
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            fetch = LogFetch(client, self.dest, 'MD1ABC').start()
            client.run()
        self.assertEqual(fetch.state, ST_DONE)
        self.assertEqual(os.listdir(fetch.dir), ['ok.log'])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'evil.log')))

    def test_damaged_range_stops_and_leaves_no_part(self):
        def tamper(args, result, raw):
            if args['op'] == 'fetch':
                raw = raw[:-1] + b'X'
            return result, raw
        self.write('popt.log', log_text(10))
        client = _FakeClient(make_module(), tamper)
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            fetch = LogFetch(client, self.dest, 'MD1ABC').start()
            client.run()
        self.assertEqual(fetch.state, ST_FAILED)
        self.assertEqual(os.listdir(fetch.dir), [])

    def test_refused_by_the_server(self):
        client = _FakeClient(make_module(rights=_Rights(allowed=False)))
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            fetch = LogFetch(client, self.dest, 'MD1ABC').start()
            client.run()
        self.assertEqual(fetch.state, ST_FAILED)
        self.assertIn(PRP_FNC_LOG_DL, fetch.error)
        self.assertEqual(os.listdir(self.dest), [])

    def test_growing_log_stops_at_the_listed_size(self):
        path = self.write('popt.log', log_text(900))
        listed = os.path.getsize(path)
        client = _FakeClient(make_module())
        fetch = LogFetch(client, self.dest, 'MD1ABC').start()
        client.run(limit=2)                                 # list + first range
        with open(path, 'ab') as fh:
            fh.write(log_text(900))
        client.run()
        self.assertEqual(fetch.state, ST_DONE)
        self.assertGreaterEqual(fetch.raw, listed)
        self.assertLess(fetch.raw, listed + DL_RANGE_MAX)

    def test_rotated_log_keeps_what_was_read(self):
        path = self.write('popt.log', log_text(900))
        client = _FakeClient(make_module())
        fetch = LogFetch(client, self.dest, 'MD1ABC').start()
        client.run(limit=2)
        with open(path, 'wb') as fh:
            fh.write(b'new\n')
        client.run()
        self.assertEqual(fetch.state, ST_DONE)
        self.assertEqual(fetch.changed, ['popt.log'])
        self.assertTrue(os.path.exists(os.path.join(fetch.dir, 'popt.log')))

    def test_rotated_to_a_longer_file_is_changed_not_failed(self):
        path = self.write('popt.log', log_text(900))
        client = _FakeClient(make_module())
        fetch = LogFetch(client, self.dest, 'MD1ABC').start()
        client.run(limit=2)
        with open(path, 'wb') as fh:
            fh.write(b'y' * 70000)                          # offset now inside one long line
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            client.run()
        self.assertEqual(fetch.state, ST_DONE)
        self.assertEqual(fetch.changed, ['popt.log'])

    def test_cut_lines_are_counted(self):
        self.write('popt.log', b'z' * (DL_RANGE_MAX + 50) + b'\nok\n')
        client = _FakeClient(make_module())
        fetch = LogFetch(client, self.dest, 'MD1ABC').start()
        client.run()
        self.assertEqual(fetch.state, ST_DONE)
        self.assertEqual(fetch.cut_lines, 1)
        with open(os.path.join(fetch.dir, 'popt.log'), 'rb') as fh:
            self.assertEqual(fh.read(), b'z' * DL_RANGE_MAX + b'\nok\n')

    def test_stop(self):
        self.write('popt.log', log_text(900))
        client = _FakeClient(make_module())
        fetch = LogFetch(client, self.dest, 'MD1ABC').start()
        client.run(limit=2)
        fetch.stop()
        self.assertEqual(fetch.state, ST_STOPPED)
        self.assertEqual(len(client.cancelled), 1)
        self.assertEqual(os.listdir(fetch.dir), [])
        client.run()                                        # a late answer changes nothing
        self.assertEqual(fetch.state, ST_STOPPED)

    def test_existing_folder_is_not_reused(self):
        self.write('popt.log', b'a\n')
        with mock.patch('prp.prp_admin.prpAdmin_logfetch.folder_name', return_value='same'):
            os.makedirs(os.path.join(self.dest, 'same'))
            client = _FakeClient(make_module())
            with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
                fetch = LogFetch(client, self.dest, 'MD1ABC').start()
                client.run()
        self.assertEqual(fetch.state, ST_FAILED)

    def test_folder_name_is_safe(self):
        self.assertTrue(folder_name('../MD1ABC/x', 0).startswith('MD1ABCx_logs_'))
        self.assertTrue(folder_name('', 0).startswith('station_logs_'))


class TestClientFetchBoundsR56(_LogDir):
    """ R56 2b: the fetch runs in the core - the remote names the sizes, so: a cap, the free space, one range at
    most per answer (as SECURITY>KOORDINATION-267 M1 for prp.file_save); the window answers the question later """
    def setUp(self):
        super().setUp()
        self.dest = os.path.join(self.tmp, 'dest')
        os.makedirs(self.dest)

    def test_listed_too_much_refused(self):
        from prp.prp_admin import prpAdmin_logfetch as LF

        def tamper(args, result, raw):
            if args['op'] == 'files':
                result['files'] = [['popt.log', LF.TOTAL_MAX, 1], ['popt.log.1', 1, 1]]
            return result, raw
        self.write('popt.log', b'a\n')
        client = _FakeClient(make_module(), tamper)
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            fetch = LogFetch(client, self.dest, 'MD1ABC').start()
            client.run()
        self.assertEqual(fetch.state, ST_FAILED)
        self.assertEqual(os.listdir(self.dest), [], 'no folder made')

    def test_no_room_refused(self):
        from prp.prp_admin import prpAdmin_logfetch as LF
        self.write('popt.log', log_text(10))
        usage = shutil.disk_usage(self.dest)
        client = _FakeClient(make_module())
        with mock.patch.object(LF.shutil, 'disk_usage', return_value=usage._replace(free=LF.SPACE_RESERVE)), \
                self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            fetch = LogFetch(client, self.dest, 'MD1ABC').start()
            client.run()
        self.assertEqual(fetch.state, ST_FAILED)
        self.assertIn('do not fit', fetch.error)
        self.assertEqual(os.listdir(self.dest), [])

    def test_oversized_range_refused(self):
        def tamper(args, result, raw):
            if args['op'] == 'fetch':
                raw = raw * (2 * DL_RANGE_MAX // max(1, len(raw)) + 2)
                result['crc32'] = format(zlib.crc32(raw) & 0xFFFFFFFF, '08x')
            return result, raw
        self.write('popt.log', log_text(10))
        client = _FakeClient(make_module(), tamper)
        with self.assertLogs(prpAdminMod_log.logger, logging.WARNING):
            fetch = LogFetch(client, self.dest, 'MD1ABC').start()
            client.run()
        self.assertEqual(fetch.state, ST_FAILED)
        self.assertEqual(os.listdir(fetch.dir), [], 'nothing of it written')

    def test_question_answered_later_private_files(self):
        import stat
        from prp.prp_admin.prpAdmin_logfetch import ST_CONFIRM
        self.write('popt.log', log_text(10))
        client = _FakeClient(make_module())
        fetch = LogFetch(client, self.dest, 'MD1ABC', confirm=lambda f: None).start()
        client.run()
        self.assertEqual(fetch.state, ST_CONFIRM)
        self.assertTrue(fetch.active)
        self.assertEqual(os.listdir(self.dest), [], 'nothing before the answer')
        self.assertTrue(fetch.answer(True))
        self.assertFalse(fetch.answer(True), 'answered once')
        client.run()
        self.assertEqual(fetch.state, ST_DONE, fetch.error)
        self.assertEqual(stat.S_IMODE(os.stat(fetch.dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(fetch.dir, 'popt.log')).st_mode), 0o600)
        other = LogFetch(client, self.dest, 'MD1ABC', confirm=lambda f: None).start()
        client.run()
        other.answer(False)
        self.assertEqual(other.state, ST_STOPPED)


if __name__ == '__main__':
    unittest.main()
