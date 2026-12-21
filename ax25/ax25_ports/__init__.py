from fnc.os_fnc import is_linux, is_macos
from .ax25Port_AGWPE_TCP import AGWPE_TCP
from .ax25Port_AX25Kernel import AX25KernelDEV
from .ax25Port_AXIP import AXIP
from .ax25Port_KISS import KissTCP, KISSSerial
from .ax25Port_6PACK import SixPackSerial
from .ax25Port_TNC_EMU import TNC_EMU_TCP_SRV, TNC_EMU_TCP_CL
from .ax25Port_Telnet import TelnetPort
from .ax25Port_Meshtastic import MeshtasticPort
from .ax25Port_MeshCore import MeshCorePort
from .ax25Port_TNC2EMU import TNC2EMUPort
from .ax25Port_Intern import InternPort

AX25DeviceTAB = {
            'KISSTCP': KissTCP,
            'KISSSER': KISSSerial,
            '6PACK': SixPackSerial,         # 6PACK TNC on a serial line (PLAN_PROTOKOLL P10)
            'AXIP': AXIP,
            'AX25KERNEL': AX25KernelDEV,
            'TNC-EMU-TCP-SRV': TNC_EMU_TCP_SRV,
            'TNC-EMU-TCP-CL': TNC_EMU_TCP_CL,
            'AGWPE-TCP': AGWPE_TCP,
            'TELNET': TelnetPort,
            'MESHTASTIC': MeshtasticPort,   # optional package 'meshtastic' (DEV-Meshtastic)
            'MESHCORE': MeshCorePort,       # MeshCore companion device, no extra package (DEV-Meshtastic)
            'TNC2-EMU': TNC2EMUPort,        # TF 2.7 / WA8DED emulator (DEV-TNC, PRIO 29)
            'INTERN': InternPort,           # port pair in memory, no radio (DEV-TNC, T11)
        }
if not is_linux() or is_macos():
    del AX25DeviceTAB['AX25KERNEL']
