"""
Beacon part of the TNB import (umstieg TNN -> PoPT, DEV-Scheduler for DEV-NetRom's core/routing/tnb_import):
TheNetNode text beacons -> proposals for PoPT beacon tasks (POPT_CFG beacon_tasks, Settings -> Beacons).

TNN (onlhelp, BEACON):
  BEACON <port> = <text>                          text of the port's beacon ('BEACON <port> =' removes it)
  BEACON <port> <min> <metric> <dest> [via ...]   beacon on, every <min> minutes to <dest>; 0 min = off.
                                                  metric 0 = text only, 1 = + metric, 2 = + STAT,
                                                  3 = status beacon (stays in the routing import)
A port's last line wins, like TNN. The text and the switch line may come in any order.

One proposal per TNN port that has a text: a beacon task (getNew_BEACON_cfg) of type 'Text' with
port (port_map), own call (node call), destination, via, text and an interval plan (repeat_min).
It is switched on only if the TNB switches the beacon on with metric 0..2; a text without a switch
line, a switch with 0 minutes and a port whose switch line is the status beacon give a proposal
that is switched off (the text is kept, nothing is sent by surprise). The metric/STAT part of TNN
has no counterpart in PoPT: noted. Nothing is changed here: the caller shows the proposals and the
sysop decides (merge_beacon_tasks() adds them to the existing list). Tk-free, no file access.
"""
import copy

from cfg.default_config import getNew_BEACON_cfg
from schedule.popt_sched import getNew_schedule_config

TAKEN, MANUAL_ROW, IGNORED, ERROR = 'taken', 'manual', 'ignored', 'error'     # as core/routing/tnb_import
TARGET = 'beacon_tasks'
WHERE = 'Einstellungen → Baken: Vorschlag prüfen und übernehmen'
TNN_DEFAULT_MIN = 10            # TNN: default interval of a beacon
STATUS_METRIC = 3
MAX_TEXT = 1024                 # longer texts are cut (a beacon is a few UI frames, not a file)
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
        entry['text'] = text[:MAX_TEXT] or None
        if not text:
            return IGNORED, TARGET, 'Bakentext entfernt'
        return TAKEN, TARGET, _note('Vorschlag Baken-Task (Text)', port_note)
    if len(args) < 4 or not args[1].isdigit() or not args[2].isdigit():
        raise ValueError('BEACON <port> <min> <metric> <ziel> [via ...] oder BEACON <port> = <text>')
    minutes, metric = int(args[1]), int(args[2])
    dest = args[3].upper()
    via = [w.upper() for w in args[4:] if w.upper() not in _VIA_WORDS]
    entry['switch'] = dict(minutes=minutes, metric=metric, dest=dest, via=via)
    if minutes == 0:
        return TAKEN, TARGET, _note('Bake aus (0 min): Vorschlag ausgeschaltet', port_note)
    return TAKEN, TARGET, _note(f'Vorschlag Baken-Task: alle {minutes} min an {dest}', port_note)


def note_status_port(state: dict, num: int, tnn_port: int, port_id: int, port_note: str = ''):
    """ the routing import took a status beacon line (metric 3) of this port """
    entry = _entry(state, tnn_port, port_id, port_note)
    entry['switch'] = dict(minutes=0, metric=STATUS_METRIC, dest='', via=[])
    entry['lines'].append(num)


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
        minutes, enabled = TNN_DEFAULT_MIN, False
        if switch is None:
            notes.append('in der TNB nicht eingeschaltet: Vorschlag ausgeschaltet')
            beacon['dest_call'] = 'QST'
        elif switch['metric'] == STATUS_METRIC:
            notes.append('Port hat bei TNN die Status-Bake (im Routing übernommen): Textbake ausgeschaltet')
            beacon['dest_call'] = 'QST'
        else:
            beacon['dest_call'] = switch['dest'] or 'QST'
            beacon['via_calls'] = list(switch['via'])
            if switch['minutes'] > 0:
                minutes, enabled = switch['minutes'], True
            else:
                notes.append('in der TNB ausgeschaltet (0 min): Vorschlag ausgeschaltet')
            if switch['metric'] in (1, 2):
                notes.append('Metric/STAT-Teil der TNN-Bake gibt es in PoPT nicht, nur der Text wird gesendet')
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
