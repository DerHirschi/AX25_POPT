"""
Who runs the current UI-port command (PRIO 96 9.4, KOORDINATION): set by commands.dispatch around the command,
read by the code that writes settings, for audit entries.

    with running('MD1ABC (admin)'):  ...      current() -> 'MD1ABC (admin)'
    current() -> '' outside a UI command or CLI command (internal, automatic)

Thread-local: a command runs in one job thread. Never a secret: account (call) and role only.
A CLI command runs as 'console' (cliMain). '' means neither: internal or automatic, or a GUI way that writes the
config directly - the audit then says 'system', not 'console' (KOORDINATION, SECURITY>CORE-61).
Never read for rights: only for audit texts, never for rights, roles or local_only checks (that would need its own
security review).
"""
import threading
from contextlib import contextmanager

_local = threading.local()


def current() -> str:
    return getattr(_local, 'who', '') or ''


@contextmanager
def running(who: str):
    old = current()
    _local.who = str(who or '')[:40]
    try:
        yield
    finally:
        _local.who = old


def who_of(origin: str, role: str, account: str = '') -> str:
    """ a logged-in user: 'CALL (role)'; the local GUI without a login: 'local'; a remote client: 'net (role)' """
    if account:
        return f'{account} ({role})'
    return 'local' if origin == 'local' else f'{origin} ({role})'
