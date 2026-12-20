""" Mesh ports (types 'MESHTASTIC' and 'MESHCORE'): configuration, link to the device, codec, text bridge,
MeshCore protocol and driver. The optional library 'meshtastic' is only imported by mesh/link.py (LibDriver),
never at PoPT start; MeshCore needs no extra package (pyserial is imported on first use). """
