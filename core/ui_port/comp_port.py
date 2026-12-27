"""
S2 (Fern-GUI), PRIO 92a: online compression of one connection (ax25/ax25_comp, doc/protokolle/comp.md) for the
context menu of the QSO window.

    query    conn.comp_state(ch_id) -> None without a connection / without COMP, else
             {'state': 'off'|'on'|'ask'|'tx'|'rx'|'err', 'on': bool, 'family': 'sp'|'top', 'peer_can': bool,
              'peer_allowed': bool, 'offers': bool, 'saved_pct': int, 'error': str, 'slow': bool}
             peer_can: the peer offered COMP on this connection (SID); peer_allowed: the settings let the peer
             switch on (conn_comp.station_allows != off); offers: we offer 'C' in our station ID (offers_comp)
    command  conn.comp_set(ch_id, on, family=None) -> conn.comp_state (result)
             the same switch as the CLI command COMP (ConnComp.start / ConnComp.stop), no second path. Unlike COMP
             (typed by the peer itself, force) SP is refused here while the peer has not offered //COMP: the
             sysop's menu must not send packed text to a station without COMP. Switching on is refused while a pipe,
             a BBS forward or a file transfer runs (start(refuse_busy=True), under the lock); switching off always acts. ConnComp locks the
             switch against payload/rx of the port thread. A refusal is job_done ok=False
             with the reason of ConnComp. Every switch is audited (security 'comp', no text).

Local only, role operator. Tk-free (Python >= 3.8).
"""
from cfg.logger_config import logger
from core.ui_port.commands import check_writable, command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from ax25.ax25_comp.comp_link import FAMILIES


def _comp(core, ch_id):
    conn = core.get_all_connections().get(ch_id)
    return conn, getattr(conn, 'comp', None) if conn is not None else None


def _flag(fnc, ent) -> bool:
    try:
        return bool(fnc(ent))
    except Exception:
        return False            # unreadable settings: shown as not allowed (fail-closed, as offers_comp)


def _state(conn, comp) -> dict:
    from ax25.ax25_comp.conn_comp import PEER_OFF, offers_comp, station_allows
    snap = comp.snapshot()
    ent = getattr(conn, 'user_db_ent', None)
    state = str(snap.get('state', 'off'))
    family = str(snap.get('family', ''))
    saved = snap.get('saved_pct', 0)
    return {'state': state, 'on': state == 'on',
            'family': family if family in FAMILIES else '',
            'peer_can': bool(snap.get('peer_can', False)),
            'peer_allowed': _flag(lambda e: station_allows(e) != PEER_OFF, ent),
            'offers': _flag(offers_comp, ent),
            'saved_pct': int(saved) if type(saved) in (int, float) else 0,
            'error': str(snap.get('error', '') or '')[:200],
            'slow': bool(snap.get('slow', False))}


@query('conn.comp_state', role='operator', args={'ch_id': int}, local_only=True)
def _comp_state(core, ch_id):
    """ compression of the connection on a channel: state, family, peer offered / allowed, saved %; None without
        a connection """
    conn, comp = _comp(core, ch_id)
    if comp is None:
        return None
    return _state(conn, comp)


def _audit(ch_id, action, family, result):
    logger.info(f"COMP: ch {ch_id} {action} {family or '-'} over the UI facade: {result}")
    try:
        from core.security import get_security
        get_security().audit('comp', action, ch=int(ch_id), family=family or '', result=result)
    except Exception as ex:
        logger.error(f"COMP: audit failed: {ex!r}")


@command('conn.comp_set', role='operator', local_only=False, result=True,
         args={'ch_id': int, 'on': bool, 'family': (str, None)}, choices={'family': FAMILIES}, with_client=True)
def _comp_set(core, client, ch_id, on, family):
    """ switches compression of a connection on (family sp/top, default: the setting comp_family) or off, as the
        CLI command COMP; SP only after the peer offered //COMP. Answers conn.comp_state """
    conn, comp = _comp(core, ch_id)
    if conn is None:
        raise JobFailed(f'no connection on channel {ch_id}')
    check_writable(core, client, conn, ch_id, 'conn.comp_set')     # below admin: own or incoming (CORE-94)
    if comp is None:
        raise JobFailed('this connection has no compression')
    action = 'comp_on' if on else 'comp_off'
    reason, result = '', 'error'
    try:
        reason = comp.start(family or '', force=False, refuse_busy=True) if on else comp.stop()
        result = 'refused' if reason else 'ok'
    finally:
        _audit(ch_id, action, family, result)
    if reason:
        raise JobFailed(str(reason)[:200])
    return _state(conn, comp)
