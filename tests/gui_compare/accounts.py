""" the test logins of the comparison (PRIO 176): remote admin / operator / viewer, invented calls, test password """
import os

ADMIN = 'MD4ADM'
PW = 'gc-test-only-Q7x'
ROLE_CALLS = {'admin': ADMIN, 'operator': 'MD4OPR', 'viewer': 'MD4VIW'}


def login_call() -> str:
    """ the call the remote GUI logs in with: GC_ROLE (admin, the default; operator; viewer) """
    return ROLE_CALLS[os.environ.get('GC_ROLE') or 'admin']
