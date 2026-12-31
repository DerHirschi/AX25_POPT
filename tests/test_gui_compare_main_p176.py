"""
PRIO 176, main window and side frames (KOORDINATION 31.12., user PRIO): the value comparison local <-> remote GUI of
test_gui_compare_values_p176 (GC_SEED=values, forms klein / x1 / x10, roles admin / operator / viewer) for what the
main window shows - status bars, channel buttons (texts, colours, states), alarm frame, QSO / monitor head, monitor
filter bar and host, pre-write text, init indicator, module activity - and every page of both side frames
(side_pages.PAGES, hidden pages shown once, the tab rows). The keys: tests/gui_compare/mainwin.py.

Switches as the value comparison (POPT_FUNK_GC_FORM, POPT_FUNK_GC_ONLY, POPT_FUNK_GC_NOREF, ...); one class per role
and block (blocks of <= 5 min on ws). Runs only through AGENTS/tools/suite.sh (GUI, two PoPT processes per pair).
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_gui_compare_values_p176 as tv  # noqa: E402  (module only: its classes stay out of this module)
from gui_compare import mainwin  # noqa: E402

MAIN_KEYS = tuple(mainwin.keys())
PARTS = 3


def _cls(role, part):
    name = f'TestMain{role.capitalize()}{part + 1}'
    return tv.add_methods(type(name, (tv.ValuesCase,), {'KEYS': MAIN_KEYS[part::PARTS], 'LINE_S': 0.0,
                                                       'ROLE': '' if role == 'admin' else role,
                                                       '__module__': __name__}))


for _role in ('admin', 'operator', 'viewer'):
    for _part in range(PARTS):
        _c = _cls(_role, _part)
        globals()[_c.__name__] = _c


if __name__ == '__main__':
    unittest.main()
