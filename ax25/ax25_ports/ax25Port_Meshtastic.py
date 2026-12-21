"""
PoPT Meshtastic port (port type 'MESHTASTIC'): AX.25 UI frames and a text bridge over a Meshtastic mesh.

Backend of MeshPortBase (ax25Port_Mesh.py): device over TCP (API port) or serial. Driver (option 'driver'):
'library' - the optional python package 'meshtastic' (never bundled; without it the port reports one clear
error at start); 'builtin' - PoPT's own client API code (mesh/meshtastic_stream.py, no extra package). AX.25 frames travel in the codec envelope on PRIVATE_APP (default) or
TEXT_MESSAGE_APP (option 'ax25_portnum'); the text bridge uses TEXT_MESSAGE_APP.
"""
from ax25.ax25_ports.ax25Port_Mesh import MeshPortBase
from ax25.ax25_ports.mesh import codec
from ax25.ax25_ports.mesh.config import (
    PORT_TYPE, FIXED_PORT_PARAMS, AX25_PORTNUM, PORTNUM_PRIVATE, PORTNUM_TEXT, normalize_mesh_cfg, link_target,
    DRIVER_BUILTIN,
)
from ax25.ax25_ports.mesh.link import INSTALL_GUIDE, LibDriver, install_command, library_available

CFG_KEY = 'parm_meshtastic'


class MeshtasticPort(MeshPortBase):
    port_kind = PORT_TYPE
    backend_name = 'Meshtastic'
    cfg_key = CFG_KEY
    max_payload = codec.MESHTASTIC_MAX_PAYLOAD
    fixed_port_params = FIXED_PORT_PARAMS

    def _normalize_cfg(self, cfg) -> dict:
        return normalize_mesh_cfg(cfg)

    @property
    def driver_kind(self) -> str:
        return self.mesh_cfg.get('driver', '')

    def _library_available(self) -> tuple:
        if self.driver_kind == DRIVER_BUILTIN:
            return True, ''                 # own code: nothing to install
        return library_available()

    def _make_driver(self):
        if self.driver_kind == DRIVER_BUILTIN:
            from ax25.ax25_ports.mesh.meshtastic_stream import MeshtasticStreamDriver
            return MeshtasticStreamDriver()
        return LibDriver()

    def _install_hint(self) -> str:
        return (f'Optional package, install it with: {install_command()}  (guide: {INSTALL_GUIDE}). '
                f"Or choose the built-in driver in the port settings (driver 'builtin', no package needed).")

    def _link_target(self) -> dict:
        return link_target(self.mesh_cfg, self._port_param)

    def _ax25_portnums(self) -> tuple:
        tx_portnum = AX25_PORTNUM.get(self.mesh_cfg.get('ax25_portnum'), PORTNUM_PRIVATE)
        # RX accepts both: a neighbour may use the other setting; the envelope tells our data from chat
        return (PORTNUM_PRIVATE, PORTNUM_TEXT), tx_portnum

    def _is_text_portnum(self, portnum: int) -> bool:
        return portnum == PORTNUM_TEXT

    def _want_portnums(self) -> tuple:
        return PORTNUM_PRIVATE, PORTNUM_TEXT

    def _text_portnum(self) -> int:
        return PORTNUM_TEXT
