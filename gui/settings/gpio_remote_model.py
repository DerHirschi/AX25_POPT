"""
R72 PRIO 106 (sketch SKIZZE_FERN_GPIO.md 1 and 7, PRP_GPIO.md 5 and 6): the frame "Remote GPIO" of the settings page
GPIO (gui/settings/guiGPIO_Settings.py) - Tk-free.

Per pin entry of gpio_cfg the releases for remote GPIO (remote_read, remote_set, remote_max_s, remote_pulse_ms,
remote_name) and for MQTT (mqtt_read, mqtt_switch, mqtt_max_s, mqtt_name), read fail closed as the GPIO side reads
them (poptGPIO.remote_gpio.remote_pin_cfg, poptGPIO.mqtt_gate.mqtt_pin_cfg). The global switch is
prp_cfg['ui_gpio_enabled'].

    pins(gpio_cfg)                      [(entry name, BCM)] of the pin entries, by BCM
    form_of(pin_conf)                   the form values of one entry (numbers as text)
    check(form, bcm, old, remote)       (values, errors): errors [(field, text key, args)]
    merged(pin_conf, values)            the new entry: the old one with the values (taken_despite and the rest kept)
    problems(...)                       (pending, reasons of remote_set, reasons of mqtt_switch)
    why_text(reasons, get)              the reasons as one line

Why remote_set may not be ticked: remote_gpio.release_problems. Its inputs of the core's computer come from the
facade: live from the slow query gpio.pin_live (LIVE_PENDING until it answered, the window asks it
asynchronously), the Dire Wolf pins from the slow query ext.dw_gpio_pins (None until then). While an answer is
missing the reasons that depend on it are not known yet: pending True, nothing is refused for them.
From the remote GUI only closing is possible (core rule core/ui_port/net_admin.gpio_local_only_hits): switching a
release on, raising a limit and taken_despite are refused; switching off and lowering stay open.
"""
from collections.abc import Mapping

from poptGPIO.edge_service import LIVE_GPIO
from poptGPIO.mqtt_gate import MQTT_PIN_DEFAULTS, mqtt_pin_cfg
from poptGPIO.remote_gpio import REMOTE_PIN_DEFAULTS, U16 as U16_MAX, USUAL_BUS_PINS, clean_name, \
    release_problems, remote_pin_cfg

NAME_MAX = 8                        # bytes of a LIST name (prp.prp_gpio.proto.NAME_MAX; the test compares them)

LIVE_PENDING = object()             # gpio.pin_live asked, no answer yet
SWITCHES = ('remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch')
NUMBERS = ('remote_max_s', 'remote_pulse_ms', 'mqtt_max_s')
NAMES = ('remote_name', 'mqtt_name')
KEYS = SWITCHES + NUMBERS + NAMES
DEFAULTS = dict(REMOTE_PIN_DEFAULTS, **MQTT_PIN_DEFAULTS)
FIELD_KEY = {'remote_max_s': 'rg_s_max_on', 'remote_pulse_ms': 'rg_s_max_pulse', 'mqtt_max_s': 'rg_s_mqtt_max',
             'remote_name': 'rg_s_name', 'mqtt_name': 'rg_s_mqtt_name'}
ZERO_UNLIMITED = ('remote_max_s',)  # 0 = no limit; remote_pulse_ms / mqtt_max_s 0 = closed

# reasons of release_problems -> text key (a reason with ': ' or 'port <n>' gets its rest as argument)
WHY_KEYS = {'pin': 'rg_s_why_pin', 'no_read': 'rg_s_why_no_read', 'no_rest': 'rg_s_why_no_rest',
            'id_eeprom': 'rg_s_why_id_eeprom', 'alt': 'rg_s_why_alt', 'busy': 'rg_s_why_busy',
            'unknown': 'rg_s_why_unknown', 'onewire': 'rg_s_why_onewire', 'not_set_up': 'rg_s_why_not_set_up',
            'input': 'rg_s_why_input', 'task': 'rg_s_why_task', 'popt_gpio': 'rg_s_why_popt_gpio',
            'dire_wolf': 'rg_s_why_dire_wolf', 'port': 'rg_s_why_port', 'bus': 'rg_s_why_bus',
            'mqtt_no_read': 'rg_s_why_mqtt_no_read'}
LIVE_REASONS = ('unknown', 'alt')   # depend on gpio.pin_live


def pins(gpio_cfg) -> list:
    """ [(entry name, BCM)] of the pin entries ('pin_<n>' with an int pin), by BCM; another shape: none """
    out = []
    for name, conf in (gpio_cfg.items() if isinstance(gpio_cfg, Mapping) else ()):
        if not str(name).startswith('pin_') or not isinstance(conf, Mapping):
            continue
        pin = conf.get('pin')
        if type(pin) is int:
            out.append((str(name), pin))
    return sorted(out, key=lambda item: (item[1], item[0]))


def form_of(pin_conf) -> dict:
    """ the form of one entry, read fail closed (only exactly True releases, an unreadable number is the default) """
    rem, mq = remote_pin_cfg(pin_conf), mqtt_pin_cfg(pin_conf)
    form = dict(rem, **mq)
    for key in NUMBERS:
        form[key] = str(form[key])
    return form


def _number(text):
    text = str(text if text is not None else '').strip()
    if not text.isdigit():
        return None
    value = int(text)
    return value if value <= U16_MAX else None


def _limit(key, value):
    return float('inf') if value == 0 and key in ZERO_UNLIMITED else value


def raised(key, was, now) -> bool:
    """ now opens more than was (0 of remote_max_s: no limit) """
    return _limit(key, now) > _limit(key, was)


def check(form, bcm, old, remote=False) -> tuple:
    """ (values {key: value}, errors [(field, text key, args)]) of one pin's form. old: the stored entry (its values
        read fail closed); remote: the window's client is not the local one - only closing """
    was = form_of(old)
    values, errors = {}, []
    for key in SWITCHES:
        values[key] = bool(form.get(key))
    for key in NUMBERS:
        value = _number(form.get(key))
        if value is None:
            errors.append((key, 'rg_s_err_number', (bcm,)))
            value = _number(was[key])
        values[key] = value
    for key in NAMES:
        text = str(form.get(key) or '').strip()
        name = clean_name(text)
        if name != text or len(name.encode('utf-8')) > NAME_MAX:
            errors.append((key, 'rg_s_err_name', (bcm, NAME_MAX)))
        values[key] = name
    if values['remote_set'] and not values['remote_read']:
        errors.append(('remote_set', 'rg_s_err_set_read', (bcm,)))
    if values['mqtt_switch'] and not values['mqtt_read']:
        errors.append(('mqtt_switch', 'rg_s_err_mqtt_read', (bcm,)))
    if values['mqtt_switch'] and not values['mqtt_max_s']:
        errors.append(('mqtt_max_s', 'rg_s_err_mqtt_max', (bcm,)))
    if remote:
        for key in SWITCHES:
            if values[key] and not was[key]:
                errors.append((key, 'rg_s_err_remote', (bcm,)))
        for key in NUMBERS:
            if values[key] is not None and raised(key, _number(was[key]), values[key]):
                errors.append((key, 'rg_s_err_remote', (bcm,)))
    return values, errors


def merged(pin_conf, values) -> dict:
    """ the new pin entry: a copy of the old one with the values; every other key (taken_despite, value, task ...)
        stays exactly as it was (the core compares taken_despite as it is stored) """
    new = dict(pin_conf) if isinstance(pin_conf, Mapping) else {}
    for key in KEYS:
        if key in values:
            new[key] = values[key]
    return new


def changed(pin_conf, values) -> bool:
    """ the values differ from what the entry gives read fail closed (a key left out counts as its default) """
    old = form_of(pin_conf)
    for key in KEYS:
        if key not in values:
            continue
        before = _number(old[key]) if key in NUMBERS else old[key]
        if values[key] != before:
            return True
    return False


def unlimited_question(pin_conf, values) -> bool:
    """ remote_set with remote_max_s 0 (no limit) that was not so before: the settings ask first (PRP_GPIO.md 5) """
    if not values.get('remote_set') or values.get('remote_max_s') != 0:
        return False
    old = remote_pin_cfg(pin_conf)
    return not (old['remote_set'] and old['remote_max_s'] == 0)


def dw_pins(ext_cfgs, report) -> set:
    """ the Dire Wolf pins: those PoPT writes into the managed confs, plus the answer of ext.dw_gpio_pins
        (by: {pin text: instance names}; frozen answers as they come) """
    from gui.settings.port_settings.protocol_model import dw_pins_of
    out = set(dw_pins_of(ext_cfgs))
    by = report.get('by') if isinstance(report, Mapping) else None
    for pin in (by if isinstance(by, Mapping) else ()):
        try:
            out.add(int(pin))
        except (TypeError, ValueError):
            continue
    return out


def problems(pin_conf, form_values, gpio_cfg, rules_cfg, port_cfgs, ext_cfgs, dw_report, live, onewire=()) -> tuple:
    """ (pending, reasons of remote_set, reasons of mqtt_switch) for the entry as the form has it now.
        live: the answer of gpio.pin_live ('gpio', an ALT function, None = not known) or LIVE_PENDING;
        dw_report: the answer of ext.dw_gpio_pins, None while asked, a text when it failed (then only the pins of
        the managed confs are known). pending: an answer is missing - the reasons that depend on it are left out
        (never refused for a reason not known yet) """
    conf = merged(pin_conf, form_values)
    pending = live is LIVE_PENDING or dw_report is None
    why = release_problems(conf, gpio_cfg, rules_cfg, port_cfgs, sorted(dw_pins(ext_cfgs, dw_report)),
                           live=LIVE_GPIO if live is LIVE_PENDING else live, onewire=onewire)
    if live is LIVE_PENDING:
        why = [w for w in why if w not in LIVE_REASONS]
    mqtt = [w for w in why if w != 'no_read']
    if not conf.get('mqtt_read') is True:
        mqtt.insert(0, 'mqtt_no_read')
    return pending, why, mqtt


def why_text(reasons, get) -> str:
    """ the reasons as one line (get: text of a key); an unknown reason as it comes """
    out = []
    for why in reasons:
        word, sep, rest = str(why).partition(': ')
        if not sep and word.startswith('port '):
            word, rest = 'port', word[5:]
        key = WHY_KEYS.get(word)
        text = get(key) if key else str(why)
        out.append(text.format(rest) if key and '{}' in text else text)
    return ', '.join(out)


def bus_of(bcm) -> str:
    """ the usual bus function of a pin ('' = none): the stronger warning when the sysop confirms 'unknown' """
    return USUAL_BUS_PINS.get(bcm, '')


def rest_key(pin_conf) -> str:
    """ the text key of the start value, which is the rest value (SECURITY>PRP-75 KANN 1) """
    value = pin_conf.get('value', False) if isinstance(pin_conf, Mapping) else False
    if value is None:
        return 'rg_s_rest_none'
    return 'rg_s_rest_on' if value else 'rg_s_rest_off'


def taken_unknown(pin_conf) -> bool:
    taken = pin_conf.get('taken_despite') if isinstance(pin_conf, Mapping) else None
    return isinstance(taken, (list, tuple)) and 'unknown' in taken
