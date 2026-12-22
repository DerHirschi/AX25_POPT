import cli  # noqa: F401  (import order: avoids circular imports)
"""PoPT.py --status-report [--month YYYY-MM] (PRIO 54 B3, round 40): the monthly report on stdout, nothing
sent or stored. Unit tests on core/console_notify.run_status_report with a stand-in config and journal, and
one run of PoPT.py in an empty data folder (no Tk). Calls MD..., no addresses."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import patch

from cfg.notify_cfg import normalize_report_cfg
from core import console_notify as cn
from core.notify import status_report as sr

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = time.mktime(datetime(2026, 12, 15, 12, 0).timetuple())


class _Cfg:
    def __init__(self, report=None):
        self._report = report

    def get_notify_cfg(self):
        return {'status_report': self._report}


class _Journal:
    """ uptime() as the real journal answers it; records whether anything wrote """
    def __init__(self):
        self.calls = []

    def uptime(self, start, end, now=None):
        self.calls.append((start, end))
        return {'pct': 99.5, 'down_s': 3600, 'complete': True, 'since': None}


class TestParseMonth(unittest.TestCase):
    def test_valid_and_invalid(self):
        self.assertEqual(cn.parse_month('2026-11'), (2026, 11))
        self.assertEqual(cn.parse_month(' 2026-1 '), (2026, 1))
        for bad in ('2026-13', '2026-0', '26-11', '2026/11', 'x', '', None, '1999-12'):
            self.assertIsNone(cn.parse_month(bad), bad)


class TestRunStatusReport(unittest.TestCase):
    def run_report(self, month=None, report=None, journal=None):
        out, err = [], []
        with patch('core.notify.status_report.report_lang', return_value='EN'), \
                patch('core.notify.station_call', return_value='MD1ABC'):
            rc = cn.run_status_report(_Cfg(report), month, out=out.append, err=err.append, now=NOW,
                                      journal=journal or _Journal())
        return rc, '\n'.join(out), '\n'.join(err)

    def test_previous_month_by_default(self):
        journal = _Journal()
        rc, out, err = self.run_report(journal=journal)
        self.assertEqual(rc, cn.EXIT_OK)
        self.assertIn('2026-11', out.splitlines()[0])
        self.assertIn('MD1ABC', out.splitlines()[0])
        self.assertEqual(journal.calls, [sr.month_range(2026, 11)])
        self.assertIn('Nothing was sent', err)

    def test_given_month(self):
        rc, out, _err = self.run_report('2026-10')
        self.assertEqual(rc, cn.EXIT_OK)
        self.assertIn('2026-10', out.splitlines()[0])

    def test_bad_or_future_month(self):
        for month in ('2026-13', 'Nov', '2027-01'):
            rc, out, err = self.run_report(month)
            self.assertEqual(rc, cn.EXIT_USAGE, month)
            self.assertEqual(out, '')
            self.assertIn('--month', err)

    def test_note_from_config_and_no_machine_block(self):
        report = dict(normalize_report_cfg(None), note='Port 1 im Dezember aus')
        rc, out, _err = self.run_report(report=report)
        self.assertEqual(rc, cn.EXIT_OK)
        self.assertIn('Port 1 im Dezember aus', out)
        self.assertNotIn('BEGIN POPT-STATUS', out)
        self.assertTrue(all(len(line) <= sr.LINE_MAX for line in out.splitlines()))
        self.assertTrue(all(0x20 <= ord(ch) <= 0x7E for ch in out.replace('\n', '')))

    def test_without_core_sections_say_no_data(self):
        _rc, out, _err = self.run_report()
        self.assertIn('no data', out)
        self.assertNotIn('BBS                   off', out)     # PoPT is stopped: no 'state now' at all

    def test_unreadable_config_uses_defaults(self):
        class Broken:
            def get_notify_cfg(self):
                raise ValueError('broken')
        out, err = [], []
        with patch('core.notify.status_report.report_lang', return_value='EN'):
            rc = cn.run_status_report(Broken(), None, out=out.append, err=err.append, now=NOW, journal=_Journal())
        self.assertEqual(rc, cn.EXIT_OK)
        self.assertTrue(out)

    def test_sends_nothing(self):
        with patch('core.notify.status_report.StatusReportJob.run') as run, \
                patch('core.notify.bbs_mail.PrMailTarget.send', create=True) as send:
            rc, _out, _err = self.run_report()
        self.assertEqual(rc, cn.EXIT_OK)
        run.assert_not_called()
        send.assert_not_called()


class TestPoPTArgs(unittest.TestCase):
    def test_parse_and_console_tool(self):
        import PoPT
        args = PoPT.parse_args(['--status-report', '--month', '2026-11'])
        self.assertTrue(args.status_report)
        self.assertEqual(args.month, '2026-11')
        self.assertTrue(PoPT.has_console_tool(args))
        self.assertFalse(PoPT.has_console_tool(PoPT.parse_args([])))

    def test_month_without_status_report_is_an_error(self):
        import contextlib
        import io
        import PoPT
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as ctx:
            PoPT.parse_args(['--month', '2026-11'])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn('--month needs --status-report', err.getvalue())

    def test_dispatch(self):
        import PoPT
        args = PoPT.parse_args(['--status-report', '--month', '2026-10'])
        with patch('core.console_notify.run_status_report', return_value=0) as run:
            self.assertEqual(PoPT.run_console_tools(args), 0)
        self.assertEqual(run.call_args.args[1], '2026-10')


BLOCKER = r'''
import sys
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
import PoPT
sys.exit(PoPT.main(sys.argv[1:]))
'''


class TestPoPTRun(unittest.TestCase):
    """ PoPT.py in an empty data folder (a copy of nothing: init_dir_struct makes one) """
    def test_runs_without_tk_and_writes_no_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='CRITICAL')
            env.pop('DISPLAY', None)
            env.pop('POPT_NOGUI', None)
            res = subprocess.run([sys.executable, '-c', BLOCKER, '--status-report', '--month', '2026-01'],
                                 cwd=tmp, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(res.returncode, 0, res.stderr[-2000:])
            self.assertIn('2026-01', res.stdout)
            self.assertIn('Nothing was sent', res.stderr)
            names = [n for _d, _s, files in os.walk(tmp) for n in files]
            self.assertNotIn('notify_uptime.json', names)       # the journal is only read


if __name__ == '__main__':
    unittest.main()
