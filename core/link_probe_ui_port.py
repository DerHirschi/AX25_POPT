"""
Facade of the link probe receiver (PRIO 112, doc/protokolle/linkprobe_lmin.md 3.4, 6): open link requests, known
measurers, blocked calls, the status switch. For the NET/ROM window of the GUI (list "Requests (n)" with
accept / reject / block, list of known measurers); no Tk.

Classes SECURITY>CORE-118: role admin, also over the net, without remote_system and without step-up. Every change
is audited by core.link_probe (service 'routing', by = the client's origin and account). Accepting a request never
adds a routing link: the GUI offers that as its own step through routing.link_put (local only, Security S2).
Arguments strict: calls CALL or CALL-n in upper case, port_id a configured port, on a real bool; accept, reject
and block only for an open request of exactly this call+SSID and port, unblock and known_del only for an entry
that exists - else JobFailed, never silent.
"""
from core import link_probe_proto as lp
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _store():
    from core.link_probe import get_link_probe
    return get_link_probe()


def _call(value, what='call') -> str:
    """ CALL or CALL-n exactly as given (upper case, no -0, no blanks) """
    if not isinstance(value, str) or value != value.strip().upper() or value.endswith('-0') \
            or not lp.call_ok(value):
        raise ValueError(f'{what}: a callsign CALL or CALL-n (n 1..15) in upper case')
    return value


def _ports() -> set:
    from cfg.popt_config import POPT_CFG
    return {int(p) for p in dict(POPT_CFG.get_port_CFGs() or {})}


def _port(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value not in _ports():
        raise ValueError('port_id: a configured port')
    return value


def _by(core, client) -> str:
    """ who: origin and account of the calling client ('local' without a record) """
    try:
        from core.ui_port.clients import registry
        rec = registry(core).get(client)
    except Exception:     # noqa: BLE001 - only the audit's 'by'
        rec = None
    if rec is None:
        return 'local'
    account = str(getattr(rec, 'account', '') or '')
    return f"{getattr(rec, 'origin', '')}:{account}" if account else str(getattr(rec, 'origin', '') or 'local')


# ---------------------------------------------------------------------------------------------- queries

@query('linkprobe.requests', role='admin', local_only=False, args={})
def _q_requests(core):
    """ open link requests, oldest first: [{call, port_id, digis, t, mess}] (call = exact source address) """
    return [dict(r, digis=list(r['digis'])) for r in sorted(_store().requests(), key=lambda r: r['t'])]


@query('linkprobe.known', role='admin', local_only=False, args={})
def _q_known(core):
    """ known measurers: [{call, port_id, since, by}] - their measurement connects get no C-text """
    return _store().known()


@query('linkprobe.blocked', role='admin', local_only=False, args={})
def _q_blocked(core):
    """ calls that may not send link requests: [{call, until}] """
    return [dict(call=c, until=u) for c, u in sorted(_store().blocked().items())]


@query('linkprobe.settings', role='admin', local_only=False, args={})
def _q_settings(core):
    """ the status switch and the limits the window shows """
    from core import link_probe as lpm
    return dict(status_on=_store().status_on(), known_max=lpm.KNOWN_MAX, requests_max=lpm.REQ_MAX,
                requests_per_hour=lpm.REQ_PER_HOUR, request_days=lpm.REQ_TTL_S // 86400,
                block_days=lpm.BLOCK_S // 86400)


# ---------------------------------------------------------------------------------------------- commands

_REQ_ARGS = {'call': str, 'port_id': int}


@command('linkprobe.request_accept', role='admin', local_only=False, result=True, key='call', args=_REQ_ARGS,
         with_client=True)
def _c_accept(core, client, call, port_id):
    """ the open request of exactly this call+SSID and port -> known measurer; the request ({call, port_id, digis,
    mess}) for the GUI's optional counter link (routing.link_put, typ L-) """
    req = _store().request_accept(_call(call), _port(port_id), by=_by(core, client))
    if req is None:
        raise JobFailed(f'no open request of {call} on port {port_id}')
    return dict(req, digis=list(req['digis']))


@command('linkprobe.request_reject', role='admin', local_only=False, result=True, key='call', args=_REQ_ARGS,
         with_client=True)
def _c_reject(core, client, call, port_id):
    """ removes the open request; the call may ask again after 24 h """
    if not _store().request_reject(_call(call), _port(port_id), by=_by(core, client)):
        raise JobFailed(f'no open request of {call} on port {port_id}')
    return True


@command('linkprobe.request_block', role='admin', local_only=False, result=True, key='call', args=_REQ_ARGS,
         with_client=True)
def _c_block(core, client, call, port_id):
    """ removes the open request; its base call cannot send requests for 90 days """
    from core import link_probe as lpm
    call, port_id = _call(call), _port(port_id)
    store = _store()
    if store.block_list_full(call):
        raise JobFailed(f'block list full ({lpm.BLOCKED_MAX} calls): unblock one first; the request stays open')
    if not store.request_block(call, port_id, by=_by(core, client), need_request=True):
        raise JobFailed(f'no open request of {call} on port {port_id}')
    return True


@command('linkprobe.unblock', role='admin', local_only=False, result=True, key='call', args={'call': str},
         with_client=True)
def _c_unblock(core, client, call):
    """ the call may send link requests again """
    if not _store().unblock(_call(call), by=_by(core, client)):
        raise JobFailed(f'{call}: not blocked')
    return True


@command('linkprobe.known_add', role='admin', local_only=False, result=True, key='call', args=_REQ_ARGS,
         with_client=True)
def _c_known_add(core, client, call, port_id):
    """ a known measurer by hand (e.g. a TNN that measures us with L+): exact call+SSID and port; False if it is
    known already """
    return _store().known_add(_call(call), _port(port_id), by=_by(core, client))


@command('linkprobe.known_del', role='admin', local_only=False, result=True, key='call', args=_REQ_ARGS,
         with_client=True)
def _c_known_del(core, client, call, port_id):
    """ removes a known measurer: its measurement connects get the C-text again """
    if not _store().known_del(_call(call), _port(port_id), by=_by(core, client)):
        raise JobFailed(f'{call} on port {port_id}: not a known measurer')
    return True


@command('linkprobe.status_set', role='admin', local_only=False, result=True, key='', args={'on': bool},
         with_client=True)
def _c_status_set(core, client, on):
    """ status fields in the ACK to known measurers on / off (default on) """
    if not isinstance(on, bool):
        raise ValueError('on: true or false')
    return _store().status_set(on, by=_by(core, client))
