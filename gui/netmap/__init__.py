"""
PRIO 101 Netz-Lagebild (DEV-GUI-2/berichte/SKIZZE_PRIO101.md, N177): one building block for the network frames
Lagebild, NET/ROM-Netz and FWD-Routen - in their own window, in the MH tab Netplan and in the route audit.

    model.py    Tk-free: the facade answers (net.graph, net.route, livepath.edges, bbs.fwd_net) -> view model
    styles.py   Tk-free: line, colour and mark of an edge per layer and certainty, station shapes, legend
"""
