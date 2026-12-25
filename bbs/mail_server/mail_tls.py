"""
TLS of the mail servers (STLS, doc/protokolle/bbs_pop3.md 6.11, 273 S4): the certificate and key files of the
config, TLS 1.2 at least. A key readable by others (not 0600) or of another owner means no STLS (fail closed).
File contents never go into a log or an error text. Tk-free, standard library only.
"""
import os
import ssl

from cfg.logger_config import logger


def tls_problem(cert: str, key: str) -> str:
    """ '' if STLS can be offered with these files, else a reason (setup hint and state line) """
    if not cert or not key:
        return 'tls_off'
    for path in (cert, key):
        if not os.path.isfile(path):
            return 'tls_missing'
    if os.name == 'posix':
        try:
            st = os.stat(key)               # the file itself (a key link of a certificate tool is fine)
        except OSError:
            return 'tls_missing'
        if hasattr(os, 'getuid') and st.st_uid != os.getuid():
            return 'tls_key_owner'          # another user's key: it could change it (SECURITY-278 K6, setup_check)
        if st.st_mode & 0o077:
            return 'tls_key_mode'
    return ''


def tls_context(cert: str, key: str):
    """ -> (ssl.SSLContext or None, reason) """
    reason = tls_problem(cert, key)
    if reason:
        return None, reason
    try:
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
    except (OSError, ssl.SSLError, ValueError) as ex:
        logger.warning(f'Mail server: TLS key not usable ({type(ex).__name__}), STLS off')
        return None, 'tls_bad'
    return ctx, ''
