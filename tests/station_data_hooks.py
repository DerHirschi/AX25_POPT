"""
TESTWACHE-208 hooks of tests/test_station_data_states_tw.py, run inside the server instance S of
tests/cli_states_harness.py (setup hook fn(cfg), run hook fn(core, **args)). Invented data only: MD calls,
made-up QTH and locator, loopback.

  setup_sysop(cfg)     a SYSOP station SYS_CALL (User CLI, prefix '//') on port 0 of S, own name SYS_NAME, own QTH and
                       locator (Einstellungen > Station > Allgemein), a C text that shows $destName
  udb(core, call)      the user DB fields of call at S (Name, QTH, LOC, Encoding, Distance, Software, TYP)
  local_entry(core, call), remote_entry(core, call)   query userdb.entry as admin: local GUI way / remote GUI
                       way (real gui listener of S on 127.0.0.1, http login, like tests/gui_compare)
  events_mark(core), events_since(core, mark)   the kinds of the ui events of S (status line, notices ...)
"""
import os

SYS_CALL = 'MD2TSY'
SYS_NAME = 'Otto'
SYS_QTH = 'Musterstadt'
SYS_LOC = 'JO40AA12'
CTEXT = 'HELLO $destName CTX-END\r'
FIELDS = ('Name', 'QTH', 'LOC', 'ZIP', 'Encoding', 'Distance', 'Software', 'TYP', 'software_str')


def setup_sysop(cfg):
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_station_cfg
    from cfg.constant import CLI_TYP_SYSOP, CFG_data_path, CFG_usertxt_path
    st = getNew_station_cfg()
    st.update(stat_parm_Call=SYS_CALL, stat_parm_cli=CLI_TYP_SYSOP, stat_parm_Name=SYS_NAME)
    assert POPT_CFG.set_stat_CFG_fm_conf(st), SYS_CALL
    pc = dict(POPT_CFG.get_port_CFGs()[0])
    pc['parm_StationCalls'] = list(pc['parm_StationCalls']) + [SYS_CALL]
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    POPT_CFG.set_guiCFG_qth(SYS_QTH)
    POPT_CFG.set_guiCFG_locator(SYS_LOC)
    folder = CFG_data_path + CFG_usertxt_path + SYS_CALL + '/'
    os.makedirs(folder, exist_ok=True)
    with open(folder + SYS_CALL + '.ctx', 'w') as fh:
        fh.write(CTEXT)


def udb(core, call):
    from UserDB.UserDBmain import USER_DB
    ent = USER_DB.get_entry(call, add_new=False)
    if ent is None:
        return None
    return {f: getattr(ent, f, None) for f in FIELDS}


# ---- the user DB entry as the GUI asks for it (query userdb.entry, admin): local and over the remote GUI way
REMOTE_ADMIN = 'MD4ADM'
REMOTE_PW = 'gc-test-only-Q7x'          # test password of tests/gui_compare/accounts.py, test logins only
_NET = {}


def local_entry(core, call):
    """ userdb.entry as the local GUI asks (origin local, role admin) """
    from core.ui_port.clients import registry
    from core.ui_port.queries import run_query
    if 'local' not in _NET:
        _NET['local'] = registry(core).register('local', 'admin').id
    return run_query(core, 'local', 'admin', 'userdb.entry', {'call': call}, client=_NET['local'])


def _listener(core):
    """ the real gui listener of S on 127.0.0.1 (port 0), test accounts like tests/gui_compare/station.py """
    if 'port' not in _NET:
        from core.ui_port.net.api import GuiApi
        from web.gui_listener import GuiListener
        from test_gui_listener_loopback_r66 import Sec
        from test_gui_net_api_r66 import Accounts, Lock
        from test_web_server import make_hook
        sec, acc = Sec(), Accounts()
        acc.users[REMOTE_ADMIN] = ['admin', REMOTE_PW, 'h9a', False]
        api = GuiApi(core, get_security=lambda: sec, login_fn=acc.login, account_fn=acc.state, lock=Lock())
        lis = GuiListener(dict(enabled=True, host='127.0.0.1', port=0, head_timeout=5.0, body_timeout=5.0,
                               login_deadline_s=5.0, max_unauth=8), core=core, api=api,
                          security=make_hook('gui', sec))
        lis.cfg['port'] = 0
        problem = lis.start()
        assert problem == '', problem
        _NET['lis'], _NET['port'] = lis, lis.address[1]
    return _NET['port']


def _post(conn, port, path, body, token=None):
    from core.ui_port import wire
    h = {'Host': '127.0.0.1:%d' % port, 'Content-Type': 'application/json; charset=utf-8'}
    if token:
        h['Authorization'] = 'Bearer ' + token
    conn.request('POST', path, body=wire.dumps(body).encode(), headers=h)
    r = conn.getresponse()
    text = r.read()
    return r.status, (wire.loads(text) if text else None)


def remote_entry(core, call):
    """ userdb.entry over the remote GUI way: http login as admin at the real listener, then the query """
    import http.client
    port = _listener(core)
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        status, a = _post(conn, port, '/gui/v1/login', {'call': REMOTE_ADMIN, 'password': REMOTE_PW,
                                                       'proto': ['gui/1'], 'popt_ver': '', 'client': 'tw208'})
        assert status == 200, (status, a)
        status, b = _post(conn, port, '/gui/v1/query', {'name': 'userdb.entry', 'args': {'call': call}},
                          a['token'])
        assert status == 200, (status, b)
        return b
    finally:
        conn.close()


# ---- events of the core to the user interface (status line, notices ...): recorded, wording never checked
_EV = []


def events_mark(core):
    """ records every ui event of S from now on (once); -> the current count (a mark for events_since) """
    ev = core.ui_events
    if not getattr(ev, '_tw208_rec', False):
        orig = ev.publish

        def publish(kind, **fields):
            _EV.append(str(kind))
            return orig(kind, **fields)
        ev.publish = publish
        ev._tw208_rec = True
    return len(_EV)


def events_since(core, mark):
    return _EV[int(mark):]


# ---- a UDB GET file (<BBS>_udb_<YYMMDD>.uds, UserDB/sync/udb_file) received at S: preview, then the sysop's choice
def uds_import(core, sender, link, records, apply=True):
    """ records [[call, {key: value}]] (uds1 keys name/qth/loc) as a UDS1 FILE of sender, received over a link of
        link (ax25_ft.ft_udb.review, the receive path); apply: the sysop takes every line of the preview.
        -> {'rid', 'reason', 'err', 'n'} """
    import time
    from ax25.ax25_ft import ft_udb
    from UserDB.sync import uds1
    from UserDB.sync.hub import get_hub
    now = int(time.time())
    recs = [uds1.Record(call, tuple(uds1.Field(k, v, now - 100, 'U') for k, v in sorted(fields.items())))
            for call, fields in records]
    data = uds1.encode('FILE', sender, now, {}, recs)
    path = os.path.abspath('tw208_%s_%d.uds' % (sender, len(_EV)))
    with open(path, 'wb') as fh:
        fh.write(data)
    rid, reason = ft_udb.review(path, link)
    out = {'rid': rid, 'reason': reason, 'err': None, 'n': 0}
    if rid and apply:
        out['err'], out['n'] = get_hub(core).apply(rid)
    return out
