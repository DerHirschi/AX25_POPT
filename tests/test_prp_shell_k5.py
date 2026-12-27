"""
PRIO 104 K5: audit fail-closed, notices, brake, transcript and line masking of the console (spec prp.md D.8, D.9;
SECURITY>PRP-64 SOLL 2, SECURITY>PRP-65 KANN 1-3). Tests S18, S28, S31, S32 of D.14 and the brake of D.8.
"""
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from prp.prp_shell import audit
from prp.prp_shell import server as srv
from prp.prp_shell import sig
from prp.prp_shell.brake import BLOCK_MAX_S, BLOCK_S, GLOBAL_MAX, GLOBAL_PAUSE_S, ShellBrake
from tests import test_prp_shell_k3 as k3
from tests.prp_shell_fake_sec import FakeSec

ADMIN, OWN, KEY, PW_HASH, NONCE = k3.ADMIN, k3.OWN, k3.KEY, k3.PW_HASH, k3.NONCE


class MaskTest(unittest.TestCase):
    def test_shell_password_forms(self):
        """ S31 (KANN 3) """
        for line, secret in (('mysql -pGEHEIM -e "select 1"', 'GEHEIM'),
                             ('mysqldump -u root -pGEHEIM db', 'GEHEIM'),
                             ('curl -u user:pw http://x/', ':pw'),
                             ('curl --user user:geheim2 http://x/', 'geheim2'),
                             ('wget http://user:geheim3@example.test/a', 'geheim3'),
                             ('tool --password=geheim4', 'geheim4'),
                             ('tool --password geheim5', 'geheim5'),
                             ('sshpass -p geheim6 ssh x', 'geheim6'),
                             ('export PASSWORD=geheim7', 'geheim7')):
            masked = audit.mask_line(line)
            self.assertNotIn(secret, masked, line)
            self.assertIn('***', masked, line)

    def test_plain_lines_unchanged(self):
        for line in ('ls -la /tmp', 'mysql -p', 'cd /var/log && tail -n 5 syslog', 'ps -p 1'):
            self.assertEqual(audit.mask_line(line), line)

    def test_error_masks_all(self):
        with mock.patch('prp.prp_admin.prp_admin_modules.prpAdminMod_log.scrub_secrets',
                        side_effect=RuntimeError('x')), mock.patch.object(audit, 'log_throttled') as log:
            self.assertEqual(audit.mask_line('mysql -pGEHEIM'), '***')
        self.assertTrue(log.called)


class AuditHelperTest(unittest.TestCase):
    def test_written_or_not(self):
        sec = FakeSec()
        self.assertTrue(audit.audit('shell_line', ADMIN, sec_getter=lambda: sec, line='ls'))
        self.assertEqual(sec.audits[0][0], 'shell_line')
        self.assertEqual(sec.audits[0][1], 'MD1ABC')
        self.assertEqual(sec.audits[0][3]['by'], 'prp:MD1ABC-2 (admin)')
        sec.fail_audit = True
        self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=lambda: sec, line='ls'))

    def test_unhealthy_archive_is_not_written(self):
        """ SECURITY>PRP-67 SOLL 1: disk error, dead writer ... (audit_healthy False) or an older core without it """
        sec = FakeSec()
        sec.healthy = False
        with mock.patch.object(audit, 'log_throttled') as log:
            self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=lambda: sec, line='ls'))
        self.assertTrue(log.called)
        self.assertEqual(sec.audits, [])
        old_core = FakeSec()
        old_core.audit_healthy = None
        with mock.patch.object(audit, 'log_throttled'):
            self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=lambda: old_core))
        self.assertEqual(old_core.audits, [])
        broken = FakeSec()
        broken.audit_healthy = mock.Mock(side_effect=OSError('x'))
        with mock.patch.object(audit, 'log_throttled'):
            self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=lambda: broken))

    def test_null_security_and_errors_are_not_written(self):
        from core.security.api import NullSecurity
        self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=NullSecurity))
        no_counter = FakeSec()
        no_counter._engine = object()
        self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=lambda: no_counter))
        with mock.patch.object(audit, 'log_throttled') as log:
            self.assertFalse(audit.audit('shell_line', ADMIN, sec_getter=mock.Mock(side_effect=RuntimeError('x'))))
        self.assertTrue(log.called)

    def test_notice_never_raises(self):
        with mock.patch.object(audit, 'log_throttled') as log:
            self.assertEqual(audit.notice(audit.N_OPEN, ADMIN, sec_getter=mock.Mock(side_effect=OSError('x'))), 0)
            audit.notice_done(5, sec_getter=mock.Mock(side_effect=OSError('x')))
        self.assertEqual(log.call_count, 2)


class TranscriptTest(unittest.TestCase):
    def test_folder_0700_file_0600(self):
        """ S32 (KANN 2) """
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base)
        folder = os.path.join(base, 'prp_shell')
        tr = audit.Transcript(ADMIN, folder=folder, clock=lambda: 86400 * 400)
        tr.write('<', 'zeile 1\nzeile 2')
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
        files = os.listdir(folder)
        self.assertEqual(len(files), 1)
        path = os.path.join(folder, files[0])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding='utf-8') as f:
            self.assertEqual(len(f.read().splitlines()), 2)
        os.chmod(folder, 0o755)                                 # an existing wider folder is tightened
        tr.write('<', 'x')
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)

    def test_write_error_stops_only_the_transcript(self):
        tr = audit.Transcript(ADMIN, folder='/proc/no/such/prp_shell')
        with mock.patch.object(audit, 'log_throttled') as log:
            tr.write('<', 'x')
            tr.write('<', 'y')
        self.assertTrue(tr.failed)
        self.assertEqual(log.call_count, 1)


class BrakeTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.brake = ShellBrake(clock=lambda: self.now[0])

    def test_three_in_ten_minutes_block_and_double(self):
        self.assertFalse(self.brake.refused(ADMIN))
        self.assertFalse(self.brake.refused('MD1ABC-7'))                     # base call counts
        self.assertTrue(self.brake.refused(ADMIN))
        self.assertAlmostEqual(self.brake.blocked('MD1ABC'), BLOCK_S)
        self.assertEqual(self.brake.blocked('MD9ZZZ'), 0.0)
        self.assertTrue(self.brake.refused(ADMIN))                           # while blocked: doubles
        self.assertAlmostEqual(self.brake.blocked(ADMIN), 2 * BLOCK_S)
        for _ in range(6):                                                  # 10 in all: no global pause
            self.brake.refused(ADMIN)
        self.assertLessEqual(self.brake.blocked(ADMIN), BLOCK_MAX_S)
        self.brake.lift(ADMIN)
        self.assertEqual(self.brake.blocked(ADMIN), 0.0)

    def test_window_and_time_run_out(self):
        self.brake.refused(ADMIN)
        self.brake.refused(ADMIN)
        self.now[0] += 601
        self.assertFalse(self.brake.refused(ADMIN))
        self.brake.refused(ADMIN)
        self.assertTrue(self.brake.refused(ADMIN))
        self.now[0] += BLOCK_S + 1
        self.assertEqual(self.brake.blocked(ADMIN), 0.0)

    def test_global_pause(self):
        for i in range(GLOBAL_MAX):
            self.brake.refused(f'MD{i % 9 + 1}A{chr(65 + i)}')
        self.assertEqual(self.brake.blocked('MD9ZZZ'), 0.0)
        self.assertTrue(self.brake.refused('MD8ZZZ'))
        self.assertAlmostEqual(self.brake.blocked('MD9ZZZ'), GLOBAL_PAUSE_S)
        self.assertIn('all', self.brake.state())
        self.brake.lift()
        self.assertEqual(self.brake.blocked('MD9ZZZ'), 0.0)


class _Server(k3._Base):
    def setUp(self):
        super().setUp()
        self.brake = ShellBrake()
        self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store, brake=self.brake)
        self.addCleanup(self.server.close)

    def fresh_client(self, nonce=NONCE):
        self.client = sig.ShellSigner(sig.derive_session_key(KEY, PW_HASH, nonce, ADMIN, OWN), 'client')

    def new_login(self, nonce):
        """ a new PRP login (new nonce): new session key on both sides """
        self.admin.prp_root.prp_auth.admin_sig.set_rx_key(b'k' * 32, login=(PW_HASH, nonce))
        self.fresh_client(nonce)


@unittest.skipUnless(k3.LINUX, 'needs /bin/sh')
class ServerAuditTest(_Server):
    def test_session_is_audited(self):
        self.assertEqual(self.req('open')[0]['status'], 'ok')
        self.req('line', d='echo hallo; mysql -pGEHEIM --version 2>/dev/null; true')
        self.req('close')
        acts = self.sec.actions()
        self.assertEqual(acts[0], 'shell_open')
        self.assertIn('shell_line', acts)
        self.assertIn('shell_out', acts)
        self.assertEqual(acts[-1], 'shell_end')
        line = [a for a in self.sec.audits if a[0] == 'shell_line'][0][3]['line']
        self.assertNotIn('GEHEIM', line)
        opened = self.sec.audits[0][3]
        self.assertEqual(opened['peer'], ADMIN)
        self.assertEqual(opened['by'], 'prp:MD1ABC-2 (admin)')
        self.assertEqual([a for a in self.sec.audits if a[0] == 'shell_end'][0][3]['end'], 'close')
        self.assertIn(audit.N_OPEN, self.sec.kinds())
        self.assertEqual(self.sec.done, [self.sec.kinds().index(audit.N_OPEN) + 1])

    def test_line_not_run_without_audit(self):
        """ S18: the audit cannot be written - the line does not reach the shell """
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base)
        mark = os.path.join(base, 'ran')
        self.assertEqual(self.req('open')[0]['status'], 'ok')
        self.sec.fail_audit = True
        with mock.patch.object(srv.logger, 'error') as err:
            answer = self.req('line', d=f'touch {mark}')[0]
        self.assertEqual(answer['reason'], 'audit unavailable')
        self.assertTrue(err.called)
        self.assertIn(audit.N_AUDIT, self.sec.kinds())
        self.sec.fail_audit = False
        self.req('poll')
        self.assertFalse(os.path.exists(mark))

    def test_line_refused_when_archive_unhealthy(self):
        """ SECURITY>PRP-68: audit_healthy False - no shell_line, the line is refused, notice prp_shell_audit """
        self.assertEqual(self.req('open')[0]['status'], 'ok')
        self.sec.healthy = False
        with mock.patch.object(srv.logger, 'error'), mock.patch.object(audit, 'log_throttled'):
            answer = self.req('line', d='echo nie')[0]
        self.assertEqual(answer['reason'], 'audit unavailable')
        self.assertNotIn('shell_line', self.sec.actions())
        self.assertIn(audit.N_AUDIT, self.sec.kinds())

    def test_open_not_without_audit(self):
        self.sec.fail_audit = True
        with mock.patch.object(srv.logger, 'error'):
            self.assertEqual(self.req('open')[0]['reason'], 'audit unavailable')
        self.assertIsNone(self.server.session)
        self.assertIsNone(srv.active_server())

    def test_error_after_start_ends_the_shell(self):
        with mock.patch.object(self.server, '_peer', side_effect=RuntimeError('x')), \
                mock.patch.object(srv, 'log_throttled') as log:
            self.assertEqual(self.req('open')[0]['reason'], 'audit unavailable')
        self.assertTrue(log.called)
        self.assertIsNone(self.server.session)
        self.assertIsNone(srv.active_server())

    def test_root_notice(self):
        self.cfg['admin_shell_root_ok'] = True
        with mock.patch.object(srv.host, 'is_root', return_value=True):
            self.assertEqual(self.req('open')[0]['status'], 'ok')
        self.assertIn(audit.N_ROOT, self.sec.kinds())

    def test_transcript_only_with_switch(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base)
        made = []
        real = audit.Transcript

        def transcript(call):
            made.append(real(call, folder=os.path.join(base, 'prp_shell')))
            return made[-1]
        with mock.patch.object(audit, 'Transcript', side_effect=transcript):
            self.req('open')
            self.req('close')
            self.assertEqual(made, [])
            self.cfg['admin_shell_transcript'] = True
            self.fresh_client()
            self.server = srv.ShellServer(self.admin, cfg_getter=lambda: self.cfg, store=self.store, brake=self.brake)
            self.addCleanup(self.server.close)
            self.req('open')
            self.req('line', d='echo transkript-zeile')
            self.req('close')
        self.assertEqual(len(made), 1)
        files = os.listdir(os.path.join(base, 'prp_shell'))
        with open(os.path.join(base, 'prp_shell', files[0]), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('transkript-zeile', text)


class ServerBrakeTest(_Server):
    def test_refused_opens_block_then_valid_open_refused(self):
        self.cfg['admin_shell_calls'] = ['MD9ZZZ']
        for _ in range(3):
            self.assertEqual(self.req('open')[0]['reason'], 'call not released for the shell')
        self.assertIn(audit.N_BRAKE, self.sec.kinds())
        self.cfg['admin_shell_calls'] = [ADMIN]
        left = self.brake.blocked(ADMIN)
        self.assertGreater(left, 0.0)
        self.assertEqual(self.req('open')[0]['reason'], 'refused')
        self.assertIsNone(self.server.session)
        self.assertLessEqual(self.brake.blocked(ADMIN), left)              # waiting does not lengthen it
        refused = [a for a in self.sec.audits if a[0] == 'shell_refused']
        self.assertEqual([a[3]['why'] for a in refused][-1], 'brake')
        self.brake.lift(ADMIN)
        self.assertEqual(self.req('open')[0]['status'], 'ok')

    def test_wrong_tags_on_open_count(self):
        forged = sig.ShellSigner(sig.derive_session_key(bytes(16), PW_HASH, NONCE, ADMIN, OWN), 'client')
        for _ in range(2):
            self.assertEqual(self.req('open', signer=forged)[0]['reason'], 'refused')
        self.assertEqual(self.brake.blocked(ADMIN), 0.0)
        with mock.patch.object(self.admin.prp_root.prp_auth, 'revoke_admin_login'):
            self.req('open', signer=forged)
        self.assertGreater(self.brake.blocked(ADMIN), 0.0)

    @unittest.skipUnless(k3.LINUX, 'needs /bin/sh')
    def test_wrong_tags_in_open_session_never_count(self):
        """ S28 / KANN 1: a listener ends the session with forged tags, but locks nobody out """
        forged = sig.ShellSigner(sig.derive_session_key(bytes(16), PW_HASH, NONCE, ADMIN, OWN), 'client')
        for rnd in range(4):
            self.new_login(bytes([rnd + 1]) * 16)
            self.assertEqual(self.req('open')[0]['status'], 'ok')
            for _ in range(3):
                self.req('poll', signer=forged)
            self.assertIsNone(self.server.session)                          # the session ended
            self.assertEqual(self.brake.blocked(ADMIN), 0.0)                # nobody blocked
        self.assertIn(audit.N_BAD_TAG, self.sec.kinds())

    def test_no_admin_right_counts_for_open_only(self):
        self.admin.has_admin_access = False
        self.req('poll')
        self.req('poll')
        self.req('poll')
        self.assertEqual(self.brake.blocked(ADMIN), 0.0)
        for _ in range(3):
            self.req('open')
        self.assertGreater(self.brake.blocked(ADMIN), 0.0)

    def test_not_logged_in_not_audited(self):
        self.admin.remote_logged_in = False
        for _ in range(5):
            self.req('open')
        self.assertEqual(self.sec.audits, [])
        self.assertEqual(self.brake.blocked(ADMIN), 0.0)

    def test_brake_reported_only_with_ip(self):
        self.cfg['admin_shell_calls'] = ['MD9ZZZ']
        with mock.patch('core.security.report_conn') as report, \
                mock.patch.object(self.server, '_ip', return_value=''):
            for _ in range(3):
                self.req('open')
        report.assert_not_called()
        self.brake.lift()
        with mock.patch('core.security.report_conn') as report, \
                mock.patch.object(self.server, '_ip', return_value='192.0.2.7'):
            for _ in range(3):
                self.req('open')
        report.assert_called_once()
        self.assertEqual(report.call_args[0][1:3], ('prp', 'prp_shell'))


if __name__ == '__main__':
    unittest.main()
