"""
N191 'Local (internal)' in the connect dialog (gui/guiNewConnWin.py): Tk-free part.

The core (DEV-Core, core/ui_port/conn_port.py) connects two stations of this PoPT over the local interlink:
    command chan.connect(ch_id, dest_call, own_call, via=[], port_id=-1, local=True)
    query   local_stations() -> [{call, alias, cli, enabled, hidden, target}]
target: a local connect can reach the station (switched on, with a CLI). A refusal comes back as job_done error.
The dialog lists every other own station; one it cannot reach is marked ('no CLI', 'off'), never left out.
"""

LOCAL_PORT_ID = -1          # port_id of a local connect (the core refuses any other)
HIST_LOCAL = 'local'        # flag of a history entry made by a local connect


def station_label(st) -> str:
    """ 'ALIAS:CALL' or 'CALL' (core.routing.local_link.station_str) """
    call = str((st or {}).get('call', '') or '').upper()
    alias = str((st or {}).get('alias', '') or '').upper()
    return f'{alias}:{call}' if alias else call


def own_calls(stations) -> list:
    """ the calls a local connect may start from: every station of this PoPT (the core checks the rest) """
    out = []
    for st in stations or ():
        call = str((st or {}).get('call', '') or '').upper()
        if call and call not in out:
            out.append(call)
    return out


def local_targets(stations, own_call: str, no_cli: str, off: str) -> list:
    """ [(label, call)] of the stations a local connect from own_call may name: all of them. R83-1 C6
    (KOORDINATION>CORE-346): the chosen own station too - the core connects it to itself with the next free SSID
    of the call as sender (core/routing/local_link.connect_outgoing); before it was left out.
    Not reachable ones keep their place and get a mark: off (switched off) or no_cli (no CLI). """
    out = []
    for st in stations or ():
        st = st or {}
        call = str(st.get('call', '') or '').upper()
        if not call:
            continue
        label = station_label(st)
        if not st.get('enabled', True):
            label = f'{label} {off}'
        elif not st.get('target', False):
            label = f'{label} {no_cli}'
        out.append((label, call))
    return out


def first_target(stations, own_call: str):
    """ the call of the first station a local connect from own_call can reach - another one first, else the own
    station itself (R83-1 C6), else None """
    own = str(own_call or '').upper()
    itself = None
    for st in stations or ():
        call = str((st or {}).get('call', '') or '').upper()
        if call and st.get('target', False) and st.get('enabled', True):
            if call != own:
                return call
            itself = call
    return itself


def hist_key(dest_call: str, word: str) -> str:
    """ the history key of a local connect: 'MD2BOX (LOCAL)' - upper case like the typed keys (the dialog looks
    an entry up with the upper-cased text), never the same as a typed path """
    return f'{str(dest_call or "").upper()} ({str(word or "").upper()})'


def hist_entry(own_call: str, dest_call: str, key: str) -> dict:
    """ a history entry (guiNewConnWin.getNew_ConnHistory) with the local flag; SSID 0: own_call is the station """
    return {'own_call': str(own_call or '').upper(), 'ssid': 0, 'dest_call': str(dest_call or '').upper(),
            'address_str': str(key), 'port_id': LOCAL_PORT_ID, HIST_LOCAL: True}


def is_local(ent) -> bool:
    return isinstance(ent, dict) and ent.get(HIST_LOCAL) is True
