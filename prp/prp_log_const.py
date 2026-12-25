"""
PRP live log and log fetch: the constants and pure helpers the admin window needs, without the log stream
(threads, handlers) or the admin log module (R62). Standard library only. The old modules keep every name as
the same object: prp_log_stream (LOG_SOURCES, LOG_LEVELS, META_REPEAT, META_DROPPED, LOG_WAIT_RANGE,
RX_HISTORY), prpAdminMod_log (parse_since).
"""
import time
from datetime import datetime

LOG_SOURCES = (
    ('popt',    'PoPT'),
    ('bbs',     'BBS'),
    ('admin',   'PRP-Admin'),
    ('netrom',  'NetRomTraffic'),
    ('logbook', 'Logbook'),
)
LOG_LEVELS = (10, 20, 30, 40, 50)                  # erlaubte Werte für log_level

META_REPEAT  = 1
META_DROPPED = 2

LOG_WAIT_RANGE = (0, 600)
RX_HISTORY     = 1000       # Client: so viele Zeilen behalten


def parse_since(value):
    """ 'YYYY-MM-DD' -> local midnight as epoch seconds; '' / None -> 0. Raises ValueError. """
    if value in (None, ''):
        return 0
    return int(time.mktime(datetime.strptime(str(value), '%Y-%m-%d').timetuple()))
