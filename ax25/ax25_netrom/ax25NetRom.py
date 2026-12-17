"""
Compatibility facade for ax25dec_enc.py / ax25monitor.py.
Implementation: ax25/ax25_netrom/codec.py (decoder) and monitor.py (output).
"""
from ax25.ax25_netrom.codec import (
    NetRomDecodingERROR, NetRom_decode_UI, NetRom_decode_I, decode_l3, decode_nodes_broadcast,
    decode_RIF, decode_RIP, decode_ax25call, encode_ax25call, decode_opcode,
)
from ax25.ax25_netrom.monitor import NetRom_decode_I_mon, NetRom_decode_RIF_mon, NetRom_decode_UI_mon
