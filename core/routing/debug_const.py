"""Constants of the routing debug log (core/routing/debug_log.py): categories, limits and switches of
routing['debug']. Without the log itself, so the routing window can import them (S2, NETROM-121)."""
ENV_DEBUG = 'POPT_ROUTING_DEBUG'
CATEGORIES = ('link', 'l3', 'l4', 'nrr', 'check', 'ip', 'cfg', 'worker')
FRAME = 'frame'
# (default, low, high)
DEBUG_LIMITS = dict(log_mb=(5, 1, 100), log_files=(5, 1, 50), status_min=(15, 0, 1440))
MARK_MAX = 200
DEBUG_SWITCHES = dict(frames=False, anonymize=True)
