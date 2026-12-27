"""
Check of a GPIO pin before PoPT takes it (Tk-free, DEV-Automation).

A pin that belongs to a bus (I²C, SPI, UART, HAT ID-EEPROM), that is switched to another
function (ALT) or that the kernel / another program holds, must not be taken over without
asking: PoPT would switch it to a plain GPIO and break the bus or the device on it. The
kernel reports I²C pins as free (only the pin mux is ALT0), so the bus table and the live
ALT state are both needed.

    pin_warnings(pin, state) -> [(kind, detail)]   kind: 'bus', 'alt', 'busy'
    pinctrl_alt(pin) -> 'a0 SDA1' or None           read-only, needs the pinctrl tool
    warning_text(pin, warnings, get) -> str          text for the question (get = string table)
"""
import re
import shutil
import subprocess

# Raspberry Pi 40-pin header, BCM numbers (default use)
BUS_PINS = {
    0: 'HAT ID-EEPROM (ID_SD)',
    1: 'HAT ID-EEPROM (ID_SC)',
    2: 'I²C1 SDA',
    3: 'I²C1 SCL',
    7: 'SPI0 CE1',
    8: 'SPI0 CE0',
    9: 'SPI0 MISO',
    10: 'SPI0 MOSI',
    11: 'SPI0 SCLK',
    14: 'UART TXD',
    15: 'UART RXD',
}

OWN_CONSUMER = 'popt'
# " 2: a0    pu | hi // GPIO2 = SDA1"
_PINCTRL_FUNC = re.compile(r'^\s*(\d+):\s*(\S+).*?//[ \t]*(.*?)[ \t]*\Z')


def pinctrl_func(pin: int, run=subprocess.run):
    """ (readable, ALT function or None) as pinctrl shows the pin: (True, 'a0 SDA1'), (True, None) = plain GPIO
        (in, out, none), (False, None) = not known (no pinctrl, no answer). Read only. """
    if not shutil.which('pinctrl'):
        return False, None
    try:
        proc = run(['pinctrl', 'get', str(int(pin))], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   universal_newlines=True, timeout=2.0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False, None
    m = _PINCTRL_FUNC.match((proc.stdout or '').rstrip('\r\n'))     # one line; its end first, then \Z
    if not m or int(m.group(1)) != int(pin):
        return False, None
    func = m.group(2)
    if func in ('ip', 'op', 'no'):          # input, output, none: plain GPIO
        return True, None
    if not re.fullmatch(r'a\d', func):
        return False, None                  # an answer it cannot read is never plain GPIO (KOORDINATION 27.12.)
    name = m.group(3).split('=', 1)[-1].strip()
    return True, f"{func} {name}".strip()


_RASPI_GPIO = re.compile(r'^\s*GPIO\s+(\d+):.*?\bfunc=(\S+)')
_PINMUX = re.compile(r'^pin\s+(\d+)\s+\([^)]*\):\s*(.*)\Z')
PINMUX_GLOB = '/sys/kernel/debug/pinctrl/*bcm2*/pinmux-pins'     # SoC pin controller of the Pi (debugfs)


def raspi_gpio_func(pin: int, run=subprocess.run):
    """ (readable, ALT function or None) from 'raspi-gpio get <pin>' (older Pi OS): func=INPUT/OUTPUT is plain
        GPIO, any other func (PWM0, SDA1, PCM_CLK) the ALT function. Read only. """
    if not shutil.which('raspi-gpio'):
        return False, None
    try:
        proc = run(['raspi-gpio', 'get', str(int(pin))], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   universal_newlines=True, timeout=2.0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False, None
    m = _RASPI_GPIO.match(proc.stdout or '')
    if not m or int(m.group(1)) != int(pin):
        return False, None
    func = m.group(2)
    return (True, None) if func.upper() in ('INPUT', 'OUTPUT') else (True, func)


def debugfs_func(pin: int, pattern=PINMUX_GLOB):
    """ (readable, ALT function or None) from the kernel's pinmux-pins in debugfs (only if readable without
        root): only 'function <f>' other than gpio counts, as the ALT function. pinmux-pins knows only what a
        kernel driver claimed: an ALT the firmware set (config.txt gpio=12=a0, HAT EEPROM) shows as UNCLAIMED, so
        an unclaimed mux is not readable (SECURITY>DIREWOLF-13 SOLL 2). Read only. """
    import glob
    for path in sorted(glob.glob(pattern))[:2]:
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                text = f.read(256 * 1024)
        except OSError:
            continue
        for line in text.splitlines():
            m = _PINMUX.match(line.strip())
            if not m or int(m.group(1)) != int(pin):
                continue
            func = re.search(r'\bfunction\s+(\S+)', m.group(2))
            if func and not func.group(1).startswith('gpio'):
                return True, func.group(1)
            return False, None
    return False, None


def pin_function(pin: int, run=subprocess.run, pinmux=PINMUX_GLOB, ways=('pinctrl', 'raspi-gpio', 'debugfs')):
    """ (readable, ALT function or None) from ALL ways that read the pin: pinctrl, raspi-gpio, debugfs pinmux
        (KOORDINATION 27.12.). Any way that shows an ALT function wins; plain GPIO only if at least one way read
        the pin and none shows an ALT; a way with an error or an answer it cannot parse counts as not readable,
        never as GPIO. Read only, fixed commands and paths """
    read = dict(pinctrl=lambda: pinctrl_func(pin, run), debugfs=lambda: debugfs_func(pin, pinmux))
    read['raspi-gpio'] = lambda: raspi_gpio_func(pin, run)
    readable = False
    for way in ways:
        ok, alt = read[way]()
        if ok and alt:
            return True, alt
        readable = readable or ok is True
    return readable, None


def pinctrl_alt(pin: int, run=subprocess.run):
    """ 'a0 SDA1' if pinctrl shows an ALT function for the pin, else None. Read only. """
    return pinctrl_func(pin, run)[1]


def pin_warnings(pin: int, state=None) -> list:
    """ [(kind, detail)] why taking `pin` may hurt; [] if nothing is known against it.
    state: {'alt': str or None, 'used_by': str or None} from the backend (live) """
    out = []
    state = state or {}
    if pin in BUS_PINS:
        out.append(('bus', BUS_PINS[pin]))
    if state.get('alt'):
        out.append(('alt', state['alt']))
    used_by = state.get('used_by')
    if used_by and used_by != OWN_CONSUMER:
        out.append(('busy', used_by))
    return out


REFUSE_KINDS = ('dcd',)     # P99 B: the GPIO DCD input of a port - the pin setup refuses, no question
TAKEN_KINDS = ('bus', 'alt', 'busy', 'unknown')    # R72: taken after a yes (pin_conf['taken_despite']); 'unknown':
#                                                    the sysop released it for remote GPIO with its state not readable


def taken_despite(warnings) -> list:
    """ the kinds of warnings the sysop said yes to (pin setup), for pin_conf['taken_despite']: a pin taken from
        an ALT function or another holder is never switched from remote (edge_service.remote_conflicts) """
    return sorted({w[0] for w in warnings or () if w and w[0] in TAKEN_KINDS})


def refused(warnings) -> bool:
    """ True if a warning means 'no' (REFUSE_KINDS), not 'ask first' """
    return any(w and w[0] in REFUSE_KINDS for w in warnings or ())


def warning_text(pin: int, warnings: list, get) -> str:
    """ question text for the pin setup window (a refusal: the reason, no question); get(key) -> translated text """
    keys = dict(bus=('gpio_pinwarn_bus', 'name'), alt=('gpio_pinwarn_alt', 'func'),
                busy=('gpio_pinwarn_busy', 'holder'), dcd=('gpio_pinwarn_dcd', 'port'))     # dcd: P99 B
    lines = [get('gpio_pinwarn_head').format(pin=pin)]
    for kind, detail in warnings:
        key, field = keys[kind]
        lines.append('  • ' + get(key).format(**{field: detail}))
    lines.append('')
    lines.append(get('gpio_pinwarn_dcd_refused' if refused(warnings) else 'gpio_pinwarn_ask'))
    return '\n'.join(lines)
