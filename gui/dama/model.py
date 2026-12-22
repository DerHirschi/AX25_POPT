"""
DAMA diagnosis model: moved to ax25/ax25_ports/dama_diag.py (R40) so that the node CLI can use it without the GUI.
This name stays for the window, the MH list and the tests.
"""
from ax25.ax25_ports.dama_diag import *  # noqa: F401,F403
from ax25.ax25_ports.dama_diag import _text, _snapshot_failed  # noqa: F401
