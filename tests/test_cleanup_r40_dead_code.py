""" R40 cleanup: helpers without any caller were removed. No file may still use them, and the
helpers next to them keep working. """
import os
import re
import unittest

import fnc.ax25_fnc as ax25_fnc
import fnc.one_wire_fnc as one_wire_fnc
import fnc.str_fnc as str_fnc
import gui.guiError as gui_error

REMOVED = {
    str_fnc: ('time_to_decimal', 'conv_time_US_str', 'get_file_timestamp', 'days_hours_minutes',
              'is_byte_ascii'),
    ax25_fnc: ('get_call_wo_ssid',),
    one_wire_fnc: ('get_1wire_timeout',),
    gui_error: ('PoPTAttributError',),
}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class RemovedHelpersTest(unittest.TestCase):
    def test_gone_from_their_modules(self):
        for module, names in REMOVED.items():
            for name in names:
                self.assertFalse(hasattr(module, name), f'{module.__name__}.{name}')

    def test_no_code_refers_to_them(self):
        pattern = re.compile(r'\b(' + '|'.join(n for names in REMOVED.values() for n in names) + r')\b')
        me = os.path.abspath(__file__)
        hits = []
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in files:
                path = os.path.join(folder, name)
                if not name.endswith('.py') or path == me:
                    continue
                with open(path, encoding='utf-8', errors='replace') as fh:
                    for nr, line in enumerate(fh, 1):
                        if pattern.search(line):
                            hits.append(f'{os.path.relpath(path, ROOT)}:{nr}')
        self.assertEqual([], hits)

    def test_neighbours_still_work(self):
        self.assertEqual('MD1AAA-3', ax25_fnc.get_call_str('MD1AAA', 3))
        self.assertEqual('MD1AAA', ax25_fnc.get_call_str('MD1AAA'))
        self.assertTrue(one_wire_fnc.is_1wire_device_id('28-00000abcdef0'))
        self.assertFalse(one_wire_fnc.is_1wire_device_id('../etc'))
        self.assertEqual('MO', str_fnc.get_weekDay_fm_dt(0))
        self.assertEqual('Aeoeuess', str_fnc.convert_umlaute_to_ascii('Äöüß'))
        self.assertTrue(issubclass(gui_error.PoPTModulError, Exception))


if __name__ == '__main__':
    unittest.main()
