"""
PRIO 107 step 3 (DEV-Web/berichte/SKIZZE_MQTT_HA.md §3): Home Assistant MQTT discovery as pure functions.

    snap = {'version': '2.x', 'uptime_s': 10, 'connections': 1,
            'ports': [{'id': 0, 'name': 'VHF', 'up': True, 'connections': 1}],
            'sensors': [{'name': 'Temp1', 'kind': 'temperature', 'value': 21.5}],
            'alarms': {'dx': False, ...}, 'notices_open': 0}
    entities(snap, cfg, call) -> [Entity]; configs(...) -> {config topic: json}; states(...) -> {sub topic: text}

One device per PoPT (identifiers popt_<base call>). unique_id popt_<base>_<group>_<key> ([a-z0-9_]); config topic
<discovery_prefix>/<component>/popt_<base>/<group>_<key>/config; state topic <prefix>/<group>/<key>; availability
<prefix>/availability. Groups: status, ports, sensors, alarms; gpio_in (step 5, binary_sensor); notify (step 4)
and gpio_out (step 5, switch with command_topic <prefix>/cmd/gpio_out/<pin>, only pins poptGPIO.mqtt_gate shows
as switchable) only with mqtt_cfg.commands on; stations is not built.
SOLL 2 (SECURITY>WEB-58): no IPv4/IPv6 address and no host name leaves this module - names and text values are
cleaned (no_address); topic keys and unique_id never come from a free name: ports by their number, sensors by
a keyed hash of the name (sensor_key: 's' + 12 hex, mask_host of this installation), never in plain text.
A new data/host_mask.key (lost, new installation) gives every sensor a new id: Home Assistant shows new
entities, the old ones are cleared through discovery_sent.json (SECURITY>WEB-60 KANN A; for the manual).
Tk-free, standard library only.
"""
import json
import re

from cfg.log_helpers import mask_host
from cfg.mqtt_cfg import DEFAULT_DISCOVERY_PREFIX, base_call, clean_prefix, effective_prefix

GROUPS = ('status', 'ports', 'sensors', 'alarms', 'notify', 'gpio_in', 'gpio_out')
COMMAND_GROUPS = ('notify', 'gpio_out')             # only with mqtt_cfg.commands on
ALARMS = ('dx', 'conn', 'pms', 'aprs', 'sysop', 'fwd')      # automation/rules.ALARMS
NAME_MAX = 40
TEXT_MAX = 64
KEY_MAX = 40

_IPV4 = re.compile(r'(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])')
_IPV6 = re.compile(r'(?i)(?<![0-9a-z:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?:%[0-9a-z]+)?(?![0-9a-z:])')
# a host name: two or more labels and a top level of letters only (versions like 2.127.88 are no host)
_HOST = re.compile(r'(?i)(?<![A-Za-z0-9._-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?![A-Za-z0-9_-])')
_CTRL = re.compile(r'[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]')
_SLUG = re.compile(r'[^a-z0-9]+')
ADDRESS_MARK = '…'

# sensor kind (automation/sensors.py) -> (device_class, unit, state_class)
SENSOR_KINDS = {
    'temperature': ('temperature', '°C', 'measurement'),
    'pressure':    ('atmospheric_pressure', 'hPa', 'measurement'),
    'humidity':    ('humidity', '%', 'measurement'),
    'percent':     (None, '%', 'measurement'),
    'load':        (None, None, 'measurement'),
    'duration':    ('duration', 's', None),
    'level':       (None, None, 'measurement'),
    'text':        (None, None, None),
}


def no_address(text, max_len: int = NAME_MAX) -> str:
    """ text for a name or a text value: control/bidi characters and IPv4/IPv6 addresses replaced, length limited """
    text = _CTRL.sub('', str(text if text is not None else ''))
    text = _HOST.sub(ADDRESS_MARK, _IPV6.sub(ADDRESS_MARK, _IPV4.sub(ADDRESS_MARK, text)))
    text = ' '.join(text.split())
    return text if len(text) <= max_len else text[:max_len - 1] + '…'


def slug(text) -> str:
    """ [a-z0-9_] key, never empty """
    out = _SLUG.sub('_', str(text or '').lower()).strip('_')[:KEY_MAX].strip('_')
    return out or 'x'


def sensor_key(name) -> str:
    """ the topic key of a sensor: 's' + 12 hex of two keyed hashes (mask_host, installation key) of its name -
        stable for one name, the same name gives the same entity, nothing of the name in plain text """
    name = str(name if name is not None else '')
    return 's' + mask_host('sensor1|' + name)[5:] + mask_host('sensor2|' + name)[5:]


def node_id(call) -> str:
    return 'popt_' + slug(base_call(call) or 'popt')


class Entity:
    __slots__ = ('group', 'key', 'component', 'name', 'extra', 'state')

    def __init__(self, group, key, component, name, state, **extra):
        """ key: a fixed word or a number, never a free name (SECURITY>WEB-58) """
        self.group, self.key, self.component = group, slug(key), component
        self.name, self.state, self.extra = no_address(name), state, extra

    @property
    def sub(self) -> str:
        return '{}/{}'.format(self.group, self.key)


def _on(value) -> str:
    return 'ON' if value else 'OFF'


def _number(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return round(value, 3) if isinstance(value, float) else value
    return None


def _status(snap) -> list:
    return [
        Entity('status', 'online', 'binary_sensor', 'Online', 'ON', device_class='connectivity'),
        Entity('status', 'version', 'sensor', 'Version', no_address(snap.get('version'), TEXT_MAX),
               entity_category='diagnostic'),
        Entity('status', 'uptime', 'sensor', 'Uptime', _number(snap.get('uptime_s')), device_class='duration',
               unit_of_measurement='s', entity_category='diagnostic'),
        Entity('status', 'connections', 'sensor', 'Connections', _number(snap.get('connections')) or 0,
               state_class='measurement'),
    ]


def _ports(snap) -> list:
    out = []
    for port in snap.get('ports') or []:
        try:
            pid = int(port.get('id'))
        except (TypeError, ValueError, AttributeError):
            continue
        label = 'Port {} {}'.format(pid, no_address(port.get('name'), 24)).strip()
        out.append(Entity('ports', 'port{}'.format(pid), 'sensor', label, 'up' if port.get('up') else 'down',
                          icon='mdi:antenna'))
        out.append(Entity('ports', 'port{}_conns'.format(pid), 'sensor', label + ' connections',
                          _number(port.get('connections')) or 0, state_class='measurement'))
    return out


def _sensors(snap) -> list:
    out, seen = [], set()
    for item in snap.get('sensors') or []:
        if not isinstance(item, dict):
            continue
        key = sensor_key(item.get('name'))
        if key in seen:
            continue
        seen.add(key)
        kind = item.get('kind') if item.get('kind') in SENSOR_KINDS else 'text'
        device_class, unit, state_class = SENSOR_KINDS[kind]
        value = item.get('value')
        state = no_address(value, TEXT_MAX) if kind == 'text' else _number(value)
        if value is None:
            state = None
        extra = {k: v for k, v in (('device_class', device_class), ('unit_of_measurement', unit),
                                   ('state_class', state_class)) if v}
        out.append(Entity('sensors', key, 'sensor', item.get('name'), state, **extra))
    return out


def _alarms(snap) -> list:
    alarms = snap.get('alarms') if isinstance(snap.get('alarms'), dict) else {}
    out = [Entity('alarms', name, 'binary_sensor', 'Alarm ' + name, _on(alarms.get(name))) for name in ALARMS]
    out.append(Entity('alarms', 'notices_open', 'sensor', 'Security notices open',
                      _number(snap.get('notices_open')) or 0, state_class='measurement'))
    return out


def _notify(_snap) -> list:
    """ HA notify entity: its text arrives on <prefix>/cmd/notify (mqtt_client/commands.py, 'MQTT:' mark) """
    return [Entity('notify', 'sysop', 'notify', 'Sysop message', None, command_sub='cmd/notify')]


def _gpio_name(item) -> str:
    return no_address(item.get('name'), 24) or 'GPIO {}'.format(item['pin'])


def _gpio_in(snap) -> list:
    """ step 5: inputs of the GPIO page as binary_sensor (pin list of mqtt_client/gpio_bridge.py) """
    return [Entity('gpio_in', 'pin{}'.format(p['pin']), 'binary_sensor', _gpio_name(p),
                   None if p.get('value') is None else _on(p['value']))
            for p in snap.get('gpio') or [] if isinstance(p, dict) and not p.get('out')]


def _gpio_out(snap) -> list:
    """ step 5: only outputs that poptGPIO.mqtt_gate shows as switchable (mqtt_switch, mqtt_max_s, no conflict) """
    return [Entity('gpio_out', 'pin{}'.format(p['pin']), 'switch', _gpio_name(p),
                   None if p.get('on') is None else _on(p['on']),          # away from rest (DIREWOLF>WEB-4)
                   command_sub='cmd/gpio_out/{}'.format(p['pin']), keep_state=True, icon='mdi:electric-switch')
            for p in snap.get('gpio') or []
            if isinstance(p, dict) and p.get('out') and p.get('switchable') is True]


_BUILDERS = {'status': _status, 'ports': _ports, 'sensors': _sensors, 'alarms': _alarms, 'notify': _notify,
             'gpio_in': _gpio_in, 'gpio_out': _gpio_out}


def enabled_groups(cfg: dict) -> list:
    groups = (cfg or {}).get('entities') or {}
    on = [g for g in GROUPS if groups.get(g) is True]
    return [g for g in on if g not in COMMAND_GROUPS or (cfg or {}).get('commands') is True]


def entities(snap: dict, cfg: dict) -> list:
    out = []
    for group in enabled_groups(cfg):
        out.extend(_BUILDERS[group](snap or {}))
    return out


def device(call, version) -> dict:
    base = base_call(call)
    return {'identifiers': [node_id(call)], 'name': no_address('PoPT ' + base if base else 'PoPT'),
            'model': 'PoPT', 'manufacturer': 'PoPT', 'sw_version': no_address(version, TEXT_MAX)}


def config_topic(cfg: dict, call, ent: Entity) -> str:
    prefix = clean_prefix((cfg or {}).get('discovery_prefix')) or DEFAULT_DISCOVERY_PREFIX   # KANN 3: twice
    return '{}/{}/{}/{}_{}/config'.format(prefix, ent.component, node_id(call), ent.group, ent.key)


def configs(snap: dict, cfg: dict, call, version) -> dict:
    """ {config topic: json payload} of every entity of the switched-on groups ({} with discovery off) """
    if not (cfg or {}).get('discovery'):
        return {}
    prefix = effective_prefix(cfg, call)
    dev = device(call, version)
    nid = node_id(call)
    out = {}
    for ent in entities(snap, cfg):
        payload = {'name': ent.name, 'unique_id': '{}_{}_{}'.format(nid, ent.group, ent.key),
                   'state_topic': '{}/{}'.format(prefix, ent.sub),
                   'availability_topic': '{}/availability'.format(prefix),
                   'payload_available': 'online', 'payload_not_available': 'offline', 'device': dev}
        payload.update(ent.extra)
        command_sub = payload.pop('command_sub', None)
        keep_state = payload.pop('keep_state', False)
        if command_sub:
            if not keep_state:
                del payload['state_topic']
            payload['command_topic'] = '{}/{}'.format(prefix, command_sub)
        out[config_topic(cfg, call, ent)] = json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                                       ensure_ascii=False)
    return out


def states(snap: dict, cfg: dict) -> dict:
    """ {sub topic: text} of the current values; an unknown value is left out (HA keeps 'unknown') """
    return {ent.sub: str(ent.state) for ent in entities(snap, cfg) if ent.state is not None}


def at_once(sub: str) -> bool:
    """ states sent at once on a change (ports, alarms, GPIO); the rest at the interval """
    return sub.startswith(('ports/', 'alarms/', 'gpio_in/', 'gpio_out/'))
