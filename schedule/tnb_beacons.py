"""
Beacon part of the TNB import (umstieg TNN -> PoPT, DEV-Scheduler for DEV-NetRom's core/routing/tnb_import):
TheNetNode text beacons -> proposals for PoPT beacon tasks (POPT_CFG beacon_tasks, Settings -> Beacons).

TNN 1.79cb (beacon server and BEACON command, read in the source by DEV-NetRom, NETROM>SCHEDULER-1):
  BEACON <port> = <text>                          text of the port's beacon ('=' alone or a text starting
                                                  with '.' removes it; at most 79 characters)
  BEACON <port> <min> <metric> <dest> [via ...]   every <min> minutes the text goes as UI to <dest> (with the
                                                  digis, PID F0); 0 min = off; no text = nothing is sent.
                                                  The text beacon does not depend on the metric: with
                                                  metric 3 the status beacon goes in addition (PAR
                                                  Statusbake, to STATUS; routing import), 1/2 add telemetry
                                                  PoPT does not have. Default: dest QST, 0 min, no text.
The TNB dump writes 'BEACON n = text' and then 'BEACON n <min> <metric> <dest> via D1 D2*' for every port;
the via word is dropped (any case), a '*' (digi already repeated) is cut off. A port's last line wins.

One proposal per TNN port that has a text: a beacon task (getNew_BEACON_cfg) of type 'Text' with port
(port_map), own call (node call), destination, via, text and an interval plan (repeat_min). It is on when
the TNB sends it (interval > 0), else off with a note (interval PROPOSAL_MIN then). Nothing is changed here:
the caller shows the proposals and the sysop decides (merge_beacon_tasks() adds them to the existing list).
Tk-free, no file access.
"""
import copy

from cfg.default_config import getNew_BEACON_cfg
from schedule.popt_sched import getNew_schedule_config

TAKEN, MANUAL_ROW, IGNORED, ERROR = 'taken', 'manual', 'ignored', 'error'     # as core/routing/tnb_import
TARGET = 'beacon_tasks'
WHERE = 'Einstellungen → Baken: Vorschlag prüfen und übernehmen'
PROPOSAL_MIN = 10               # PoPT's interval for a proposal that is off (TNN has none: 0 = off)
STATUS_METRIC = 3
MAX_TEXT = 79                   # TNN beacon text limit
_VIA_WORDS = ('V', 'VIA')


def new_state(node_call: str = '') -> dict:
    """ collector for one TNB: {tnn_port: {'text', 'switch', 'port_id', 'port_note', 'lines'}} """
    return dict(ports={}, node_call=str(node_call or '').strip().upper())


def _entry(state, tnn_port: int, port_id: int, port_note: str) -> dict:
    return state['ports'].setdefault(tnn_port, dict(text=None, switch=None, port_id=port_id,
                                                    port_note=port_note, lines=[]))


def import_line(state: dict, num: int, line: str, args: list, port_id: int, port_note: str = ''):
    """ one BEACON line that is not taken by the routing import (no status beacon on).
    -> (status, target, note) for the report row of the caller; raises ValueError on bad input """
    if not args:
        raise ValueError('BEACON ohne Port')
    tnn_port = int(args[0])
    rest = line.split(None, 2)[2] if len(line.split(None, 2)) > 2 else ''
    entry = _entry(state, tnn_port, port_id, port_note)
    entry['lines'].append(num)
    if rest.startswith('='):
        text = rest[1:].strip()
        if not text or text.startswith('.'):
            entry['text'] = None
            return IGNORED, TARGET, 'Bakentext entfernt'
        entry['text'] = text[:MAX_TEXT]
        note = f'auf {MAX_TEXT} Zeichen gekürzt (TNN-Grenze)' if len(text) > MAX_TEXT else ''
        return TAKEN, TARGET, _note('Vorschlag Baken-Task (Text)', note, port_note)
    if len(args) < 4 or not args[1].isdigit() or not args[2].isdigit():
        raise ValueError('BEACON <port> <min> <metric> <ziel> [via ...] oder BEACON <port> = <text>')
    minutes, metric = int(args[1]), int(args[2])
    switch_line(state, tnn_port, minutes, metric, args[3], args[4:], port_id, port_note)
    if minutes == 0:
        return TAKEN, TARGET, _note('Bake aus (0 min): Vorschlag ausgeschaltet', port_note)
    return TAKEN, TARGET, _note(f'Vorschlag Baken-Task: alle {minutes} min an {args[3].upper().rstrip("*")}', port_note)


def switch_line(state: dict, tnn_port: int, minutes: int, metric: int, dest: str, via_words,
                port_id: int, port_note: str = ''):
    """ the switch line of a port (also the status beacon line the routing import takes) """
    entry = _entry(state, tnn_port, port_id, port_note)
    via = [w.upper().rstrip('*') for w in via_words if w.upper() not in _VIA_WORDS and w.rstrip('*')]
    entry['switch'] = dict(minutes=minutes, metric=metric, dest=str(dest or '').upper().rstrip('*'), via=via)


def note_status_port(state: dict, num: int, args: list, port_id: int, port_note: str = ''):
    """ the routing import took a status beacon line (metric 3) of this port: the text beacon of the
    port goes in addition (TNN sends both), to the destination of this line """
    tnn_port = int(args[0])
    switch_line(state, tnn_port, int(args[1]), int(args[2]), args[3], args[4:], port_id, port_note)
    _entry(state, tnn_port, port_id, port_note)['lines'].append(num)


def _note(*parts) -> str:
    return '; '.join(p for p in parts if p)


def finish(state: dict) -> list:
    """ -> [proposal]: {'tnn_port', 'lines', 'beacon': beacon task, 'notes': [text]} for every port with a text """
    own_call = state['node_call'] or 'NOCALL'
    result = []
    for tnn_port in sorted(state['ports']):
        entry = state['ports'][tnn_port]
        if not entry['text']:
            continue
        switch = entry['switch']
        notes = [entry['port_note']] if entry['port_note'] else []
        beacon = getNew_BEACON_cfg()
        beacon.update(port_id=entry['port_id'], own_call=own_call, text=entry['text'], typ='Text')
        minutes, enabled = PROPOSAL_MIN, False
        if switch is None:
            notes.append(f'in der TNB nicht eingeschaltet: Vorschlag ausgeschaltet ({PROPOSAL_MIN} min)')
            beacon['dest_call'] = 'QST'
        else:
            beacon['dest_call'] = switch['dest'] or 'QST'
            beacon['via_calls'] = list(switch['via'])
            if switch['minutes'] > 0:
                minutes, enabled = switch['minutes'], True
            else:
                notes.append(f'in der TNB aus (0 min): Vorschlag ausgeschaltet ({PROPOSAL_MIN} min)')
            if switch['metric'] == STATUS_METRIC and beacon['dest_call'] == 'STATUS':
                notes.append('Ziel STATUS war für die Status-Bake gedacht, die Textbake geht auch dorthin: Ziel prüfen')
        if own_call == 'NOCALL':
            notes.append('kein Knoten-Call bekannt: eigenes Call in der Bake eintragen')
        beacon['is_enabled'] = enabled
        beacon['scheduler_cfg'] = getNew_schedule_config(intervall=minutes)
        result.append(dict(tnn_port=tnn_port, lines=sorted(entry['lines']), beacon=beacon, notes=notes))
    return result


def _same(a: dict, b: dict) -> bool:
    keys = ('port_id', 'own_call', 'dest_call', 'text')
    return all(str(a.get(k, '')).upper() == str(b.get(k, '')).upper() for k in keys)


def merge_beacon_tasks(tasks: list, proposals: list) -> tuple:
    """ -> (new list, added, skipped): adds the beacons of the proposals to a copy of the beacon tasks;
    one with the same port, own call, destination and text is already there and is skipped """
    new = [copy.deepcopy(t) for t in list(tasks or [])]
    added, skipped = [], []
    for prop in proposals or []:
        beacon = copy.deepcopy(prop['beacon'] if 'beacon' in prop else prop)
        if any(_same(beacon, t) for t in new):
            skipped.append(beacon)
            continue
        new.append(beacon)
        added.append(beacon)
    return new, added, skipped


def sending_texts(proposals: list, tasks=None) -> list:
    """ -> [(path, text)] for the confirmation before applying (tnb_import.sending_changes): the beacons
    of the proposals that are on and not yet in the beacon tasks; texts German """
    _new, added, _skipped = merge_beacon_tasks(tasks, proposals)
    found = []
    for beacon in added:
        if beacon.get('is_enabled'):
            minutes = (beacon.get('scheduler_cfg') or {}).get('repeat_min', 0)
            via = f" via {' '.join(beacon['via_calls'])}" if beacon.get('via_calls') else ''
            found.append(('beacon_tasks', f"Text-Bake auf Port {beacon['port_id']} alle {minutes:g} min "
                                          f"an {beacon['dest_call']}{via}"))
    return found
