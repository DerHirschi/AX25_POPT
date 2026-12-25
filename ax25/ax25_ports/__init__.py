"""
Port drivers of PoPT. The package itself loads no driver (R59, PEP 562): a submodule such as port_limits,
telnet.config or tnc_emu.transport can be imported without the drivers and everything they pull in (UserDB,
L3, file transfer ...). The names of before stay, loaded on first access:

    AX25DeviceTAB   {port type: driver class}, the factory of core/port_manager (same order as before)
    PORT_TYPES      the port types of AX25DeviceTAB, without loading a driver
    AXIP, KissTCP, ...  the driver classes; is_linux, is_macos

core/port_manager takes AX25DeviceTAB when it is imported itself, so the drivers load at the same point of the
start and in the same order as before. Full module names below: tools/exe_hiddenimports.py finds them for the
frozen exe (there is no static import any more).
"""
import importlib

from fnc.os_fnc import is_linux, is_macos

# (port type, driver module, class) in the order of AX25DeviceTAB
_PORT_TYPES = (
    ('KISSTCP',         'ax25.ax25_ports.ax25Port_KISS',        'KissTCP'),
    ('KISSSER',         'ax25.ax25_ports.ax25Port_KISS',        'KISSSerial'),
    ('6PACK',           'ax25.ax25_ports.ax25Port_6PACK',       'SixPackSerial'),   # 6PACK TNC (PLAN_PROTOKOLL P10)
    ('AXIP',            'ax25.ax25_ports.ax25Port_AXIP',        'AXIP'),
    ('AX25KERNEL',      'ax25.ax25_ports.ax25Port_AX25Kernel',  'AX25KernelDEV'),
    ('TNC-EMU-TCP-SRV', 'ax25.ax25_ports.ax25Port_TNC_EMU',     'TNC_EMU_TCP_SRV'),
    ('TNC-EMU-TCP-CL',  'ax25.ax25_ports.ax25Port_TNC_EMU',     'TNC_EMU_TCP_CL'),
    ('AGWPE-TCP',       'ax25.ax25_ports.ax25Port_AGWPE_TCP',   'AGWPE_TCP'),
    ('TELNET',          'ax25.ax25_ports.ax25Port_Telnet',      'TelnetPort'),
    ('MESHTASTIC',      'ax25.ax25_ports.ax25Port_Meshtastic',  'MeshtasticPort'),  # optional package 'meshtastic'
    ('MESHCORE',        'ax25.ax25_ports.ax25Port_MeshCore',    'MeshCorePort'),    # MeshCore companion device
    ('TNC2-EMU',        'ax25.ax25_ports.ax25Port_TNC2EMU',     'TNC2EMUPort'),     # TF 2.7 / WA8DED emulator
    ('INTERN',          'ax25.ax25_ports.ax25Port_Intern',      'InternPort'),      # port pair in memory (T11)
)
# the order the old __init__ imported the driver modules in (kept: same start)
_IMPORT_ORDER = (
    'ax25.ax25_ports.ax25Port_AGWPE_TCP',
    'ax25.ax25_ports.ax25Port_AX25Kernel',
    'ax25.ax25_ports.ax25Port_AXIP',
    'ax25.ax25_ports.ax25Port_KISS',
    'ax25.ax25_ports.ax25Port_6PACK',
    'ax25.ax25_ports.ax25Port_TNC_EMU',
    'ax25.ax25_ports.ax25Port_Telnet',
    'ax25.ax25_ports.ax25Port_Meshtastic',
    'ax25.ax25_ports.ax25Port_MeshCore',
    'ax25.ax25_ports.ax25Port_TNC2EMU',
    'ax25.ax25_ports.ax25Port_Intern',
)
_CLASS_MODULE = {cls: mod for _typ, mod, cls in _PORT_TYPES}
_LAZY = ('AX25DeviceTAB', 'PORT_TYPES') + tuple(_CLASS_MODULE)


def _kernel_ports() -> bool:
    """ AX25KERNEL only on Linux, not on macOS (as before) """
    return is_linux() and not is_macos()


def _port_types() -> tuple:
    return tuple(typ for typ, _mod, _cls in _PORT_TYPES if typ != 'AX25KERNEL' or _kernel_ports())


def _device_tab() -> dict:
    modules = {name: importlib.import_module(name) for name in _IMPORT_ORDER}
    return {typ: getattr(modules[mod], cls) for typ, mod, cls in _PORT_TYPES
            if typ != 'AX25KERNEL' or _kernel_ports()}


def __getattr__(name: str):
    """ PEP 562. Anything else than the names above raises AttributeError, so 'from ax25.ax25_ports import
    ax25Port' (and mock.patch) still import the submodule. """
    if name == 'AX25DeviceTAB':
        value = _device_tab()
    elif name == 'PORT_TYPES':
        value = _port_types()
    elif name in _CLASS_MODULE:
        value = getattr(importlib.import_module(_CLASS_MODULE[name]), name)
    else:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    globals()[name] = value         # built once: every user gets the same object
    return value


def __dir__():
    return sorted(set(globals()) | set(_LAZY))
