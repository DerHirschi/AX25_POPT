"""
Network picture and route search (PRIO 101, doc/protokolle/NETZ_LAGEBILD.md).

    model      Graph of stations and edges with layer and certainty, merge rules (§3)
    ax25_route net.route: AX.25 way, connect text 'C DEST via D1 D2' (§5)
    nr_route   net.nr_route: NET/ROM chain of hand connects (§6)
    limits     every limit of §9

Pure functions and small classes on copies of the sources: no lock, no core, no Tk. Read only - nothing here
sends a frame or changes a table.
"""
