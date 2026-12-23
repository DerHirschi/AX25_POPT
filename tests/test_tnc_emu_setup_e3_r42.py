"""KOORDINATION, gap check of the setup (DEV-TNC) E3: the port settings check the PTY link before saving.
Before, only an absolute path was asked for; an existing file or a folder without write access showed up at
the start (the transport does not replace a file). Counter checks: free path, old link, missing folders.
"""
import os
import stat
import tempfile
import unittest

from gui.settings.port_settings import tnc2emu_model as m


class TestPtyLink(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        os.chmod(self.dir, stat.S_IRWXU)
        self.tmp.cleanup()

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def errors(self, link):
        f = m.tnc2emu_form({'transport': 'pty', 'radio_port': 1, 'mycalls': ['MD1ABC']}, {1: {}})
        f['pty_link'] = link
        return m.collect(f, port_ids=(1,), own_id=5, whitelist_active=False, port_cfgs={})[1]

    def test_free_path_and_old_link(self):
        self.assertEqual(self.errors(self.path('tnc')), [])
        self.assertEqual(self.errors(self.path('new', 'sub', 'tnc')), [])     # folders are made at start
        os.symlink('/dev/null', self.path('old'))
        self.assertEqual(self.errors(self.path('old')), [])                  # an old link is replaced
        os.symlink(self.path('gone'), self.path('dangling'))
        self.assertEqual(self.errors(self.path('dangling')), [])
        self.assertEqual(self.errors(''), [])

    def test_existing_file_or_folder(self):
        with open(self.path('file'), 'w') as f:
            f.write('x')
        self.assertEqual(self.errors(self.path('file')), [('pty_link', 't2e_err_pty_exists', (self.path('file'),))])
        os.mkdir(self.path('dir'))
        self.assertEqual(self.errors(self.path('dir'))[0][1], 't2e_err_pty_exists')

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root may write everywhere')
    def test_folder_not_writable(self):
        os.mkdir(self.path('ro'))
        os.chmod(self.path('ro'), stat.S_IRUSR | stat.S_IXUSR)
        try:
            for link in (self.path('ro', 'tnc'), self.path('ro', 'sub', 'tnc')):
                self.assertEqual(self.errors(link), [('pty_link', 't2e_err_pty_folder', (link,))])
        finally:
            os.chmod(self.path('ro'), stat.S_IRWXU)


if __name__ == '__main__':
    unittest.main()
