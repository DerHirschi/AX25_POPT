import cli  # noqa: F401  (import order: avoids circular imports)
"""
SECURITY-58 L5: device_path of a 1-Wire sensor comes from the config and is put into a file path below
ONE_WIRE_PATH. Only names as the bus lists them (<family>-<serial>, hex) are read. Sensor ids are made up.
"""
import unittest
from unittest.mock import patch

from fnc import one_wire_fnc as ow


class OneWireDeviceIdTest(unittest.TestCase):
    def test_valid_ids(self):
        for name in ('28-0000075e3b4f', '10-000802bd1a2c', '3B-0C98DE6A1B2F', '28-1'):
            self.assertTrue(ow.is_1wire_device_id(name), name)

    def test_invalid_ids(self):
        for name in ('', '../../etc', '28-0000/../../x', '/etc/passwd', '28-00000g', '28_0000075e3b4f',
                     'w1_bus_master1', '28-0000075e3b4f/', ' 28-0000075e3b4f', '28-' + '0' * 17, None, 28,
                     ['28-0000075e3b4f']):
            self.assertFalse(ow.is_1wire_device_id(name), repr(name))

    def test_invalid_id_is_never_read(self):
        with patch.object(ow, 'is_1wire_device', return_value=True), \
                patch.object(ow, 'get_str_fm_file', return_value='21500\n') as read:
            for name in ('../../../etc', '28-0000/../x', ['x'], None):
                self.assertEqual(ow.get_1wire_temperature(name), (), repr(name))
            read.assert_not_called()
            self.assertEqual(ow.get_1wire_temperature('28-0000075e3b4f'), (21.5, 70.7))
            self.assertEqual(read.call_count, 1)
            self.assertTrue(read.call_args[0][0].endswith('/28-0000075e3b4f/temperature'))


if __name__ == '__main__':
    unittest.main()
