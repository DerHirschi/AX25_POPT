"""Ports of the routing GUI: moved to core/routing/port_model.py (NETROM-121, the facade query routing.ports
uses them in the core); this name stays for the GUI and the tests."""
from core.routing.port_model import VIRTUAL_PORT_TYPES, is_virtual_port, routing_ports, running_ports  # noqa: F401
