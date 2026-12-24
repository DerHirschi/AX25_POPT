"""
S2 facade of the beacons (scheduler, core/ui_port/REGISTRIEREN.md): after the beacon settings are stored, the
running beacon tasks are built again from the config (gui/settings/guiBeaconSettings.py: reinit_beacon_task;
CONFIG>KOORDINATION-140 C 8).

    beacon.reinit   command, admin: PoPTCore.reinit_beacon_task() in the core tasker (the scheduler is not
                    thread safe, so not slow; it only rebuilds its task list)

local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed


@command('beacon.reinit', role='admin', local_only=True, key='')
def _reinit(core):
    """ rebuild the beacon tasks of the scheduler from the stored beacon config """
    reinit = getattr(core, 'reinit_beacon_task', None)
    if not callable(reinit):
        raise JobFailed('no scheduler')
    reinit()
