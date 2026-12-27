"""
Auto login gate (KOORDINATION R71, SECURITY>CORE-84): a connect from a GUI client that is not admin never lets the
stored SYS password go out (UserDB sys_pw_autologin, cliMain._baycom_auto_login). The facade command chan.connect
builds the connection inside blocked(); the CLI of a connection made there marks its connection auto_login_off and
never starts the auto login. Connects without a GUI client (BBS forward, node links, scheduler, automation) are
not touched. Thread local: the facade runs the command in the core thread, the CLI is built in that call.

    with blocked(client_id):
        conn, msg = cm.new_outgoing_connection(...)
    mark(conn, client_id)
    is_blocked() -> bool, client() -> the client id of the innermost blocked() ('?' if none was given)

Two marks on such a connection (SECURITY>CORE-85 KANN 2, KOORDINATION R71): auto_login_off (no stored SYS password
goes out; the CLI may set it too) and built_by_client = the id of the client below admin that built it - the one
reason the channel guard (core/ui_port/commands.write_refusal) lets a client below admin use the connection
(the caller's commands.owner_key: its login account, R72).
"""
import contextlib
import logging
import threading

logger = logging.getLogger('PoPT')

_STATE = threading.local()


UNKNOWN_CLIENT = '?'


@contextlib.contextmanager
def blocked(client_id: str = ''):
    depth = getattr(_STATE, 'depth', 0)
    outer = getattr(_STATE, 'client', '')
    _STATE.depth = depth + 1
    _STATE.client = str(client_id or '') or UNKNOWN_CLIENT
    try:
        yield
    finally:
        _STATE.depth = depth
        _STATE.client = outer


def is_blocked() -> bool:
    return getattr(_STATE, 'depth', 0) > 0


def client() -> str:
    """ the client id of the innermost blocked() ('' outside) """
    return getattr(_STATE, 'client', '') if is_blocked() else ''


def mark_built(obj):
    """ for the constructors: inside blocked() both marks go on obj, as the first thing it does """
    if is_blocked():
        obj.auto_login_off = True
        obj.built_by_client = client()


def mark(conn, client_id: str = ''):
    """ marks a connection made inside blocked() for good: a CLI built later reads it (cliMain._auto_login_allowed).
    An object without attributes (a test stand-in) stays unmarked: its CLI, if one is built in the call, still saw
    blocked(). """
    try:
        conn.auto_login_off = True
        conn.built_by_client = str(client_id or '') or UNKNOWN_CLIENT
    except (AttributeError, TypeError):
        # no __dict__ (stand-in): nothing to mark, see above; a future slot type shows up here (SECURITY>CORE-85 KANN 2)
        logger.debug(f'Auto login gate: {type(conn).__name__} cannot be marked auto_login_off')
