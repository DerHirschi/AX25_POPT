"""
TNC terminal: the targets moved to the core (core/tnc_term_targets.py, R62b); the window reaches them through
the facade tncterm.* (gui/tnc_term/remote.py). The old names stay here as the same objects; LocalTargets is the
target source of the model straight on a port handler (tests, a caller without the facade).
"""
from core.tnc_term_targets import (  # noqa: F401 (old names, KOORDINATION>TNC-32 (6))
    TermTarget, EmuTarget, SerialTncTarget, TARGET_KINDS, find_targets, _stopped_serial,
    KISSSerial, serial, EMU_PORT_TYPE, POPT_CFG, is_macos,
)


class LocalTargets:
    """ target source of TermModel: find_targets() on a port handler in the same process """
    def __init__(self, port_handler, kinds=TARGET_KINDS):
        self._ph = port_handler
        self.kinds = kinds

    def targets(self) -> dict:
        return find_targets(self._ph, self.kinds)


def tnc_ports(port_handler) -> dict:
    """ {port_id: port} of the running TNC2-EMU ports. """
    return {pid: target.port for pid, target in find_targets(port_handler, (EmuTarget,)).items()}
