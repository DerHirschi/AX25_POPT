"""
PACSAT file broadcast (doc/protokolle/PACSAT_BROADCAST.md, DEV-FileTransfer).

pb_frame   codec of the UI frames (PID 0xBB file frames and requests, CRC-16/XMODEM, monitor text)
pfh        PACSAT File Header: parse, checksums, build
pb_store   piece store: sparse part files with interval lists, budget, cleanup
pb_rx      receiver (stage 1): rules, passive collecting, quarantine; sends nothing
"""
