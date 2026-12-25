import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import logging.handlers
import os
import re
import shutil
import tempfile
import time
import unittest

from cfg import logger_config as lc
from log_capture import LogCapture

lc.setup_logging('test')        # CONFIG-86: the handlers checked below (nothing when tests/__init__ did it)

# the PRP admin log module (prpAdminMod_log) filters lines with this regex: keep the full names
_PRP_ADMIN_LEVEL_RE = re.compile(r'\b(CRITICAL|ERROR|WARNING|INFO|DEBUG)\b')
_LINE_RE = re.compile(r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} (INFO|WARNING|ERROR|DEBUG|CRITICAL) +'
                      r'\[[^\]]+\] PoPT test_logging_config:\d+: hello Port 1$')


def _record(name='PoPT', level=logging.INFO, msg='x'):
    return logging.LogRecord(name, level, __file__, 1, msg, None, None)


class TestLogFormat(unittest.TestCase):
    def test_one_line_with_ms_module_and_line(self):
        with LogCapture('PoPT') as cap:
            lc.logger.info('hello %s', 'Port 1')
        line = cap.lines(lc.LOG_FORMAT)[-1]
        self.assertRegex(line, _LINE_RE)
        self.assertEqual(_PRP_ADMIN_LEVEL_RE.search(line).group(1), 'INFO')

    def test_debug_format_adds_function(self):
        with LogCapture('PoPT') as cap:
            lc.logger.debug('d')
        line = cap.lines(lc.LOG_FORMAT_DEBUG)[-1]
        self.assertIn(' test_logging_config.test_debug_format_adds_function:', line)

    def test_logger_names_unchanged(self):
        # the PRP log stream maps exactly these names (prp/prp_log_stream.LOG_SOURCES)
        from prp.prp_log_stream import LOG_SOURCES
        names = {name for _key, name in LOG_SOURCES}
        self.assertEqual(names, {'PoPT', 'BBS', 'PRP-Admin', 'NetRomTraffic', 'Logbook'})
        self.assertEqual(lc.logger.name, 'PoPT')
        self.assertEqual(lc.BBS_LOG.name, 'BBS')
        self.assertEqual(lc.PRP_ADMIN_LOG.name, 'PRP-Admin')
        self.assertEqual(lc.LOG_BOOK.name, 'Logbook')

    def test_secondary_logs_still_propagate(self):
        # needed by the PRP log stream (root handler); the main log filters them instead
        for lg in (lc.BBS_LOG, lc.PRP_ADMIN_LOG, lc.LOG_BOOK):
            self.assertTrue(lg.propagate, lg.name)
        self.assertFalse(lc.NETROM_TRAFFIC_LOG.propagate)
        # no empty netrom_traffic file per day: created on the first line only
        self.assertTrue(all(h.delay for h in lc.NETROM_TRAFFIC_LOG.handlers
                            if isinstance(h, logging.FileHandler)))


class TestMainLogFilter(unittest.TestCase):
    def setUp(self):
        self.f = lc._MainLogFilter()

    def test_logbook_not_in_main_log(self):
        self.assertFalse(self.f.filter(_record('Logbook', logging.INFO)))
        self.assertFalse(self.f.filter(_record('Logbook', logging.ERROR)))

    def test_cmd_log_not_in_main_log_but_own_file(self):
        self.assertFalse(self.f.filter(_record('CmdLog', logging.INFO)))
        self.assertTrue(lc.CMD_LOG.handlers)
        self.assertTrue(lc.CMD_LOG.handlers[0].baseFilename.endswith('.log'))
        self.assertIn('cmd', lc.LOG_PRUNE_PREFIXES)
        self.assertTrue(lc.CMD_LOG.propagate)       # filter, not propagate=False (see _MainLogFilter)

    def test_ft_log_not_in_main_log_but_own_file(self):
        # D14 (LOGS>FILETRANSFER-2): own rotating file, created on the first line only, off by default
        self.assertFalse(self.f.filter(_record('FileTransfer', logging.INFO)))
        self.assertFalse(self.f.filter(_record('FileTransfer', logging.WARNING)))
        self.assertIn('ft', lc.LOG_PRUNE_PREFIXES)
        self.assertTrue(lc.FT_LOG.propagate)
        h = lc.FT_LOG.handlers[0]
        self.assertIsInstance(h, logging.handlers.RotatingFileHandler)
        self.assertTrue(h.delay)
        self.assertEqual((h.maxBytes, h.backupCount), (5 * 1024 * 1024, 3))
        self.assertRegex(os.path.basename(h.baseFilename), r'^ft\d{6}\.log$')
        self.assertFalse(lc.getNew_logging_cfg()['ft_log'])

    def test_bbs_and_prp_admin_from_warning(self):
        for name in ('BBS', 'PRP-Admin'):
            self.assertFalse(self.f.filter(_record(name, logging.INFO)), name)
            self.assertTrue(self.f.filter(_record(name, logging.WARNING)), name)

    def test_main_and_others_pass(self):
        for name in ('PoPT', 'Routing.link', 'aprslib'):
            self.assertTrue(self.f.filter(_record(name, logging.DEBUG)), name)

    def test_filter_sits_on_main_file_handler(self):
        self.assertTrue(any(isinstance(f, lc._MainLogFilter) for f in lc.main_log_handler.filters))


class TestLogCfg(unittest.TestCase):
    def tearDown(self):
        lc.apply_logging_cfg({})

    def test_defaults(self):
        self.assertEqual(lc.getNew_logging_cfg(), {'retention_days': 30, 'max_mb': 20, 'files': 5, 'cmd_log': True,
                                                   'ft_log': False, 'dump_on': False, 'dump_min': 60})

    def test_normalize_clamps_and_repairs(self):
        cfg = lc.normalize_logging_cfg({'retention_days': 0, 'max_mb': 'x', 'files': 999, 'dump_min': 99999})
        self.assertEqual(cfg, {'retention_days': 1, 'max_mb': 20, 'files': 50, 'cmd_log': True, 'ft_log': False,
                               'dump_on': False, 'dump_min': 1440})
        self.assertFalse(lc.normalize_logging_cfg({'dump_on': 'yes'})['dump_on'])
        self.assertTrue(lc.normalize_logging_cfg({'dump_on': True})['dump_on'])
        self.assertFalse(lc.normalize_logging_cfg({'cmd_log': False})['cmd_log'])
        self.assertTrue(lc.normalize_logging_cfg({'cmd_log': 'no'})['cmd_log'])
        self.assertTrue(lc.normalize_logging_cfg({'ft_log': True})['ft_log'])
        self.assertFalse(lc.normalize_logging_cfg({'ft_log': 1})['ft_log'])
        self.assertEqual(lc.normalize_logging_cfg(None), lc.getNew_logging_cfg())

    def test_apply_sets_rotation(self):
        lc.apply_logging_cfg({'max_mb': 3, 'files': 2})
        self.assertEqual(lc.main_log_handler.maxBytes, 3 * 1024 * 1024)
        self.assertEqual(lc.main_log_handler.backupCount, 1)

    def test_popt_cfg_has_log_cfg(self):
        from cfg.popt_config import POPT_CFG
        self.assertEqual(set(POPT_CFG.get_logging_cfg()), {'retention_days', 'max_mb', 'files', 'cmd_log', 'ft_log',
                                                                'dump_on', 'dump_min'})


class TestPruneOldLogs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_logtest_')
        self.now = time.time()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _touch(self, name, age_days):
        path = os.path.join(self.dir, name)
        with open(path, 'w') as fh:
            fh.write('x\n')
        t = self.now - age_days * 86400
        os.utime(path, (t, t))
        return path

    def test_only_old_popt_logs_are_removed(self):
        old = ['popt261101-1200.log', 'popt261101-1200.log.1', 'bbs261101.log', 'log_book261101.log',
               'admin261101.log', 'netrom_traffic261101.log']
        keep_old = ['routing.log', 'security.log', 'popt_debug_X_1.zip', 'other261101.log', 'popt.log.bak']
        new = ['popt261219-1200.log', 'bbs261219.log']
        for name in old + keep_old:
            self._touch(name, 40)
        for name in new:
            self._touch(name, 2)
        deleted = lc.prune_old_logs(30, path=self.dir, now=self.now)
        self.assertEqual(sorted(deleted), sorted(old))
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(keep_old + new))

    def test_prefix_must_be_followed_by_digit(self):
        # LOGS>FILETRANSFER-3 NIT 1: 'ft' must not catch ftp_client.log, 'cmd' not cmdline.log, etc.
        old = ['ft261101.log', 'ft261101.log.2', 'cmd261101.log']
        foreign = ['ftp_client.log', 'ft.log', 'cmdline.log', 'popt_debug.log', 'bbs_old.log', 'admins261101.log']
        for name in old + foreign:
            self._touch(name, 40)
        deleted = lc.prune_old_logs(30, path=self.dir, now=self.now)
        self.assertEqual(sorted(deleted), sorted(old))
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(foreign))

    def test_open_log_file_is_kept(self):
        self._touch(os.path.basename(lc.f_name), 400)
        deleted = lc.prune_old_logs(30, path=self.dir, now=self.now)
        self.assertEqual(deleted, [])

    def test_missing_directory(self):
        self.assertEqual(lc.prune_old_logs(30, path=os.path.join(self.dir, 'nope'), now=self.now), [])


class TestLogFileEncoding(unittest.TestCase):
    """ F1: every PoPT log file is written as UTF-8 (Windows/C locale lost lines with e.g. Cyrillic) """

    def test_all_file_handlers_utf8(self):
        names = ['', 'PoPT', 'Logbook', 'BBS', 'PRP-Admin', 'CmdLog', 'NetRomTraffic']
        found = 0
        for name in names:
            for h in logging.getLogger(name).handlers:
                if isinstance(h, logging.FileHandler) and getattr(h, 'baseFilename', ''):
                    if os.path.basename(h.baseFilename).startswith(('log_book', 'bbs', 'admin', 'cmd',
                                                                    'netrom_traffic', 'popt')):
                        found += 1
                        self.assertEqual((h.encoding or '').lower().replace('-', ''), 'utf8', h.baseFilename)
        self.assertGreaterEqual(found, 3)

    def test_non_codepage_text_round_trip(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, 'bbs_test.log')
            h = logging.FileHandler(path, mode='a', encoding=lc.fileHandler_bbs.encoding)
            h.setFormatter(logging.Formatter('%(message)s'))
            h.emit(_record(msg='Тема: привет MD1ABC'))
            h.close()
            with open(path, encoding='utf-8') as f:
                self.assertEqual(f.read().strip(), 'Тема: привет MD1ABC')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
