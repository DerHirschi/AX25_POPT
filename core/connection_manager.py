import logging
import threading
import time
from datetime import datetime

from UserDB.UserDBmain import USER_DB
from cfg.constant import CLI_TYP_DIGI, CLI_TYP_PIPE, CLI_TYP_TASK_FWD, CLI_TYP_BOX, SERVICE_CH_START, \
    CLI_TYP_CONVERSE
from cfg.default_config import getNew_ConnHistory_struc
from cfg.logger_config import logger, LOG_BOOK
from cfg.log_helpers import fmt_logbook, log_throttled
from cfg.popt_config import POPT_CFG
from core.netgraph.live import forget_path, learn_livepath
from fnc.ansi_strip import announce_peer_ansi


def conn_incoming(conn):
    """ the direction of a connection: True incoming, False outgoing, None unknown. R68: the property
    is_incoming_conn (AX25Conn, NetRomL4Session) is the direction. AX25Conn.is_incoming_connection() is NOT: it is
    l3_state_id == 1 (a link being set up), False on every established link - taken without () it was always true
    (every connect 'Connected fm'), with () an incoming one said 'Connected to'. Stand-ins without the property:
    is_incoming_connection as a method or a plain bool """
    value = getattr(conn, 'is_incoming_conn', None)
    if value is None:
        value = getattr(conn, 'is_incoming_connection', None)
        value = value() if callable(value) else value
    return value if isinstance(value, bool) else None


# R68 B1 (TestBBS, channel twin at a simultaneous connect): an incoming AX25Conn takes its channel in its own
# constructor (S1 handle_rx -> _rx_SABM -> insert_new_connection), before the port puts it into port.connections.
# Until a scan sees it there, the channel stays taken for at most this long
CH_PENDING_S = 10.0


def _started(conn):
    """ time_start of a connection for the twin repair (P151); one without counts as the newest """
    t = getattr(conn, 'time_start', None)
    try:
        return t.timestamp()
    except (AttributeError, OverflowError, OSError, ValueError):
        return float('inf')


def _conn_name(conn) -> str:
    port = getattr(conn, 'port_id', None)
    return f"{getattr(conn, 'uid', '?')} on Port {port}" if port is not None else f"L4 {getattr(conn, 'uid', '?')}"


def _conn_tag(conn) -> str:
    """ uid and start time for the twin line (P151 diagnosis) """
    t = getattr(conn, 'time_start', None)
    when = t.strftime('%H:%M:%S') if hasattr(t, 'strftime') else '?'
    return f"{getattr(conn, 'uid', '?')} since {when}"


def _next_free_ch(used, start: int) -> int:
    """ first channel >= start that is not a key of used """
    ch = int(start)
    while ch in used:
        ch += 1
    return ch


try:
    from ax25.ax25_l2.ax25_path import duplicate_digi          # DEV-AX25 (R41 3a), the one rule for both
except ImportError:                                            # tree without it: the same rule here
    def duplicate_digi(via_calls) -> str:
        seen = set()
        for via in via_calls or ():
            call = str(getattr(via, 'call_str', via) or '').strip().upper().rstrip('*')
            call = call[:-2] if call.endswith('-0') else call
            if call and call in seen:
                return call
            seen.add(call)
        return ''

ERR_DUP_DIGI = 'Error: Duplicate digi'      # new_outgoing_connection: f'{ERR_DUP_DIGI} <call>' (startswith)


def route_has_repeat(route) -> bool:
    """ True if the same call with SSID is twice in a digi path (e.g. A, B, A; SSID 0 = none, case and a
        trailing '*' do not count). Such a path once used is heard back and saved by the MH (ax25MHList
        all_routes), so it would be chosen again and again. """
    return bool(duplicate_digi(route))


def mh_auto_route(mh_entry) -> list:
    """ Digi path heard last for the MH autoroute (as heard, not yet reversed). A path with a repeated
        call is skipped; then the newest other path heard from this call is used ([] = direct).
        R41, live capture (AX25>KOORDINATION-127 3b); DEV-AX25 refuses such paths in build_new_connection. """
    candidates = [getattr(mh_entry, 'route', None) or []]
    candidates += list(reversed(getattr(mh_entry, 'all_routes', None) or []))
    for route in candidates:
        if not route_has_repeat(route):
            return list(route)
    return []


def conn_sound_ok(conn) -> bool:
    """ R49 (KOORDINATION>CORE-54, user find): the connect sound and the spoken call are for the user channels
        1 .. SERVICE_CH_START - 1 only. Never for channel 0 (no channel) or a service channel, and never for a
        connection that is a service by its kind, whatever channel it got: linked (node onward link, digi),
        BBS forward, node interlink (L3), pipe, forward task. Read at the moment of the sound. """
    try:
        ch = int(getattr(conn, 'ch_index', 0) or 0)
    except (TypeError, ValueError):
        return False
    if not 0 < ch < SERVICE_CH_START:
        return False
    if getattr(conn, 'LINK_Connection', None) or getattr(conn, 'is_link', False) is True:
        return False
    if getattr(conn, 'is_digi', False) is True:
        return False
    if getattr(conn, 'bbs_connection', None) is not None or getattr(conn, 'l3_link', None) is not None:
        return False
    if str(getattr(conn, 'cli_type', '') or '') in (CLI_TYP_TASK_FWD, CLI_TYP_PIPE, CLI_TYP_DIGI):
        return False
    return True


class ConnectionManager:
    # Channel assignment (insert_new_connection_PH, port threads) and get_all_connections (GUI, core)
    # run under this lock, so two connects at the same time never get the same channel (AP-4).
    # Reentrant: insert reads get_all_connections while holding it. Class attribute: test objects
    # built with __new__ have it too. Never call into ports, connections or the GUI while holding it.
    _ch_lock = threading.RLock()
    _ch_pending = None      # {id(conn): (conn, monotonic deadline)}: channel given, not yet seen in a scan (B1)

    def __init__(self, popt_handler):
        logger.info("Connection-Manager: Init")
        self._popt_handler = popt_handler
        self._gui          = lambda :popt_handler.get_gui()
        self._mh           = lambda :popt_handler.get_MH
        self._userDB       = lambda :popt_handler.get_userDB()
        self._sound        = lambda :popt_handler.get_sound_modul()
        """"""
        self.link_connections   = {}  # {str: AX25Conn} UID Index
        self.l4_sessions        = {}  # {str: NetRomL4Session} UID Index (NET/ROM L4 user circuits)


    def insert_new_connection_PH(self, new_conn, ind=1, is_service=False):
        """
        Assigns new_conn the first free channel from ind (service connections from SERVICE_CH_START).
        Reading the used channels and setting ch_index happen under _ch_lock, the GUI is told after it.
        """
        if is_service:
            ind = SERVICE_CH_START
        with self._ch_lock:
            all_conn = self.get_all_connections()
            known = [k for k, conn in all_conn.items() if conn == new_conn]
            if known:
                fixed = known[0] != new_conn.ch_index
                if fixed:
                    new_conn.ch_index = int(known[0])
            else:
                fixed = True
                new_conn.ch_index = int(_next_free_ch(all_conn, ind))
                if self._ch_pending is None:
                    self._ch_pending = {}
                self._ch_pending[id(new_conn)] = (new_conn, time.monotonic() + CH_PENDING_S)
        if known and fixed:
            logger.warning("Connection-Manager: Channel Index != Real Index !!!")
        if fixed:
            self._gui_conn_btn_update()

    def announce_call(self, conn, call=None) -> bool:
        """ speaks the call of conn (call: another one, e.g. the next hop of a connect script), only where
            conn_sound_ok allows the connect sound; True if handed to the sound module. Never raises. """
        if not conn_sound_ok(conn):
            return False
        call = str(call if call is not None else getattr(conn, 'to_call_str', '') or '')
        if not call.strip():
            return False
        text = ' '.join(call.replace('-', ' '))     # spelt letter by letter, as before
        if not text:
            return False
        try:
            self._sound().sprech(text, wait=False)
        except Exception as ex:
            logger.warning(f"Connection-Manager: announce {text!r} failed: {ex!r}")
            return False
        return True

    def _ui(self, kind: str, **fields):
        """ S1 U2: screen state as a UI event (core/ui_port) instead of a window call; never blocks, never raises """
        events = getattr(getattr(self, '_popt_handler', None), 'ui_events', None)
        if events is not None:
            events.publish(kind, **fields)

    def _gui_conn_btn_update(self):
        """ outside _ch_lock """
        self._ui('channel_changed', what='buttons')

    def accept_new_connection(self, connection):
        call_str    = str(connection.to_call_str)
        ch_id       = int(connection.ch_index)
        path        = list(connection.via_calls)
        if conn_incoming(connection) is True:
            msg = f'*** Connected fm {call_str}'
        else:
            msg = f'*** Connected to {call_str}'
        # logbook line: written by send_sys_Msg_to_gui below (one line per event)
        # GUI Stuff
        connection.send_sys_Msg_to_gui(msg)
        # connect sound and spoken call: as before only with a window (sound belongs to the GUI, Q4); user channels
        # 1-10 only, no service connection (conn_sound_ok, R49)
        if self._gui() and conn_sound_ok(connection):
            self._sound().new_conn_sound()
            self.announce_call(connection, call_str)
        # S1 U2: live path and channel state as UI events
        # NETZ_LAGEBILD 4.1 (D2): typed hops - the digis and the station, learnt into the core's live edges
        my_call = str(getattr(connection, 'my_call_str', '') or '')
        hops = [[str(c), 'digi', True, ''] for c in path]
        hops.append([call_str, 'dest', getattr(connection, 'call_unproven', False) is not True, ''])
        hops = learn_livepath(getattr(self, '_popt_handler', None), ch_id, int(connection.port_id), my_call, hops,
                              reset=True)
        self._ui('livepath', node=call_str, ch_id=ch_id, port_id=int(connection.port_id), path=[str(c) for c in path],
                 my_call=my_call, hops=hops)
        self._ui('channel_changed', what='status')
        self._ui('channel_changed', what='buttons')
        # R82 (cli_station_ident_login.md 2.5): user DB 'ANSI yes' switches the channel's ANSI display on
        announce_peer_ansi(connection, getattr(getattr(self, '_popt_handler', None), 'ui_events', None))
        # Conn History; PRIO 118b: the connection keeps its CONN entry (an auto link claimed later gets ROUTER)
        connection.hist_conn_ent = self.update_conn_history(connection, disco=False)

    def _warn_if_taken(self, ch_id, conn, uid):
        """ P151 diagnosis: the channel of an ending connection holds another one already """
        try:
            now = self.get_all_connections().get(ch_id)
        except Exception:       # noqa: BLE001  only a diagnosis line
            return
        if now is not None and now is not conn:
            log_throttled(logger, logging.WARNING, ('conn_end_taken', ch_id),
                          f'Connection-Manager: {uid} ended on channel {ch_id}, which holds '
                          f'{getattr(now, "uid", "?")} already')

    def end_connection(self, conn):
        self.forget_pending(conn)
        call_str = str(conn.to_call_str)
        ch_id = int(conn.ch_index)
        msg = f'*** Disconnected fm {call_str}'
        LOG_BOOK.info(fmt_logbook(ch_id, conn.my_call_str, msg, conn.uid, int(conn.port_id)))
        #conn.send_sys_Msg_to_gui(msg)
        if ch_id:
            # S1 U2: QSO line, live path and channel state as UI events. P151 (Fund 5): with the uid and gen of the
            # connection that ended - the event comes from the port thread after del_connections, the channel may
            # hold the next connection already (a GUI files the line by them, not by the channel alone)
            from core.ui_port.conn_gen import gen as conn_gen
            uid, gen = str(getattr(conn, 'uid', '') or ''), conn_gen(conn)
            self._warn_if_taken(ch_id, conn, uid)
            # user bug R82: with the QSO stream on (every window since S2) the line goes into the stream behind
            # what the connection received before - as a bus event it overtook the stream the window reads later
            st = getattr(getattr(self, '_popt_handler', None), 'ui_streams', None)
            end_line = getattr(st, 'end_line', None)
            if not (callable(end_line) and end_line(conn, ch_id, msg, uid, gen) is True):
                self._ui('sysmsg', text=msg, target='qso', ch_id=ch_id, uid=uid, gen=gen)
            forget_path(getattr(self, '_popt_handler', None), ch_id)
            self._ui('livepath', ch_id=ch_id, reset=True, uid=uid, gen=gen)
            self._ui('channel_changed', what='status')
            self._ui('channel_changed', what='buttons')
            if self._gui():
                # TODO: Trigger here, UserDB-Conn C
                if ch_id < SERVICE_CH_START:
                    self._sound().disco_sound()
                if conn.noty_bell:
                    self._popt_handler.api.reset_noty_bell_PH()
                # === PRP GUI Update  handler
                self._popt_handler.handle_prp_response('', str(conn.uid))
            # Conn History
            self.update_conn_history(conn, disco=True)

    def update_conn_history(self, conn, disco: bool, inter_connect: bool = False):
        # Opt by Grok-AI
        # Extrahiere grundlegende Verbindungsdaten
        ch_id     = conn.ch_index
        port_id   = conn.port_id
        ent_call  = conn.to_call_str
        own_call  = conn.my_call_str
        via_calls = conn.via_calls
        conn_typ  = conn.cli_type

        # Bestimme Verbindungstyp
        if conn_typ == CLI_TYP_BOX and POPT_CFG.get_BBS_FWD_cfg(ent_call.split('-')[0]):
            conn_typ = CLI_TYP_TASK_FWD
        elif conn.is_link:
            conn_typ = f'DIGI {conn.LINK_Connection.to_call_str}' if hasattr(conn.LINK_Connection,
                                                                             'to_call_str') else CLI_TYP_DIGI
        elif conn.pipe:
            conn_typ = CLI_TYP_PIPE

        # Bestimme Bildtyp
        image_typ = CLI_TYP_DIGI if CLI_TYP_DIGI in conn_typ else conn_typ
        # GUI-91: own history icons for Converse (CLI and host link 'Task: CONV') and for NET/ROM L4 / local
        # links (objects with a circuit); only image_typ changes, the 'typ' column stays
        if conn_typ in (CLI_TYP_CONVERSE, 'Task: CONV'):
            image_typ = CLI_TYP_CONVERSE
        elif hasattr(conn, 'circuit') and conn_typ not in (CLI_TYP_BOX, CLI_TYP_TASK_FWD, CLI_TYP_PIPE):
            image_typ = 'LINK'
        elif getattr(conn, 'l3_link', None) is not None:
            # PRIO 118 (user 28.12.): the L2 connection of a node interlink (NET/ROM, INP, FlexNet) gets its own
            # history icon (gui/guiMain/conn_icons.py ROUTER); an auto link is claimed with its first I-frame,
            # so only its DISCO entry has it
            image_typ = 'ROUTER'
        image_typ += '-DISCO' if disco else '-CONN'
        image_typ += '-INTER' if inter_connect else '-IN' if conn.is_incoming_conn else '-OUT'

        # Hole Benutzerdaten aus der Datenbank
        user_db_ent = self._userDB().get_entry(ent_call, add_new=False)
        locator = user_db_ent.LOC if user_db_ent else ''
        distance = user_db_ent.Distance if user_db_ent else -1

        # Initialisiere Verbindungsmetriken
        conn_incoming = conn.is_incoming_conn
        duration = 0
        rx_bytes, tx_bytes, rx_pack, tx_pack = 0, 0, 0, 0

        # Berechne Metriken bei Disconnect
        if disco:
            start_time = conn.cli.time_start if inter_connect else conn.time_start
            duration   = datetime.now() - start_time
            rx_bytes   = conn.rx_byte_count
            tx_bytes   = conn.tx_byte_count
            rx_pack    = conn.rx_pack_count
            tx_pack    = conn.tx_pack_count

        # Erstelle neuen Verbindungshistorie-Eintrag
        his_ent = getNew_ConnHistory_struc(
            ch_id=ch_id,
            port_id=port_id,
            from_call=ent_call,
            own_call=own_call,
            via=via_calls,
            locator=locator,
            distance=distance,
            typ=conn_typ,
            conn_incoming=conn_incoming,
            time=datetime.now(),
            duration=duration,
            tx_bytes_n=tx_bytes,
            rx_bytes_n=rx_bytes,
            tx_pack_n=tx_pack,
            rx_pack_n=rx_pack,
            disco=disco,
            inter_connect=inter_connect,
            image_typ=image_typ,
        )

        # Füge Eintrag zur Historie hinzu
        mh = self._mh()
        if hasattr(mh, 'add_conn_hist'):
            mh.add_conn_hist(his_ent)
        return his_ent

    def conn_hist_claimed(self, conn) -> bool:
        """ PRIO 118b (R82, GUI>KOORDINATION-587 2): an auto link (TNN L4AUTO) is claimed as a node interlink with
        its first I-frame, after its CONN entry was made with the normal icon - that entry gets ROUTER now (memory,
        the stored row, the GUI tables). Once per connection; nothing happens without a CONN entry of this
        connection (a link called by us, a claim at connect: ROUTER already). Never raises (the claim goes on) """
        try:
            ent = getattr(conn, 'hist_conn_ent', None)
            if not isinstance(ent, dict) or getattr(conn, 'hist_router_done', False):
                return False
            conn.hist_router_done = True
            old = str(ent.get('image_typ', '') or '')
            at = old.find('-CONN')
            if at < 0 or old.startswith('ROUTER-'):
                return False
            setter = getattr(self._mh(), 'conn_hist_set_image', None)
            return bool(callable(setter) and setter(ent, 'ROUTER' + old[at:]))
        except Exception as ex:     # noqa: BLE001  the history icon must never stop the claim of a link
            log_throttled(logger, logging.ERROR, ('conn_hist_claimed',),
                          f"Conn-History: ROUTER icon not set for {getattr(conn, 'uid', '?')}: {ex!r}")
            return False

    ######################
    def del_link(self, uid: str):
        if uid in self.link_connections.keys():
            del self.link_connections[uid]

    def disco_all_Conn(self):
        # all_connections(): every connection on channel 0 too (the dict of get_all_connections holds one)
        for conn in self.all_connections():
            conn.conn_disco()
            conn.conn_disco()    # Hard Disco

    def disco_conn_fm_port(self, port_id: int):
        port = self._popt_handler.get_port_by_index(port_id)
        if hasattr(port, 'disco_all_conns'):
            port.disco_all_conns()
            return True
        return False

    def new_outgoing_connection(self,  # NICE ..
                                dest_call: str,
                                own_call: str,
                                via_calls=None,     # Auto lookup in MH if not exclusive Mode
                                port_id=-1,         # -1 Auto lookup in MH list
                                axip_add=('', 0),   # AXIP Adress
                                exclusive=False,    # True = no lookup in MH list
                                link_conn=None,     # Linked Connection AX25Conn
                                channel=1,          # Channel/Connection Index = Channel-ID
                                is_service=False,
                                stat_cfg_fallback='',   # station config to borrow (routing digi)
                                ):
        """ Handels New Outgoing Connections for CLI and LINKS """
        # Telnet guest (call not proven, KOORDINATION>CLI-55 (A)): never on air under the claimed
        # call. Second line below the CLI rule (is_unproven_guest), also behind a local link.
        from UserDB.rights_manager import fixed_rights_level
        if link_conn is not None and fixed_rights_level(link_conn):
            logger.warning(f'Outgoing connection for unproven guest {own_call} refused')
            return False, 'Error: Not allowed'
        # Incoming Parameter Check
        if axip_add is None:
            axip_add = USER_DB.get_AXIP(dest_call)
        if via_calls is None:
            via_calls = []
        if not dest_call or not own_call:
            return False, 'Error: Invalid Call'
        mh_entry = self._mh().mh_get_data_fm_call(dest_call, port_id)
        if not exclusive:
            if mh_entry:
                if mh_entry.all_routes:
                    if not via_calls:
                        mh_vias = mh_auto_route(mh_entry)
                        mh_vias.reverse()
                        via_calls = mh_vias
        if not axip_add[0]:
            if via_calls:
                axip_add = self._mh().get_AXIP_fm_DB_MH(via_calls[0])
            else:
                axip_add = self._mh().get_AXIP_fm_DB_MH(dest_call)
            # axip_add = tuple(mh_entry.axip_add)
        if port_id == -1 and mh_entry:
            port_id = int(mh_entry.port_id)
        if port_id not in self._popt_handler.port_manager.ax25_ports.keys():
            return False, 'Error: Invalid Port'
        if self._popt_handler.port_manager.ax25_ports[port_id].dualPort_primaryPort:
            port_id = self._popt_handler.port_manager.ax25_ports[port_id].dualPort_primaryPort.port_id
        # link_conn from a port that limits the target ports (Telnet port: allowed ports per port cfg)
        port_gate = getattr(getattr(link_conn, 'own_port', None), 'link_port_allowed', None)
        if port_gate is not None and not port_gate(port_id, link_conn):
            return False, f'Error: Port {port_id} not allowed'
        if self._popt_handler.port_manager.ax25_ports[port_id].port_typ == 'AXIP':
            if not axip_add:
                return False, f'Error: No AXIP Address - PORT-ID: {port_id}'
            if not axip_add[0]:
                return False, f'Error: No AXIP Address - PORT-ID: {port_id}'
        # a digi twice (given via_calls, or the link digi in front): clear answer instead of 'Busy'.
        # build_new_connection (DEV-AX25, 3a) refuses it as well, as the last guard
        port = self._popt_handler.port_manager.ax25_ports[port_id]
        out_path = getattr(port, 'outgoing_path', None)
        try:
            dup = duplicate_digi(out_path(link_conn, via_calls) if callable(out_path) else via_calls)
        except Exception:
            dup = duplicate_digi(via_calls)
        if dup:
            return False, f'{ERR_DUP_DIGI} {dup}'
        connection = self._popt_handler.port_manager.ax25_ports[port_id].build_new_connection(own_call=own_call,
                                                                   dest_call=dest_call,
                                                                   via_calls=via_calls,
                                                                   axip_add=axip_add,
                                                                   link_conn=link_conn,
                                                                   stat_cfg_fallback=stat_cfg_fallback,
                                                                   # digi_conn=digi_conn
                                                                   )

        if connection:
            # if link_conn or digi_conn:
            if link_conn:
                is_service = True
            self.insert_new_connection_PH(new_conn=connection, ind=channel, is_service=is_service)
            # connection.link_connection(link_conn) # !!!!!!!!!!!!!!!!!
            user_db_ent = USER_DB.get_entry(dest_call, add_new=False)
            # logbook line: written by send_sys_Msg_to_gui (one line per event)
            if user_db_ent:
                if user_db_ent.Name:
                    ret_msg = f'*** Link Setup to {dest_call} '
                    if user_db_ent.Name:
                        ret_msg += f' - ({user_db_ent.Name})'
                    if user_db_ent.Distance:
                        ret_msg += f' - {round(user_db_ent.Distance)} km '
                    ret_msg += f'> Port {port_id}'
                    connection.send_sys_Msg_to_gui('\r' + ret_msg + '\r')
                    return connection , '\r' + ret_msg + '\r'
            connection.send_sys_Msg_to_gui(f'\r*** Link Setup to {dest_call} > Port {port_id}\r')
            return connection, f'\r*** Link Setup to {dest_call} > Port {port_id}\r'
        LOG_BOOK.info(fmt_logbook(int(channel), own_call, '*** Busy. No free SSID available.',
                                  ' '.join([str(dest_call)] + (['>'.join(via_calls)] if via_calls else [])),
                                  int(port_id)))
        return False, '\r*** Busy. No free SSID available.\r'

    def get_connections_by_uid(self, uid: str):
        for port_id, port in self._popt_handler.port_manager.ax25_ports.items():
            if not port:
                continue
            all_port_conn = port.connections
            if uid not in all_port_conn:
                continue
            return all_port_conn[uid]
        return self.l4_sessions.get(uid, None)

    def _scan(self, with_null: bool):
        """ under _ch_lock: ({channel: first connection}, [(name, conn, ch) of further connections on a channel]) """
        found = []
        for port_id, port in list(self._popt_handler.port_manager.ax25_ports.items()):
            if not port:
                continue
            for conn_key, conn in list(port.connections.items()):
                if conn and (conn.ch_index or with_null):  # Not Channel 0 unless with_null is True
                    found.append((f'{conn_key} on Port {port_id}', conn))
        for uid, conn in list(self.l4_sessions.items()):
            if conn and (conn.ch_index or with_null):
                found.append((f'L4 {uid}', conn))
        found += self._pending_seen(found)
        ret = {}
        twins = []
        for name, conn in found:
            ch = int(conn.ch_index)
            if ch in ret:
                if not ch:
                    continue        # channel 0: no channel, no collision (KOORDINATION>CORE-53)
                twins.append((name, conn, ch))
            else:
                ret[ch] = conn
        return ret, twins

    def forget_pending(self, conn):
        """ the connection ended (maybe before any scan saw it in its port): its channel is free (B1) """
        with self._ch_lock:
            if self._ch_pending:
                self._ch_pending.pop(id(conn), None)

    def _pending_seen(self, found) -> list:
        """ under _ch_lock: the connections that got a channel and are not yet in a port or the L4 sessions
            (B1: an incoming link inside its constructor) - their channel counts as taken. Seen ones and old
            ones (CH_PENDING_S: a constructor that failed) are forgotten """
        pending = self._ch_pending
        if not pending:
            return []
        seen = {id(conn) for _name, conn in found}
        now = time.monotonic()
        out = []
        for key, (conn, deadline) in list(pending.items()):
            if key in seen or now > deadline or not conn.ch_index or conn.__dict__.get('_cleaned_up'):
                del pending[key]
            else:
                out.append((f'{getattr(conn, "uid", "?")} (new)', conn))
        return out

    def get_all_connections(self, with_null=False):
        """
        {channel: connection} of the AX.25 connections of all ports and the NET/ROM L4 sessions, a new dict.
        Channel 0 (no channel yet) only with with_null. A pure read (S2 order 1d, AP-4): it changes no ch_index,
        so a channel cannot move between a query of the user interface and its command.
        Two connections on one channel can only come from code that sets ch_index itself (the assignment runs
        under _ch_lock): the first one is in the dict, the other is repaired by repair_channel_twins() in the next
        core tasker second (all_connections() lists it meanwhile).
        Channel 0 is no channel: many connections have it at the same time (linked sessions such as the
        uplink of a local link, connections not yet assigned). They are never moved, the dict holds the
        first of them; all of them: all_connections().
        """
        with self._ch_lock:
            ret, _twins = self._scan(with_null)
        return ret

    def repair_channel_twins(self) -> int:
        """ core tasker check step (every second, S2 order 1d): of two connections on a channel the one that came
        first (time_start; P151: whatever its port or kind - not the one the scan happens to find first) keeps it,
        the newer one gets the next free channel of its range (from 1, service from SERVICE_CH_START), logged with
        both uids and start times; the GUI is told after the lock. Number of connections moved """
        moved = []
        with self._ch_lock:
            ret, twins = self._scan(False)
            for name, conn, ch in twins:
                keeper = ret[ch]
                if _started(conn) < _started(keeper):
                    conn, keeper = keeper, conn         # the newer one goes, the established QSO stays
                    ret[ch] = keeper
                    name = _conn_name(conn)
                conn.ch_index = new_ch = _next_free_ch(ret, SERVICE_CH_START if ch >= SERVICE_CH_START else 1)
                ret[new_ch] = conn
                moved.append((name, ch, new_ch, conn, keeper))
        for name, ch, new_ch, conn, keeper in moved:
            # WARNING since R68 B1: repaired here; the known cause (a link inside its constructor) is closed by
            # _ch_pending - one left over is no lost connection, both links go on
            logger.warning(f"Connection-Manager: {name} had the same channel {ch} as another one, now {new_ch} "
                           f"(moved {_conn_tag(conn)}, kept {_conn_tag(keeper)})")
        if moved:
            self._gui_conn_btn_update()
        return len(moved)

    def all_connections(self) -> list:
        """ every AX.25 connection of all ports and every L4 session, also the many on channel 0; a new list,
            changes no ch_index """
        ret = []
        for port in list(self._popt_handler.port_manager.ax25_ports.values()):
            if not port:
                continue
            ret.extend(conn for conn in list(port.connections.values()) if conn)
        ret.extend(conn for conn in list(self.l4_sessions.values()) if conn)
        return ret

    def get_free_ssid_s_fm_call(self, call: str):
        all_ownCalls = POPT_CFG.get_all_stationCalls()
        if call not in all_ownCalls:
            return []
        res_ssid = list(range(16))
        all_conn = self.get_all_connections()
        for ch_id, conn in all_conn.items():
            if str(conn.my_call) != call:
                continue
            try:
                ssid = int(str(conn.my_call_str).split('-')[-1])
            except ValueError:
                ssid = 0
            if ssid not in res_ssid:
                #logger.warning(self._logTag + "get_free_ssid_s_fm_call:")
                #logger.warning(self._logTag + f"  Double SSID({ssid}) for {call}")
                continue
            res_ssid.remove(ssid)
        return res_ssid



    """
    @staticmethod
    def disco_Conn(conn):
        if conn:
            conn.conn_disco()

    def is_all_disco(self):
        all_conn = self.get_all_connections(with_null=True)
        for k in list(all_conn.keys()):
            if all_conn[k]:
                return bool(all_conn[k].is_dico())
        return True
    """
    """
    @staticmethod
    def is_disco(conn):
        if not conn:
            return True
        if not hasattr(conn, 'is_disco'):
            return True
        return conn.is_disco()
    """