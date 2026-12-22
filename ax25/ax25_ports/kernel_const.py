"""
Values of the Linux AX.25 kernel port (ax25Port_AX25Kernel) that the configuration schema and the GUI need on
every system. No Linux-only module here (fcntl, AF_PACKET): this file is imported on Windows too (KOORDINATION>AX25-49).
"""
# G5 (F4/K7): what another program sends on the interface (PACKET_OUTGOING, e.g. `beacon`). PoPT's own
# frames never come back to its socket.
KERNEL_OUTGOING_MODES = ('monitor', 'ignore', 'rx')    # monitor only (default), drop, as a reception (before G5)
KERNEL_OUTGOING_DEFAULT = 'monitor'
