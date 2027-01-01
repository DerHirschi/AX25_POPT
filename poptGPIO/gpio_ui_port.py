"""
S2 facade area 'gpio' (Fern-GUI, R56, KOORDINATION>CONFIG-76): what the GPIO settings page and its pin setup window
read from the running GPIO part and have it do (core/ui_port/REGISTRIEREN.md). All admin and local only, except
the read-only gpio.remote_sensors and gpio.live (R83 GCV-29).

    gpio.state            query: {device: a GPIO device runs, backend: its info text, levels: {pin: physical level
                          (bool) | None} of the pins set up in gpio_cfg - from the hardware thread's snapshot,
                          errors: {pin: 'read' | 'write'} of the alarm pins the rule core stopped (L11)}
    gpio.pin_val(pin)     query: the logical value of a set up pin from the snapshot, None (unknown / not set up)
    gpio.pin_live(pin)    query, slow (R72 remote GPIO): 'gpio', the ALT function or None (not known)
    gpio.remote_sensors   query (R72 #6, frame "Remote GPIO"; R83 GCV-29: also from the network, read only): {'sensors': [{name, kind, value, released, pin}] of
                          every store value PRP may offer (sensor_kind), 'max': NSENS_MAX, 'onewire_pins': [BCM]
                          | None (1-Wire in use, pins not known)} - the GUI never reads the store itself
    gpio.live             snapshot (R83 GCV-29, admin, also from the network, read only, every LIVE_S): {'levels': {pin:
                          level | None}, 'errors': {pin: kind}, 'w1': {sensor name: [°C | None, status, reason]}} -
                          the GPIO page and the 1-Wire page follow it without asking (snapshot_changed)
    gpio.check_pin(pin)   query, slow (asks the hardware thread, up to 2 s): [[kind, detail]] why taking the pin may
                          break a bus or a device ('bus', 'alt', 'busy'); [] if nothing is known against it
    gpio.init_pin(pin_conf)   command, slow: sets up one new pin (pin setup window); JobFailed if the hardware
                              thread refused it or the pin is set up already
    gpio.reinit           command: the GPIO part takes the stored gpio_cfg in its next round (settings "Save")

Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot

PIN_MAX = 64            # BCM numbers of the boards PoPT knows stay well below


def _gpio(core):
    get = getattr(core, 'get_GPIO', None)
    return get() if callable(get) else None


def _running(core):
    gpio = _gpio(core)
    if gpio is None:
        raise JobFailed('no GPIO device')
    return gpio


def _pin(pin) -> int:
    if not 0 < pin <= PIN_MAX:
        raise ValueError(f'pin: 1..{PIN_MAX}')
    return pin


def configured_pins(gpio_cfg) -> list:
    """ pin numbers set up in the settings (pin_<n> entries with a pin number), sorted (as gui/settings/gpio_model
    shows them; here, so that the core needs nothing of the GUI) """
    out = []
    for name, cfg in dict(gpio_cfg or {}).items():
        try:
            pin = int((cfg or {}).get('pin', 0)) if str(name).startswith('pin_') else 0
        except (TypeError, ValueError, AttributeError):
            pin = 0
        if pin:
            out.append(pin)
    return sorted(out)


def _errors(core) -> dict:
    get = getattr(core, 'get_automation', None)
    man = get() if callable(get) else None
    errors = getattr(man, 'gpio_errors', None)
    try:
        got = errors() if callable(errors) else {}
    except Exception:       # display only (gpio_model.pin_errors did the same): the page shows no error column
        return {}
    return {int(pin): str(kind) for pin, kind in dict(got or {}).items()}


def _levels(gpio) -> dict:
    """ {pin: physical level | None} of the pins set up, from the hardware thread's snapshot (no hardware access) """
    from cfg.popt_config import POPT_CFG
    levels = {}
    level = getattr(gpio, 'get_pin_level', None)
    for pin in configured_pins(POPT_CFG.get_gpio_cfg()):
        value = level(pin) if callable(level) else None
        levels[int(pin)] = None if value is None else bool(value)
    return levels


LIVE_S = 1.0                # gpio.live: built at most this often (the hardware thread's snapshot, the sensor store)
W1_PREFIX = '1wire-'


def _w1_live(store=None) -> dict:
    """ {sensor name: [°C | None, status, reason]} of the 1-Wire values in the sensor store """
    if store is None:
        from automation.sensors import STORE as store
    out = {}
    for name in store.names():
        if not name.startswith(W1_PREFIX):
            continue
        rd = store.get(name)
        if rd is None:
            continue
        value = store.value(name)
        value = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
        out[name] = [value, str(rd.status), str(getattr(rd, 'reason', '') or '')]
    return out


@snapshot('gpio.live', role='admin', local_only=False, refresh_s=LIVE_S)
def _live(core):
    """ R83 GCV-29: pin levels, alarm pin errors and 1-Wire values for the pages that follow the core live """
    gpio = _gpio(core)
    return {'levels': {} if gpio is None else _levels(gpio), 'errors': _errors(core), 'w1': _w1_live()}


@query('gpio.state', role='admin', local_only=True)
def _state(core):
    """ the GPIO device (there or not, backend), the levels of the pins set up in the settings, alarm pin errors """
    gpio = _gpio(core)
    if gpio is None:
        return {'device': False, 'backend': '', 'levels': {}, 'errors': _errors(core)}
    levels = _levels(gpio)
    info = getattr(gpio, 'get_backend_info', None)
    return {'device': True, 'backend': str(info() if callable(info) else ''), 'levels': levels,
            'errors': _errors(core)}


@query('gpio.pin_val', role='admin', args={'pin': int}, local_only=True)
def _pin_val(core, pin):
    """ logical value of a set up pin (snapshot of the hardware thread); None if unknown or not set up """
    gpio = _gpio(core)
    if gpio is None:
        return None
    try:
        value = gpio.get_pin_val(pin_id=_pin(pin))
    except IOError:
        return None
    return None if value is None else bool(value)


@query('gpio.check_pin', role='admin', args={'pin': int}, local_only=True, slow=True)
def _check_pin(core, pin):
    """ [[kind, detail]] why taking the pin may break something (asks the hardware thread); [] without a device """
    gpio = _gpio(core)
    check = getattr(gpio, 'check_pin', None)
    if not callable(check):
        return []
    return [[str(kind), str(detail)] for kind, detail in (check(_pin(pin)) or ())]


@query('gpio.pin_live', role='admin', args={'pin': int}, local_only=True, slow=True)
def _pin_live(core, pin):
    """ R72 remote GPIO (frame "Remote GPIO", remote_gpio.release_problems live=): what the kernel shows for the
        pin now - 'gpio', its ALT function ('a0 PWM0'), None = not known (no device, no pinctrl) """
    gpio = _gpio(core)
    live = getattr(gpio, 'pin_live', None)
    return live(_pin(pin)) if callable(live) else None


@query('gpio.remote_sensors', role='admin', local_only=False)
def _remote_sensors(core, store=None):
    """ R72 #6 (GUI-2): the sensors of the store that may be released for remote GPIO and their release as
        remote_gpio.released_sensors reads it. R83 GCV-29: also from the network (the remote GUI saw 'no sensors'),
        read only - releasing stays at the core's computer (net_admin.gpio_local_only_hits); reads the store and the firmware config, no hardware.
        pin: the BCM pin of the release (PIN_NONE 255: none). Values as numbers (display only) """
    from cfg.popt_config import POPT_CFG
    from poptGPIO.remote_gpio import SENSORS_KEY, onewire_pins, sensor_kind
    from prp.prp_gpio import proto as P
    if store is None:
        from automation.sensors import STORE as store
    gpio_cfg = POPT_CFG.get_gpio_cfg() or {}
    raw = gpio_cfg.get(SENSORS_KEY)
    raw = raw if isinstance(raw, dict) else {}
    out = []
    for name in sorted(set(store.names()) | set(map(str, raw))):
        kind = sensor_kind(name)
        if kind is None:
            continue
        entry = raw.get(name)
        released = entry is True or (isinstance(entry, dict) and entry.get('remote_read') is True)
        pin = entry.get('pin') if isinstance(entry, dict) else None
        pin = pin if type(pin) is int and 0 <= pin < P.PIN_COUNT else P.PIN_NONE
        value = store.value(name)
        value = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
        out.append({'name': name, 'kind': kind, 'value': value, 'released': bool(released), 'pin': pin})
    one = onewire_pins(POPT_CFG)
    return {'sensors': out, 'max': P.NSENS_MAX, 'onewire_pins': None if one is None else sorted(one)}


TIMER_MAX = 86400       # task timer, blink, hold timer: seconds, at most a day
TASK_NAME_MAX = 64


def _int(name, value, low, high) -> int:
    if type(value) is not int or not low <= value <= high:      # a bool or '5' / 5.7 is no int here
        raise ValueError(f'{name}: int {low}..{high}')
    return value


def pin_conf_checked(pin_conf: dict) -> dict:
    """ the pin config of gpio.init_pin, strictly checked (SECURITY>KOORDINATION-274 S1, fail-closed): only the keys
    of a new pin config, each of its own type and range; missing ones get the defaults of a new pin. A wrong
    direction or value would drive an output of real hardware: anything else is a ValueError, nothing is set up. """
    from cfg.default_config import getNew_gpio_pin_cfg
    unknown = set(pin_conf) - set(getNew_gpio_pin_cfg(1)[1])
    if unknown:
        raise ValueError(f"pin_conf: unknown keys {sorted(map(str, unknown))}")
    if 'pin' not in pin_conf:
        raise ValueError('pin_conf: pin missing')
    pin = _pin(_int('pin', pin_conf['pin'], 1, PIN_MAX))
    conf = getNew_gpio_pin_cfg(pin)[1]
    for key in ('pin_dir_in',):
        if key in pin_conf:
            if type(pin_conf[key]) is not bool:
                raise ValueError(f'{key}: bool')
            conf[key] = pin_conf[key]
    if 'value' in pin_conf:
        if pin_conf['value'] is not None and type(pin_conf['value']) is not bool:
            raise ValueError('value: True, False or None')
        conf['value'] = pin_conf['value']
    if 'polarity_high' in pin_conf:
        conf['polarity_high'] = _int('polarity_high', pin_conf['polarity_high'], 0, 1)
    for key in ('task_timer', 'blink', 'hold_timer'):
        if key in pin_conf:
            conf[key] = _int(key, pin_conf[key], 0, TIMER_MAX)
    if 'task_name' in pin_conf:
        name = pin_conf['task_name']
        if type(name) is not str or len(name) > TASK_NAME_MAX or not name.isprintable():
            raise ValueError(f'task_name: text, at most {TASK_NAME_MAX} characters')
        conf['task_name'] = name
    return conf


@command('gpio.init_pin', role='admin', slow=True, local_only=True, args={'pin_conf': dict})
def _init_pin(core, pin_conf):
    """ sets up one new pin (pin setup window); the hardware thread does it, up to 2 s. Only a strictly checked
    copy of pin_conf reaches the GPIO part (pin_conf_checked). """
    conf = pin_conf_checked(pin_conf)
    from cfg.popt_config import POPT_CFG
    from poptGPIO.edge_service import dcd_users
    try:
        dcd = dcd_users(conf['pin'], POPT_CFG.get_port_CFGs())      # P99 B: refused, with the reason
    except Exception:       # not readable: init_pin checks again and logs it (the automation keeps its priority)
        dcd = []
    if dcd:
        raise JobFailed(f"pin {conf['pin']}: DCD input of {', '.join(dcd)}")
    if not _running(core).init_pin(pin_conf=conf):
        raise JobFailed(f"pin {conf['pin']}: not set up (see the log)")


@command('gpio.reinit', role='admin', local_only=True, key='')
def _reinit(core):
    """ the GPIO part takes the stored pin configuration in its next round """
    _running(core).reinit_gpio()
