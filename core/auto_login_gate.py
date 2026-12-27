"""
Auto login gate (KOORDINATION R71, SECURITY>CORE-84): a connect from a GUI client that is not admin never lets the
stored SYS password go out (UserDB sys_pw_autologin, cliMain._baycom_auto_login). The facade command chan.connect
builds the connection inside blocked(); the CLI of a connection made there marks its connection auto_login_off and
never starts the auto login. Connects without a GUI client (BBS forward, node links, scheduler, automation) are
not touched. Thread local: the facade runs the command in the core thread, the CLI is built in that call.

    with blocked():
        conn, msg = cm.new_outgoing_connection(...)
    is_blocked() -> bool
"""
import contextlib
import logging
import threading

logger = logging.getLogger('PoPT')

_STATE = threading.local()


@contextlib.contextmanager
def blocked():
    depth = getattr(_STATE, 'depth', 0)
    _STATE.depth = depth + 1
    try:
        yield
    finally:
        _STATE.depth = depth


def is_blocked() -> bool:
    return getattr(_STATE, 'depth', 0) > 0


def mark(conn):
    """ marks a connection made inside blocked() for good: a CLI built later reads it (cliMain._auto_login_allowed).
    An object without attributes (a test stand-in) stays unmarked: its CLI, if one is built in the call, still saw
    blocked(). """
    try:
        conn.auto_login_off = True
    except (AttributeError, TypeError):
        # no __dict__ (stand-in): nothing to mark, see above; a future slot type shows up here (SECURITY>CORE-85 KANN 2)
        logger.debug(f'Auto login gate: {type(conn).__name__} cannot be marked auto_login_off')
