import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import hashlib
import logging.handlers
import os
import tempfile
import unittest
import warnings

import cfg
from cfg import constant
from cfg.logger_config import write_log_banner
from log_capture import LogCapture

# sha256 of POPT_BANNER before the raw-string rewrite (content must not change: GUI monitor)
_OLD_BANNER_SHA256 = '992807c3080d243b5d4593feed6512618d9ab0be473f708ae999d0a4f9d4f304'


class TestBannerConstant(unittest.TestCase):
    def test_content_unchanged(self):
        self.assertEqual(hashlib.sha256(constant.POPT_BANNER.encode()).hexdigest(), _OLD_BANNER_SHA256)

    def test_gui_monitor_lines(self):
        lines = constant.POPT_BANNER.format('9.9.9').split('\r')
        self.assertEqual(lines[1:-2], list(constant.POPT_BANNER_LINES))
        self.assertEqual(lines[-2], 'Version: 9.9.9')

    def test_no_invalid_escape_warning(self):
        path = os.path.join(os.path.dirname(os.path.abspath(cfg.__file__)), 'constant.py')
        with open(path, encoding='utf-8') as f:
            src = f.read()
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            compile(src, path, 'exec')


class TestBannerInLog(unittest.TestCase):
    def test_written_to_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'popt.log')
            handler = logging.handlers.RotatingFileHandler(path, encoding='utf-8')
            try:
                with LogCapture('PoPT') as cap:
                    write_log_banner(handler)
            finally:
                handler.close()
            with open(path, encoding='utf-8') as f:
                text = f.read()
        lines = text.splitlines()
        self.assertEqual(lines[:8], list(constant.POPT_BANNER_LINES))
        self.assertEqual(lines[8], f'Version: {constant.VER}')
        # no log record: not on the console handler, not in the PRP log stream
        self.assertEqual(cap.records, [])


if __name__ == '__main__':
    unittest.main()
