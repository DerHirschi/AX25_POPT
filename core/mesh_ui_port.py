"""
S2 facade for the mesh port settings (gui/settings/port_settings/mesh_views.py, R59 CONFIG-93).

    mesh.library    query, admin: can the PoPT that runs the ports import the optional Meshtastic packages -
                    {available, reason, install, guide}; install: the pip command for the core's Python, guide: the
                    install text in doc/. Looks up the packages only (importlib.util.find_spec), imports nothing.

local_only: the install command names the core's Python. Tk-free, Python >= 3.8.
"""
from core.ui_port.queries import query


@query('mesh.library', role='admin', local_only=True)
def _library(core):
    """ {available, reason, install, guide}: the optional Meshtastic packages of the core's Python """
    from ax25.ax25_ports.mesh.link import INSTALL_GUIDE, install_command, library_available
    ok, reason = library_available()
    return {'available': bool(ok), 'reason': str(reason)[:200], 'install': install_command()[:600],
            'guide': INSTALL_GUIDE}
