"""
TESTWACHE-208: station data of the other station, form mock (cases: tests/station_data_cases.py; forms:
tests/cli_states_harness.py - AX.25 mock-up, full duplex without TXD/T2).
"""
import unittest

from cli_states_harness import form_classes
import station_data_cases
# test_cli_frame_lines_gcv44_48 (DEV-Core) builds its user CLI class on these two
from station_data_cases import _Base, _user  # noqa: F401

for _t in station_data_cases.TEMPLATES:
    globals().update(form_classes(_t, ('mock',)))


if __name__ == '__main__':
    unittest.main()
