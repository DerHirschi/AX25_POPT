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
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_gui_compare_values_p176 as tv  # noqa: E402  (module only: its classes stay out of this module)
from gui_compare import mainwin  # noqa: E402

from gui_compare import cases, windows  # noqa: E402

MAIN_KEYS = tuple(mainwin.keys())
ALL_FORMS = ('klein', 'x1', 'x10')
# the remote GUI's own marker in the alarm frame: the remote session (call and role) - only the remote GUI has one
tv.ALLOWED_DIFF.update({
    ('main:alarm', '.!label'): (ALL_FORMS, 'remote session marker (call, role) of the remote GUI'),
    ('main:alarm_looks', '.label'): (ALL_FORMS, 'remote session marker (call, role) of the remote GUI'),
})
# empty on both sides in the seed (no channel connected, nothing written ahead, one plot page)
cases.ALLOWED.update({
    ('main:qso', 'empty'): 'no channel connected in the seed: QSO view empty on both sides',
    ('main:pre_txt', 'empty'): 'nothing written ahead in the seed',
    ('side:2.plot', 'empty'): 'the BW plot lives in one side frame only',
    ('side:1.plot', 'empty'): 'the BW plot lives in one side frame only',
})
# GCV-21 (31.12., class B, sporadic 3/5 klein): side monitor > filter - the remote GUI has no port check boxes when
# its mirror had no ports yet while the side frame was built (built once from mon_port_on_vars, never again)
_GCV21 = ('GCV-21 (31.12.): side monitor filter - remote without the port check boxes (built before the mirror had '
          'its ports, never rebuilt)')
for _n in mainwin.SIDES:
    for _i in range(2, 10):         # .!checkbutton is 'Filter active', the ports follow as checkbutton2, 3, ...
        _k = (f'side:{_n}.monitor', f'.!notebook.!frame2.!labelframe2.!checkbutton{_i}')
        tv.KNOWN[_k] = (ALL_FORMS, _GCV21)
        tv.SPORADIC.add(_k)
# live: the monitor text (system lines with times, frames of the loop port)
windows.VOLATILE.update({'main:monitor': ('.!text',)})
# live: the schema header's throughput (TESTWACHE-202, 31.12.) - local '–' while its port_stat source is skipped
# after a slow read (schema_sources: 'took 90 ms, skipped for 5 ticks', a loaded test host), remote '0 B/s'; the
# rates need two samples a tick apart. Box texts, states and the counts (CONN, warnings) stay compared.
_RATE = (re.compile(r'([\u25b2\u25bc]) [^ ]+'), r'\1 <LIVE>')
tv.LIVE_TEXT.update({f'side:{n}.schema': (_RATE,) for n in mainwin.SIDES})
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
