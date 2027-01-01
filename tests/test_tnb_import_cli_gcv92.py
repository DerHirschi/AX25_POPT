"""
GCV-92 (Blackbox R83 E18.15, KOORDINATION>CORE-300): 'python3 -m core.routing.tnb_import' gave a traceback for a
missing file (FileNotFoundError) and for the assignment '0=x' (ValueError); now one plain line and exit code 2.
"""
import contextlib
import io
import os
import tempfile
import unittest

from core.routing import tnb_import as ti


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = ti.main(argv)
    return rc, out.getvalue(), err.getvalue()


class TnbImportCli(unittest.TestCase):
    def setUp(self):
        fd, self.tnb = tempfile.mkstemp(suffix='.tnb')
        with os.fdopen(fd, 'w', encoding='latin-1') as fh:
            fh.write('MYCALL MD3TNB\\nALIAS TNB3\\n')
        self.addCleanup(os.remove, self.tnb)

    def test_missing_file_one_line(self):
        rc, out, err = _run([self.tnb + '.missing'])
        self.assertEqual(rc, 2)
        self.assertIn("cannot read '%s.missing'" % self.tnb, err)
        self.assertNotIn('Traceback', err)
        self.assertEqual(out, '')

    def test_wrong_assignment_one_line(self):
        for arg in ('0=x', '0', 'x=1', '=1', '0=1.5'):
            rc, out, err = _run([self.tnb, arg])
            self.assertEqual(rc, 2, arg)
            self.assertIn("port assignment '%s'" % arg, err, arg)
            self.assertEqual(out, '', arg)

    def test_no_arguments_usage(self):
        rc, _out, err = _run([])
        self.assertEqual(rc, 2)
        self.assertIn('usage:', err)

    def test_good_call_still_reports(self):
        """ counter-check: a readable file with good assignments gives the report as before """
        rc, out, err = _run([self.tnb, '0=1', '2=-'])
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.strip(), out)
        self.assertEqual(ti.cli_port_map(['0=1', '2=-', ' 3 = 4 ']), {0: 1, 2: None, 3: 4})


if __name__ == '__main__':
    unittest.main()
