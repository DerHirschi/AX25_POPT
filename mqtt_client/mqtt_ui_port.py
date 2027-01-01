"""
S2 facade of the MQTT client (core/ui_port/REGISTRIEREN.md; KOORDINATION R83, user decision: paho-mqtt stays optional,
the installer offers it): mqtt.paho - is paho-mqtt there in the core's Python, and the pip command for that
venv. The settings page MQTT shows it on top (local and in the remote GUI: what counts is the core's venv, not the
GUI's). Admin, local only (an admin of the remote GUI reaches it: net_admin, local_only is open to admin).
Tk-free, standard library only (Python >= 3.8).
"""
import shlex
import sys

from core.ui_port.queries import query
from mqtt_client.paho_check import PAHO_MISSING, PAHO_OK, PAHO_OLD, paho_state

PAHO_REQ = 'paho-mqtt>=2.1,<2.2'        # = the installer's line (doc/Scripts/install_popt.sh, POPT_MQTT=1)


def pip_command(python=None) -> str:
    """ the pip line for the Python the core runs with (its venv), quoted for a shell """
    python = python or sys.executable or 'python3'
    return f'{shlex.quote(python)} -m pip install {shlex.quote(PAHO_REQ)}'


@query('mqtt.paho', role='admin', local_only=True)
def _paho(core):
    """ {'paho': 'ok' | 'no_paho' | 'paho_old', 'pip': the pip command for the core's venv ('' when ok)} """
    state = paho_state()
    if state not in (PAHO_OK, PAHO_MISSING, PAHO_OLD):
        state = PAHO_MISSING
    return {'paho': state, 'pip': '' if state == PAHO_OK else pip_command()}
