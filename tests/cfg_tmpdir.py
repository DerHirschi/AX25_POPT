"""Test helper (DEV-Config): run PoPT config code in an empty temporary working directory."""
import os
import tempfile


class TmpDataDirMixin:
    """ chdir into an empty temp dir with data/userdata/ (all PoPT paths are relative). """

    def setUp(self):
        self._old_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        os.makedirs(os.path.join('data', 'userdata'))

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    @staticmethod
    def read_bytes(path):
        with open(path, 'rb') as file:
            return file.read()
