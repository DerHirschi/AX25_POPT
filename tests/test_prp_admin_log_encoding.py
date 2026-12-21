"""
R21b SOLL (KOORDINATION>LOGS-19): the PRP admin log reader (GET_LOGS v1) reads log files as UTF-8,
whatever the locale (Windows cp1252 turned Cyrillic/umlauts into mojibake).
"""
import builtins
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from prp.prp_admin.prp_admin_modules.prpAdminMod_log import AdminLogModule


class TestAdminLogEncoding(unittest.TestCase):
    def test_get_v1_reads_utf8(self):
        tmp = tempfile.mkdtemp(prefix='popt_admlog_')
        self.addCleanup(shutil.rmtree, tmp, True)
        text = 'INFO Привет Grüße MD1ABC\n'
        with open(os.path.join(tmp, 'admin261221.log'), 'w', encoding='utf-8') as fh:
            fh.write(text)
        mod = object.__new__(AdminLogModule)
        mod._v2 = False
        real_open = builtins.open
        seen = []

        def _open(*args, **kwargs):
            seen.append(kwargs.get('encoding'))
            if 'b' not in (args[1] if len(args) > 1 else kwargs.get('mode', 'r')):
                kwargs.setdefault('encoding', 'cp1252')     # what a Windows locale would pick
            return real_open(*args, **kwargs)

        with mock.patch.object(prpAdminMod_log, 'CFG_logging_path', tmp), \
                mock.patch('builtins.open', _open):
            res = json.loads(mod._handle_get({'log': 'admin', 'lines': 5}).decode('utf-8'))
        self.assertIn('utf-8', seen)
        self.assertEqual(res['lines'], [text])


if __name__ == '__main__':
    unittest.main()
