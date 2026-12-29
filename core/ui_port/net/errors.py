"""
S3.1 (fern_gui.md §7): the error classes of the transport. They travel like the facade's own ones
(wire.error_to_wire / error_from_wire). Texts for the net never carry paths, tokens or passwords.
"""


class GuiError(Exception):
    status = 400


class AuthFailed(GuiError):
    """ login wrong (always the same answer), token unknown, expired or of another connection """
    status = 401


class ProtocolMismatch(GuiError):
    """ no common protocol version """
    status = 409


class WireError(GuiError):
    """ the body is no wire data """
    status = 400


class TooLarge(GuiError):
    """ the body is over wire.MAX_TEXT_BYTES """
    status = 413


class Refused(GuiError):
    """ Origin header, host not on the list, too many GUIs, wrong connection for the way """
    status = 403


class Unavailable(GuiError):
    """ listener closing, "remote off", core shutting down """
    status = 503


class Gone(GuiError):
    """ §5.3: the transfer of a large result is unknown, gone (end, timeout, rights) or of another login; 410,
    not 404: a client tells it from an unknown way (PLAN-PROTOKOLL>CORE-2 S6) """
    status = 410


ERROR_CLASSES = (AuthFailed, ProtocolMismatch, WireError, TooLarge, Refused, Unavailable, Gone)

# the one text of every failed login (§4.1): the same whatever the reason
LOGIN_FAILED = 'login failed'


class Busy(GuiError):
    """ PRIO 168: a brake of the transport (a part over the client's rate, POST parts within PARTS_WANT_S); 429
    with retry_s - the seconds after which the client may ask again """
    status = 429

    def __init__(self, msg: str, retry_s: float = 1.0, error: str = 'Busy'):
        super().__init__(msg)
        self.retry_s = float(retry_s)
        self.error = error              # the name in the answer ('JobFailed' where it was that before)
