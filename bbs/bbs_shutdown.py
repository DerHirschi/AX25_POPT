"""
J3 (user decision N3, Q19): clean stop of the BBS forward at port reinit and PoPT exit.

BBSFwdShutdownStep follows the ShutdownStep interface of core/shutdown_steps.py
(begin / pending / force, name 'bbs_fwd'). It is duck typed on purpose, so the BBS
does not depend on that module: the BBS registers it only if the core offers
get_shutdown_coordinator().

    begin(port_id)   no new proposals, running sessions end on their next turn with FQ
    pending(port_id) short texts for the splash, [] = done
    force(port_id)   deadline reached: end the rest without error count; unacked out
                     mails stay in the FWD-Q, incomplete incoming mails are not stored

No Tk, stdlib only (Python >= 3.8).
"""

FWD_STOP_DEADLINE = 5.0     # fixed by the user (Q19), the coordinator owns the real deadline
FWD_STOP_GRACE    = 10.0    # a port stop expires deadline + grace later (port is back after reinit)


class BBSFwdShutdownStep:
    name = 'bbs_fwd'

    def __init__(self, bbs):
        self._bbs = bbs

    def begin(self, port_id=None):
        self._bbs.stop_fwd(port_id)

    def pending(self, port_id=None):
        return self._bbs.fwd_pending_texts(port_id)

    def force(self, port_id=None):
        self._bbs.force_end_fwd(port_id)
