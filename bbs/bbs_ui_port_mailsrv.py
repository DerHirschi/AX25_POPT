"""
S2 facade of the BBS mail servers (KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 6.9, 6.15, 9; NNTP since R58,
BBS-141, bbs_nntp.md 6.7, 9): the BBS settings tab "Mail-Server" and the console. Everything admin and local only
(the area is local, PRP/web never write it) - but the state: KOORDINATION>BBS-226 (Security 770, P176) lets the
remote GUI read it, admin, read only, the address values masked as in netrep (core.netrep.ui_port.mask_addresses:
bind '***' over the network, port, counts and text keys stay).

    query   bbs.mailsrv_cfg              the normalized config {'pop3': {...}, 'nntp': {...}} (cfg/mail_srv_cfg.py)
    query   bbs.mailsrv_state            {'pop3': {running, problem, bind, port, clients, logged_in, tls, ...},
                                          'nntp': {...}}
    query   bbs.mailsrv_users (slow)     [{call, access, pw}] users with mail access or a mail password (no hash)
    command bbs.mailsrv_apply(cfg)       slow, cfg {'pop3': {...}} or {'nntp': {...}} (one server per call),
                                         result {ok, errors [[field, text key]], running, reason}: checks, saves,
                                         audits (cfg_set, allow_plain, the server's service key) and restarts it
    command bbs.mailsrv_set_pw(call, password)   slow, result '' or a text key; the password is never logged
                                         (the facade redacts the argument 'password'), '' clears it
    command bbs.mailsrv_set_access(call, on)     slow, result '' or a text key
Tk-free.
"""
from bbs.mail_server.cfg_apply import apply_form, keep_redacted
from cfg.mail_srv_cfg import SERVERS
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

OFF = 'BBS is off'
CFG_MAX_KEYS = 32
PW_MAX = 64


def _bbs(core, need=True):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None and need:
        raise JobFailed(OFF)
    return bbs


def _mgr(core, need=True):
    bbs = _bbs(core, need)
    mgr = getattr(bbs, 'mail_servers', None) if bbs is not None else None
    mgr = mgr() if callable(mgr) else mgr
    if mgr is None and need:
        raise JobFailed(OFF)
    return mgr


def _cfg(core=None):
    """ the saved settings: from the manager's store while the BBS runs, else from POPT_CFG """
    mgr = _mgr(core, need=False) if core is not None else None
    if mgr is not None:
        return mgr.cfg()
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_CFG_mail_srv()


# ---------------------------------------------------------------------------------------------------- read
@query('bbs.mailsrv_cfg', role='admin', local_only=True)
def _mailsrv_cfg(core):
    """ the settings of the mail servers (normalized) """
    return _cfg(core)


@query('bbs.mailsrv_state', role='admin', local_only=False, with_client=True)
def _mailsrv_state(core, client=None):
    """ state of the mail servers; without a running BBS: not running, problem 'bbs_off'. A remote client
    (or one the registry does not know, or none given: fail closed) gets the address values masked """
    from core.netrep.ui_port import masked_for
    return masked_for(core, client, _state(core))


def _state(core):
    mgr = _mgr(core, need=False)
    if mgr is None:
        cfg = _cfg()
        return {name: {'running': False, 'problem': 'bbs_off', 'on': cfg[name]['on'], 'bind': cfg[name]['bind'],
                       'port': cfg[name]['port'], 'clients': 0, 'logged_in': 0, 'tls': False, 'tls_reason': '',
                       'allow_plain': cfg[name]['allow_plain'], 'security': False} for name in SERVERS}
    return mgr.state()


@query('bbs.mailsrv_users', role='admin', local_only=True, slow=True)
def _mailsrv_users(core):
    """ users with mail access or a mail password: [{call, access, pw}] (pw: set or not, never the hash) """
    mgr = _mgr(core, need=False)
    return mgr.users() if mgr is not None else []


# ---------------------------------------------------------------------------------------------------- write
@command('bbs.mailsrv_apply', role='admin', slow=True, local_only=True, result=True, key='', args={'cfg': dict})
def _mailsrv_apply(core, cfg):
    """ checks and saves the settings of one server and restarts its listener: {ok, errors, running, reason} """
    names = [name for name in SERVERS if name in cfg]
    form = cfg.get(names[0]) if len(names) == 1 else None
    if not isinstance(form, dict) or len(cfg) > 4 or len(form) > CFG_MAX_KEYS:
        raise ValueError('cfg: {"pop3": {...}} or {"nntp": {...}}')
    mgr = _mgr(core, need=False)
    try:
        form = keep_redacted(form, _cfg(core).get(names[0]), names[0])     # '***' from the net: stored value stays
    except ValueError as ex:                                        # a mark without a stored value
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    return apply_form(form, mgr, by='gui', server=names[0])


@command('bbs.mailsrv_set_pw', role='admin', slow=True, local_only=True, result=True, key='call',
         args={'call': str, 'password': str})
def _mailsrv_set_pw(core, call, password):
    """ the sysop sets (or with '' clears) the mail password of a user: '' or a text key; never logged """
    if len(password) > PW_MAX:
        return 'box_mailpw_long'
    return _mgr(core).set_password(call, password, by='gui', kind='gui')


@command('bbs.mailsrv_set_access', role='admin', slow=True, local_only=True, result=True, key='call',
         args={'call': str, 'on': bool})
def _mailsrv_set_access(core, call, on):
    """ mail access of a user on/off (off ends the running sessions of the call at once): '' or a text key """
    return _mgr(core).set_access(call, on, by='gui')
