"""
The PoPT FTP client in the S2 facade (PRIO 148, doc/protokolle/ftp_ipoax25.md §13.6): what the FTP window
(gui/ft/ftp_client_win.py) reads and sends.

    query   ft.ftp_peers()                       [{name, host, port, call, way, secret_set, key_set,
                                                   code_without_challenge}] - never the secret
    command ft.ftp_peer_set(name, host, port, call, without_challenge)   core only (RECHTE>FILETRANSFER-3: the address
                                                 the core connects to, and the weaker login switch); without_challenge
                                                 is the peer's code_without_challenge (a bool, no secret)
    command ft.ftp_peer_delete(name)
    command ft.ftp_key_set(name, secret) / ft.ftp_key_delete(name)        core only: the secret never goes over the net
    command ft.ftp_connect(name, password)      the password only on the home network way (F9)
    command ft.ftp_close / ft.ftp_abort / ft.ftp_cwd(path) / ft.ftp_get(name, resume) / ft.ftp_delete(name)
    command ft.ftp_put(name)                     a file of the FT send folder (F11)
    command ft.ftp_put_path(path)                any file of the core's computer: core only
    query   ft.ftp_state()                       the session (ftp_client_session.Session.state)
    query   ft.ftp_send_files()                  [{name, size}] of the FT send folder

Role admin, local only (until DEV-Security releases names for the net); classes by DEV-Rechte. Errors: JobFailed
with the key ft_ftpc_err_<key> (the window's text). Tk-free; imports only core.ui_port at import time.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _audit(name: str, text: str):
    from cfg.logger_config import logger
    logger.info(f"UI audit: local sysop (admin) {name}: {text}")


def _err(ex) -> JobFailed:
    return JobFailed(f'ft_ftpc_err_{ex}')


def _peers():
    from ax25.ax25_ft.ftp import ftp_peers
    return ftp_peers


def _session():
    from ax25.ax25_ft.ftp import ftp_client_session
    return ftp_client_session


def _do(fnc, *args):
    from ax25.ax25_ft.ftp.ftp_client_session import SessionError
    from ax25.ax25_ft.ftp.ftp_peers import PeerError
    try:
        return fnc(*args)
    except (SessionError, PeerError) as ex:
        raise _err(ex) from None


# ----------------------------------------------------------------- peers
@query('ft.ftp_peers', role='admin', local_only=True)
def _ftp_peers(core):
    """ the peers of the client's key ring, without the secrets """
    return [p.public() for p in _peers().load().values()]


@command('ft.ftp_peer_set', role='admin', local_only=True,      # core only: host and port say where the core goes
         args={'name': str, 'host': str, 'port': int, 'call': str, 'without_challenge': bool})
def _ftp_peer_set(core, name, host, port, call, without_challenge):
    """ makes or changes a peer; a new host or call drops its secret """
    got = _do(_peers().set_peer, name, host, port, call, without_challenge)
    _audit('ft.ftp_peer_set', f"{got['name']}: {got['host']}:{got['port']} {got['call'] or 'anonymous'}"
                              f"{' code without challenge' if got['code_without_challenge'] else ''}")


@command('ft.ftp_peer_delete', role='admin', local_only=True, args={'name': str})
def _ftp_peer_delete(core, name):
    """ removes a peer and its secret """
    _do(_peers().delete_peer, name)
    _audit('ft.ftp_peer_delete', str(name)[:30])


@command('ft.ftp_key_set', role='admin', local_only=True, args={'name': str, 'secret': str},
         secret_result=True)     # takes a secret: core only (net_admin.CORE_ONLY), never from the net
def _ftp_key_set(core, name, secret):
    """ stores the Base32 secret the peer's sysop gave for the peer's login call """
    got = _do(_peers().set_key, name, secret)
    _audit('ft.ftp_key_set', f"{got['name']}: secret set")          # never the secret


@command('ft.ftp_key_delete', role='admin', local_only=True, args={'name': str})
def _ftp_key_delete(core, name):
    """ forgets the secret of a peer (anonymous from now on) """
    got = _do(_peers().delete_key, name)
    _audit('ft.ftp_key_delete', f"{got['name']}: secret deleted")


# ----------------------------------------------------------------- session
@command('ft.ftp_connect', role='admin', local_only=True, args={'name': str, 'password': str}, with_client=True)
def _ftp_connect(core, name, password, client=None):
    """ connects and logs in (in the core's worker: ft.ftp_state shows the result); a password only on the home
        network way, never on a radio way (F9), and from a remote GUI only over TLS (SECURITY>FILETRANSFER-35) """
    if password and not _secure_client(core, client):
        raise _err('plain_net')
    _do(_session().SESSION.connect, name, password)


def _secure_client(core, client) -> bool:
    """ the local GUI, or a net client whose connection may carry a secret: rec.plain (PRIO 137, set by the listener
        for an admin login: True or a callable, re-read each time - TLS, loopback or the local switch N201
        secrets_plain; SECURITY>FILETRANSFER-36); anything else or an error: False (N199, fail closed) """
    try:
        from core.ui_port.clients import registry
        rec = registry(core).get(client) if client is not None else None
        if rec is None:
            return client is None       # no record: the local GUI's direct call (the core's own window, tests)
        if getattr(rec, 'origin', '') != 'net':
            return True
        plain = getattr(rec, 'plain', None)
        return bool(plain()) is True if callable(plain) else plain is True
    except Exception:       # noqa: BLE001  not known or the check broke: refused (fail closed)
        return False


@command('ft.ftp_close', role='admin', local_only=True)
def _ftp_close(core):
    """ QUIT and close (a running transfer is aborted first) """
    _session().SESSION.close()


@command('ft.ftp_abort', role='admin', local_only=True)
def _ftp_abort(core):
    """ aborts the running transfer (ABOR) """
    _session().SESSION.abort()


@command('ft.ftp_cwd', role='admin', local_only=True, args={'path': str})
def _ftp_cwd(core, path):
    """ changes the remote folder and lists it """
    _do(_session().SESSION.cwd, path)


@command('ft.ftp_get', role='admin', local_only=True, args={'name': str, 'resume': bool})
def _ftp_get(core, name, resume):
    """ fetches a file into the FT receive folder (resume: a .part goes on with REST) """
    _do(_session().SESSION.get, name, resume)


@command('ft.ftp_put', role='admin', local_only=True, args={'name': str})
def _ftp_put(core, name):
    """ uploads a file of the FT send folder (F11) into the peer's upload folder """
    _do(_session().SESSION.put_name, name)


@command('ft.ftp_put_path', role='admin', local_only=True, args={'path': str})
def _ftp_put_path(core, path):
    """ uploads any file of the core's computer - the local GUI only (net_admin.CORE_ONLY) """
    _do(_session().SESSION.put_path, path)


@command('ft.ftp_delete', role='admin', local_only=True, args={'name': str})
def _ftp_delete(core, name):
    """ deletes an own upload on the peer """
    _do(_session().SESSION.delete, name)


@query('ft.ftp_state', role='admin', local_only=True)
def _ftp_state(core):
    """ the client session: phase, login, folder, list, progress, the last result - no address of the core, no
        secret """
    return _session().SESSION.state()


@query('ft.ftp_send_files', role='admin', local_only=True)
def _ftp_send_files(core):
    """ the files of the FT send folder (F11) """
    return _session().send_files()
