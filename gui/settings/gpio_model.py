"""
Tk-free model of the settings tab "GPIO" (K7, gui/settings/guiGPIO_Settings.py).

gpio_cfg = {'pin_<n>': {'pin', 'pin_dir_in', 'polarity_high', 'value', 'task_name', 'task_timer',
                        'blink', 'hold_timer'}} – edited in the pin setup window
(gui/settings/guiGPIO_PinSetup.py), which saves itself and tells the tab; the tab shows the
table and, on "Save"/"OK", re-initialises the GPIO only if a pin was changed.
"""


def rows(gpio_cfg: dict, read_value=None) -> list:
    """ One row per pin, sorted by pin number:
    (pin, direction 'in'/'out', polarity 'high'/'low', init value, current value, blink, hold, function)
    read_value(pin) -> value or None (None = not available). """
    out = []
    for _name, cfg in dict(gpio_cfg or {}).items():
        cfg = cfg or {}
        try:
            pin = int(cfg.get('pin', 0))
        except (TypeError, ValueError):
            continue
        value = None
        if read_value is not None:
            try:
                value = read_value(pin)
            except Exception:       # a broken sysfs/pinctrl read must not break the table
                value = None
        init = cfg.get('value', False)
        out.append((
            pin,
            'in' if cfg.get('pin_dir_in', False) else 'out',
            'high' if cfg.get('polarity_high', 1) else 'low',
            '' if init is None else ('1' if init else '0'),
            '' if value is None else str(value),
            cfg.get('blink', 1),
            cfg.get('hold_timer', 0),
            str(cfg.get('task_name', '') or ''),
        ))
    return sorted(out)


def pin_errors(get_automation) -> dict:
    """ L11: {pin: 'read' | 'write'} of the alarm pins that stopped after an error, from the rule core
    (AutomationManager.gpio_errors). {} without a core/manager; a broken query never breaks the table. """
    try:
        man = get_automation() if callable(get_automation) else None
        errors = getattr(man, 'gpio_errors', None)
        return dict(errors() or {}) if callable(errors) else {}
    except Exception:       # display only: the table stays without the error column
        return {}


def configured_pins(gpio_cfg) -> list:
    """ L22: pin numbers set up in the settings (pin_<n> entries with a pin number), sorted """
    out = []
    for name, cfg in dict(gpio_cfg or {}).items():
        try:
            pin = int((cfg or {}).get('pin', 0)) if str(name).startswith('pin_') else 0
        except (TypeError, ValueError, AttributeError):
            pin = 0
        if pin:
            out.append(pin)
    return sorted(out)


def show_tab(gpio, gpio_cfg) -> bool:
    """ L22: the GPIO tab is shown with a GPIO device, and without one when pins are set up (then with a hint:
    before, the tab and the pins simply vanished, and the user did not learn why the GPIO functions are off) """
    return gpio is not None or bool(configured_pins(gpio_cfg))


def no_device_hint(platform: str) -> str:
    """ L22: string key of the hint without a GPIO device: GPIO is Linux only (Raspberry Pi) """
    return 'gpio_nodev_hint' if str(platform).startswith('linux') else 'gpio_nodev_os'
