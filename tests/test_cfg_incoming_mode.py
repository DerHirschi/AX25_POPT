import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 (KOORDINATION>CONFIG-64, SKIZZE_R43_EINGANGSMODUS 2.1, test 5 and 8): security.incoming_mode
('allow' | 'ignore' | 'reject' of all ports). An import never opens the station (rule: DEV-Security's
core.security.incoming.import_mode): a file 'allow' keeps a closed local mode (noted as kept), a file may close it,
an unknown value of the file counts as 'ignore' (fail closed). A console import with local fields (--local)
takes the file's mode, but warns about opening and closing. The section security is local only (PRP, web).
"""
import copy
import unittest
from unittest import mock

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg.schema import LOCAL_ONLY_SECTIONS
from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs


def _rule(before, after, with_old=True):
    old = {'incoming_mode': before} if with_old else {}
    new = {'incoming_mode': after}
    kept = []
    T._incoming_mode_never_opens(old, new, kept)
    return new['incoming_mode'], kept


class NeverOpens(unittest.TestCase):

    def test_file_allow_keeps_a_closed_station(self):
        self.assertEqual(_rule('ignore', 'allow'), ('ignore', ['security.incoming_mode']))
        self.assertEqual(_rule('reject', 'allow'), ('reject', ['security.incoming_mode']))

    def test_file_may_close(self):
        self.assertEqual(_rule('allow', 'reject'), ('reject', []))
        self.assertEqual(_rule('allow', 'ignore'), ('ignore', []))
        self.assertEqual(_rule('ignore', 'reject'), ('reject', []))
        self.assertEqual(_rule('reject', 'ignore'), ('ignore', []))

    def test_counter_check_open_stays_open(self):
        # an open station takes the file's 'allow' without a note; the same mode is no note either
        self.assertEqual(_rule('allow', 'allow'), ('allow', []))
        self.assertEqual(_rule('ignore', 'ignore'), ('ignore', []))

    def test_unknown_values(self):
        # unknown value of the file: 'ignore' (fail closed), noted because the file's value is not taken
        self.assertEqual(_rule('allow', 'open'), ('ignore', ['security.incoming_mode']))
        self.assertEqual(_rule('reject', 'open'), ('ignore', ['security.incoming_mode']))
        # local mode unreadable: closed (fail closed), the file cannot open it
        self.assertEqual(_rule('x', 'allow'), ('ignore', ['security.incoming_mode']))
        # local config of an older version without the key counts as 'allow'
        self.assertEqual(_rule(None, 'ignore', with_old=False), ('ignore', []))

    def test_file_without_the_key(self):
        new, kept = {'enabled': True}, []
        T._incoming_mode_never_opens({'incoming_mode': 'ignore'}, new, kept)
        self.assertEqual((new, kept), ({'enabled': True}, []))


class LocalWarnings(unittest.TestCase):

    def _texts(self, before, after):
        return [text for _kind, text in T.local_warning_kinds({'security': {'incoming_mode': before}},
                                                              {'security': {'incoming_mode': after}})
                if 'incoming_mode' in text]

    def test_opening_and_closing_warn(self):
        self.assertEqual(self._texts('ignore', 'allow'),
                         ['Incoming connections opened on all ports: security.incoming_mode ignore -> allow'])
        self.assertEqual(self._texts('allow', 'reject'),
                         ['Incoming connections closed on all ports: security.incoming_mode allow -> reject'])
        kinds = T.local_warning_kinds({'security': {'incoming_mode': 'ignore'}},
                                      {'security': {'incoming_mode': 'allow'}})
        self.assertIn(T.WARN_PROTECTION, [kind for kind, text in kinds if 'incoming_mode' in text])

    def test_ignore_reject_is_a_change(self):
        self.assertEqual(self._texts('ignore', 'reject'),
                         ['Incoming connections changed on all ports: security.incoming_mode ignore -> reject'])

    def test_counter_check_no_change_no_warning(self):
        self.assertEqual(self._texts('allow', 'allow'), [])
        self.assertEqual(self._texts('reject', 'reject'), [])


class BuildSection(TmpDataDirMixin, unittest.TestCase):

    def _import(self, local_mode, file_mode, local=False):
        cfg = Main_CFG()
        cfg._config['security']['incoming_mode'] = local_mode
        payload = {'security': dict(copy.deepcopy(cfg._config['security']), incoming_mode=file_mode)}
        kept = []
        _old, new = T._new_section(cfg, 'security', payload, T.MODE_MERGE, [], kept=kept, local=local)
        return new['security']['incoming_mode'], kept

    def test_sketch_test_5(self):
        self.assertEqual(self._import('ignore', 'allow'), ('ignore', ['security.incoming_mode']))
        self.assertEqual(self._import('allow', 'reject'), ('reject', []))

    def test_local_import_takes_the_file(self):
        # --local: the sysop confirmed the warnings, the file's mode is taken (counter-check to test_sketch_test_5)
        self.assertEqual(self._import('ignore', 'allow', local=True), ('allow', []))

    def test_round_trip_with_the_normalizer(self):
        # the key survives DEV-Security's normalizer (export -> import), a broken stored value stays closed
        from core.security.config import normalize_security_cfg
        self.assertEqual(normalize_security_cfg({'incoming_mode': 'reject'})['incoming_mode'], 'reject')
        self.assertEqual(normalize_security_cfg({'incoming_mode': 'open'})['incoming_mode'], 'ignore')
        self.assertEqual(normalize_security_cfg({})['incoming_mode'], 'allow')

    def test_local_only(self):
        # sketch test 8: PRP remote admin and the web cannot set any key of the section
        self.assertIn('security', LOCAL_ONLY_SECTIONS)


class ReloadTheRunningSystem(unittest.TestCase):
    """ SECURITY>CONFIG-32 SOLL 1 / -34 MUSS: a changed section security goes to the running security system through
    reload_stored_cfg (reads the stored copy, never writes back); set_incoming_mode is never called (it would write
    the engine's old copy over the import) """

    def setUp(self):
        from cfg import log_helpers
        log_helpers._THROTTLE.reset(('cfg_import_sec', 'reload'))
        self.addCleanup(log_helpers._THROTTLE.reset, ('cfg_import_sec', 'reload'))

    @staticmethod
    def _planned(before, after, **extra):
        return [('security', {'security': dict({'incoming_mode': before}, **extra)},
                 {'security': {'incoming_mode': after}})]

    def _reload(self, planned, errors=()):
        sec = mock.Mock()
        sec.reload_stored_cfg.return_value = list(errors)
        with mock.patch('core.security.get_security', return_value=sec):
            T._reload_security('CONSOLE MD1ABC', planned)
        return sec

    def test_changed_section_is_reloaded(self):
        with assert_no_logs(self, T.logger):
            sec = self._reload(self._planned('allow', 'reject'))
        sec.reload_stored_cfg.assert_called_once_with(who='CONSOLE MD1ABC')
        sec.set_incoming_mode.assert_not_called()

    def test_other_security_key_reloads_too(self):
        # the whole import counts at once, not only the mode
        sec = self._reload(self._planned('allow', 'allow', ban_base_min=5))
        sec.reload_stored_cfg.assert_called_once()

    def test_counter_check_no_change_no_call(self):
        sec = self._reload(self._planned('ignore', 'ignore'))
        sec.reload_stored_cfg.assert_not_called()
        sec = self._reload([('ports', {}, {'port_cfgs': {}})])
        sec.reload_stored_cfg.assert_not_called()

    def test_errors_are_logged_the_import_stands(self):
        with self.assertLogs(T.logger, 'WARNING') as logs:
            self._reload(self._planned('allow', 'ignore'), errors=[('security', 'security system not running')])
        self.assertIn('effective after a restart', '\n'.join(logs.output))
        # an older security system without reload_stored_cfg: logged, nothing written back
        self.setUp()
        sec = mock.Mock(spec=['set_incoming_mode'])
        with mock.patch('core.security.get_security', return_value=sec), self.assertLogs(T.logger, 'WARNING'):
            T._reload_security('GUI', self._planned('allow', 'ignore'))
        sec.set_incoming_mode.assert_not_called()

    def test_apply_import_calls_it(self):
        with mock.patch.object(T, '_reload_security') as reload, mock.patch.object(T, '_report_import'), \
                mock.patch.object(T, '_probe_writes'), mock.patch.object(T, '_write_section'), \
                mock.patch.object(T, '_new_section', return_value=({}, {})), \
                mock.patch.object(T, '_planned_port_ids', return_value=()), \
                mock.patch.object(T, '_ext_process_review', return_value=[]):
            T.apply_import(mock.Mock(), {'sections': {'security': {}}}, backup=False, who='GUI')
        reload.assert_called_once()
        self.assertEqual(reload.call_args[0][0], 'GUI')


if __name__ == '__main__':
    unittest.main()
