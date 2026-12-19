""" Facade of the converse for the rest of PoPT (popt_core, cliConv).

The work is done by the Tk-free engine in converse/; this module keeps the old class
names and methods. Users are keyed by their connection object, not by ch_index (F8:
L4 sessions and Telnet share ch_index values with AX.25 connections).
"""
from cfg.constant import LO_CONV_DEF_CH_NAME, VER, CLI_TYP_NODE
from cfg.logger_config import logger
from converse.engine import ConverseEngine


class ConverseChannel:
    """ Read-only view of one engine channel (compatibility) """

    def __init__(self, engine: ConverseEngine, number: int):
        self._engine = engine
        self._channel_numb = int(number)

    def get_channel_members(self):
        """ {connection: connection} of the local members (copy) """
        return {handle: handle for handle in self._engine.channel_members(self._channel_numb)}

    def get_channel_name(self):
        if self._channel_numb == 0:
            return str(LO_CONV_DEF_CH_NAME)
        return f"Channel {self._channel_numb}"

    def get_participant_count(self):
        return len(self._engine.channel_members(self._channel_numb))


class LocalConverse:
    def __init__(self, port_handler=None, hostname: str = '', limits: dict = None):
        logger.info("Local-Converse: Init")
        self._port_handler = port_handler
        self._engine = ConverseEngine(hostname=hostname, limits=limits, version=VER)

    @property
    def engine(self) -> ConverseEngine:
        return self._engine

    ##########################################
    def add_participant(self, connection, channel: int = 0, encoding: str = 'UTF-8', sysop: bool = False) -> bool:
        """ Login of a connection. False: refused (e.g. the call is already logged in) """
        def sink(data: bytes, _conn=connection):
            _conn.send_data(data, use_prp=True)
        if not self._engine.hostname:
            self._engine.hostname = ConverseEngine.name_of(self._node_call())
        return self._engine.login(connection,
                                  str(connection.to_call_str),
                                  sink,
                                  encoding=encoding,
                                  channel=channel,
                                  sysop=sysop,
                                  host=str(getattr(connection, 'my_call_str', '') or ''))

    def remove_participant(self, connection, reason: str = '/quit'):
        """ Safe to call more than once (conn_cleanup runs on every cron tick in L3 state 0) """
        self._engine.logout(connection, reason)

    def is_participant(self, connection) -> bool:
        return self._engine.is_logged_in(connection)

    def on_line(self, connection, line: bytes) -> bool:
        """ One input line without CR. False: the user has left the converse """
        return self._engine.on_line(connection, line)

    def broadcast_to_channel(self, message: bytes, connection):
        """ Text of a participant to its channel (old API) """
        for line in bytes(message).replace(b'\n', b'\r').split(b'\r'):
            if line and not line.startswith(b'/'):
                self._engine.on_line(connection, line)

    def broadcast_sysMsg_to_converse(self, message: bytes, connection=None):
        self._engine.system_message(bytes(message).decode('UTF-8', 'replace').strip('\r'),
                                    exclude=connection)

    def _node_call(self) -> str:
        """ Converse host name: the node call of the routing, else the first NODE station
        (sorted), else '' (then the engine takes the own call of the first login) """
        try:
            engine = self._port_handler.get_routing_engine() if self._port_handler is not None else None
            call = str(getattr(engine, 'node_call', '') or '')
            if call:
                return call
            from cfg.popt_config import POPT_CFG
            nodes = sorted(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_NODE))
            return nodes[0] if nodes else ''
        except Exception as ex:
            logger.warning(f"Converse: no node call for the host name: {ex}")
            return ''

    ##########################################
    def user_rows(self) -> list:
        """ Read only (USER command, DEV-CLI): one row per local participant """
        rows = []
        for handle, user in self._engine.user_items():
            rows.append({'call': user['call'], 'channel': user['channel'], 'conn': handle,
                         'since': user['since'], 'via': 'local'})
        return rows

    def get_participant_count(self):
        return self._engine.user_count()

    def get_channels(self):
        return {n: ConverseChannel(self._engine, n) for n in self._engine.channel_numbers()}

    def get_channel(self, ch_id: int):
        if ch_id not in self._engine.channel_numbers():
            return None
        return ConverseChannel(self._engine, ch_id)

    def get_channel_name(self, ch_id):
        ch = self.get_channel(ch_id)
        return ch.get_channel_name() if ch is not None else ''

    def snapshot(self) -> dict:
        return self._engine.snapshot()

    ##########################################
    def tick(self):
        self._engine.tick()

    def shutdown(self, reason: str = 'shutdown'):
        self._engine.shutdown(reason)

    def close_converse(self):
        self._engine.shutdown()
