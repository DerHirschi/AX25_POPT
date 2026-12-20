"""
PoPT MeshCore port (port type 'MESHCORE'): AX.25 UI frames and a text bridge over a MeshCore mesh.

Second backend of MeshPortBase (ax25Port_Mesh.py), see planung/MESHTASTIC/ANALYSE_MESHCORE.md.
Device: MeshCore companion firmware over TCP (WiFi companion, default port 5000) or serial (USB, 115200).
No extra package: the protocol is implemented in mesh/meshcore_proto.py, the driver in mesh/meshcore_driver.py
(pyserial is a normal PoPT dependency).

Mapping:
* AX.25 UI frame (codec envelope) -> channel datagram on 'channel_index' (data type 0xFF50, 1 sequence byte).
* Chat text <-> channel text on 'channel_index' (console bridge). The sender name is free text, not verified.
* Direct messages are not used: no Converse bridge on MeshCore ports in this version (forced off).
"""
from ax25.ax25_ports.ax25Port_Mesh import MeshPortBase
from ax25.ax25_ports.mesh import meshcore_proto
from ax25.ax25_ports.mesh.codec import HEADER_LEN
from ax25.ax25_ports.mesh.config import (
    FIXED_PORT_PARAMS, PORTNUM_PRIVATE, PORTNUM_TEXT, MESHCORE_PORT_TYPE as PORT_TYPE, MESHCORE_CFG_KEY as CFG_KEY,
    MESHCORE_TCP_PORT as DEFAULT_TCP_PORT, normalize_meshcore_cfg, link_target,
)
from ax25.ax25_ports.mesh.meshcore_driver import MeshCoreDriver

MAX_PAYLOAD = meshcore_proto.MAX_CHANNEL_DATA - 1          # 1 byte sequence number
# whole channel text is 160 bytes incl. the firmware's "<node name>: " prefix (name up to 32 bytes)
TEXT_CHUNK = meshcore_proto.MAX_CHANNEL_TEXT - meshcore_proto.MAX_NAME - 2


class MeshCorePort(MeshPortBase):
    port_kind = PORT_TYPE
    backend_name = 'MeshCore'
    cfg_key = CFG_KEY
    max_payload = MAX_PAYLOAD
    text_chunk = TEXT_CHUNK
    fixed_port_params = FIXED_PORT_PARAMS

    def _normalize_cfg(self, cfg) -> dict:
        return normalize_meshcore_cfg(cfg)

    def _library_available(self) -> tuple:
        return True, ''                     # nothing optional: socket / pyserial

    def _make_driver(self):
        return MeshCoreDriver()

    def _link_target(self) -> dict:
        return link_target(self.mesh_cfg, self._port_param, default_port=DEFAULT_TCP_PORT)

    def _ax25_portnums(self) -> tuple:
        return (PORTNUM_PRIVATE,), PORTNUM_PRIVATE

    def _is_text_portnum(self, portnum: int) -> bool:
        return portnum == PORTNUM_TEXT

    def _want_portnums(self) -> tuple:
        return PORTNUM_PRIVATE, PORTNUM_TEXT

    def _text_portnum(self) -> int:
        return PORTNUM_TEXT


assert MAX_PAYLOAD > HEADER_LEN + 2 * 7 + 2
