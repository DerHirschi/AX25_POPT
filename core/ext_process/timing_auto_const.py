"""
Keys and hard bounds of the timing automatic (P99 (2) step 2, core/ext_process/timing_auto.py). Only constants:
the settings dialog (gui/settings/port_settings/timing_auto_model.py) imports them without loading the core.
"""
AUTO_KEY = 'parm_timing_auto'
LIMIT_PREFIX = 'parm_timing_auto_'           # + '<row key>_min' / '_max'
AUTO_KEYS = ('txd', 't1_min', 'maxframe')

# hard bounds of the values themselves (a limit outside them is cut to them): the form's own ranges
HARD = {'txd': (0, 10000), 't1_min': (500, 60000), 'maxframe': (1, 7)}
