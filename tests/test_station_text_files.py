"""
Tk-free writer of station text files (cfg/station_text_cfg.py, for the TNN switch wizard W17).
Works in a temporary data folder; invented calls only.
"""
import os
import tempfile
import unittest
from unittest.mock import patch

from cfg import station_text_cfg as S


class TestStationTextFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = self.tmp.name + '/'
        self.p = patch('cfg.constant.CFG_data_path', self.data)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def path(self, name):
        from cfg.constant import CFG_usertxt_path
        return os.path.join(self.data + CFG_usertxt_path, name)

    def test_names_never_a_path(self):
        self.assertTrue(S.station_text_file('MD1NODE', 'ctx').endswith('MD1NODE/MD1NODE.ctx'))
        self.assertTrue(S.station_text_file('MD1NODE', 'ctx', 'tnnport3').endswith('MD1NODE.tnnport3.ctx'))
        for call, kind, var in (('../x', 'ctx', ''), ('MD1NODE', 'exe', ''), ('MD1NODE', 'ctx', '../a'),
                                ('MD1NODE', 'ctx', 'A'), ('MD1NODE', 'ctx', '-'), ('', 'ctx', ''),
                                ('MD1/NODE', 'ctx', ''), (None, 'ctx', '')):
            self.assertEqual(S.station_text_file(call, kind, var), '', (call, kind, var))

    def test_write_read_delete(self):
        self.assertTrue(S.write_station_text('MD1NODE', 'ctx', 'Hallo\nWelt\n'))
        self.assertTrue(S.write_station_text('MD1NODE', 'ctx', 'Port 3\n', variant='tnnport3'))
        with open(self.path('MD1NODE/MD1NODE.ctx')) as f:
            self.assertEqual(f.read(), 'Hallo\nWelt\n')
        with open(self.path('MD1NODE/MD1NODE.tnnport3.ctx')) as f:
            self.assertEqual(f.read(), 'Port 3\n')
        self.assertTrue(S.delete_station_text('MD1NODE', 'ctx', 'tnnport3'))
        self.assertFalse(os.path.exists(self.path('MD1NODE/MD1NODE.tnnport3.ctx')))
        self.assertTrue(S.delete_station_text('MD1NODE', 'ctx', 'tnnport3'))     # gone already: fine

    def test_invalid_writes_nothing(self):
        self.assertFalse(S.write_station_text('../MD1', 'ctx', 'x'))
        self.assertFalse(S.write_station_text('MD1NODE', 'ctx', None))
        self.assertFalse(S.delete_station_text('MD1NODE', 'sh'))
        self.assertEqual(os.listdir(self.data), [])


if __name__ == '__main__':
    unittest.main()
