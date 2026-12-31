"""
TESTWACHE-208: station data of the other station, form real, group B (limits, GUI ways, other CLI states; cases:
tests/station_data_cases.py; forms: tests/cli_states_harness.py - real AXIP over localhost, smallest timings).
"""
import unittest

from cli_states_harness import form_classes
import station_data_cases

for _t in station_data_cases.TEMPLATES_B:
    globals().update(form_classes(_t, ('real',)))


if __name__ == '__main__':
    unittest.main()
