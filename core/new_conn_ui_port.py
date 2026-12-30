"""
S2 facade of the connect dialog's lists (core/ui_port/REGISTRIEREN.md; R83 user bug, KOORDINATION>GUI-2): the
favourites and the history of "New connection" are the station's (cfg/new_conn_lists.py). A remote GUI showed
those of its own computer - with port numbers of another station. Now it reads and writes the station's here;
the local window uses the same lists, so both see what the other stored.

    newconn.lists                   query: {'favs': [entry], 'history': {address string: entry}}
    newconn.favs_store(favs)        command: the whole favourites list (at most 20, order by hand)
    newconn.history_add(path, entry) command: one connect into the history (the newest)
    newconn.history_del(path)       command: one history entry out
    newconn.history_clear()         command: the history empty

Rights (KOORDINATION, R83): reading and writing from the role operator - an operator connects (chan.connect) and
keeps its targets; viewer neither sees nor writes them. Open for the network (local_only=False, the release of
the coordination R83; DEV-Security reads in R84): no secret, no file, no program, only call / port / SSID lists of
the dialog, each entry checked (cfg/schema/new_conn.from_wire). On the wire an entry's AX.25 path (address_str) is
'target' - calls only, never an IP; the key 'address...' would be masked as an address. A history entry is
named by its 'path' (not 'key': an argument 'key' counts as a secret for the audit, test_ui_port_net_admin_r69).
Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.queries import query


@query('newconn.lists', role='operator', local_only=False)
def _lists(core):
    """ the favourites and the history of the connect dialog of this station """
    from cfg.new_conn_lists import read, wire_lists
    return wire_lists(read())


@command('newconn.favs_store', role='operator', local_only=False, key='', args={'favs': list})
def _favs_store(core, favs):
    """ stores the favourites of the connect dialog (the whole list, at most 20 entries, order by hand) """
    from cfg.new_conn_lists import FAV_MAX, from_wire, set_favs
    if len(favs) > FAV_MAX:
        raise ValueError(f'favs: at most {FAV_MAX} entries')
    set_favs([from_wire(ent) for ent in favs])


@command('newconn.history_add', role='operator', local_only=False, key='', args={'path': str, 'entry': dict})
def _history_add(core, path, entry):
    """ one connect into the history of the connect dialog, as the newest entry """
    from cfg.new_conn_lists import add_history, from_wire
    add_history(path, from_wire(entry))


@command('newconn.history_del', role='operator', local_only=False, key='', args={'path': str})
def _history_del(core, path):
    """ takes one entry out of the history of the connect dialog """
    from cfg.new_conn_lists import check_key, del_history
    del_history(check_key(path))


@command('newconn.history_clear', role='operator', local_only=False, key='')
def _history_clear(core):
    """ empties the history of the connect dialog """
    from cfg.new_conn_lists import clear_history
    clear_history()
