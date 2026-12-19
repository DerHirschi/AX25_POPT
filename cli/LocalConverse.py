import threading
from datetime import datetime

from cfg.constant import LO_CONV_DEF_CH_NAME
from cfg.logger_config import logger
from cfg.log_helpers import safe_text


class ConverseChannel:
    def __init__(self, channel_name: str, channel_number: int):
        self._channel_name = channel_name
        self._channel_numb = channel_number
        self._members = {}
        # Port threads, L4 sessions and Telnet call in concurrently: iterate over copies only
        self._lock    = threading.RLock()

    def add_member(self, connection):
        conn_id = int(connection.ch_index)
        with self._lock:
            if conn_id in self._members:
                logger.warning(f'Member TermCH: {conn_id} already in Channel: {self._channel_name}')
                self.remove_member(self._members[conn_id])
            self._members[conn_id] = connection
        return True

    def remove_member(self, connection):
        conn_id = int(connection.ch_index)
        with self._lock:
            if conn_id not in self._members:
                logger.debug(f'Member TermCH: {conn_id} not in Channel: {self._channel_name}')
                return False
            del self._members[conn_id]
        return True

    #######################################
    def channel_broadcast(self, message: bytes, connection):
        own_conn_id   = int(connection.ch_index)
        own_conn_call = str(connection.to_call_str)
        prompt = f"{self._channel_numb}:{own_conn_call}> ".encode('UTF-8', 'ignore')
        message = prompt + message
        for conn_id, conn in self.get_channel_members().items():
            if conn_id == own_conn_id:
                continue
            conn.send_data(message, use_prp=True)

    #######################################
    def get_channel_members(self):
        with self._lock:
            return dict(self._members)

    def get_channel_name(self):
        return str(self._channel_name)

    #######################################
    def get_participant_count(self):
        with self._lock:
            return int(len(self._members))

    #######################################
    def close_conv_channel(self):
        with self._lock:
            self._members.clear()


class LocalConverse:
    def __init__(self, port_handler):
        logger.info("Local-Converse: Init")
        #self._port_handler = port_handler
        self._participants = {}  # Dictionary: {conn_id: channel_id}
        # Join/leave must be atomic against other port threads
        self._lock         = threading.RLock()
        self._channels     = {
            0: ConverseChannel(LO_CONV_DEF_CH_NAME, 0)
        }

    def add_participant(self, connection):
        """Fügt einen Teilnehmer zum Kanal hinzu"""
        conn_id = int(connection.ch_index)
        with self._lock:
            self._participants[conn_id] = 0
            self._channels[0].add_member(connection)
        self.broadcast_sysMsg_to_converse(
            f"{0}:{connection.to_call_str} has joined the Converse".encode('UTF-8', 'ignore'),
            connection)
        logger.debug(f"Channel 0: Added participant {conn_id}")

    def remove_participant(self, connection):
        """Entfernt einen Teilnehmer aus dem Kanal"""
        conn_id = int(connection.ch_index)
        with self._lock:
            if conn_id not in self._participants:
                # Already left: conn_cleanup() runs on every cron tick in L3 state 0
                return
            ch_id, ch = self._get_members_channel(connection)
            del self._participants[conn_id]
        self.broadcast_sysMsg_to_converse(
            f"{ch_id}:{connection.to_call_str} is leaving the Converse".encode('UTF-8', 'ignore'),
            connection)

        if hasattr(ch, 'remove_member'):
            ch.remove_member(connection)
        else:
            logger.warning(f"Converse: {connection.to_call_str} left, but channel {ch_id} does not exist")
        logger.debug(f"Converse {ch_id}: Removed participant {conn_id}")

    def broadcast_to_channel(self, message: b'', connection):
        """Sendet eine Nachricht an alle Teilnehmer außer dem Sender"""
        ch_id, ch = self._get_members_channel(connection)
        if ch is None:
            return
        ch.channel_broadcast(message, connection)
        # No user text in the log (user data), only who and how much
        logger.debug(f"Converse CH {ch_id}: message from {connection.to_call_str}, len={len(message)}")

    def broadcast_sysMsg_to_converse(self, message: b'', connection):
        conn_id = int(connection.ch_index)
        prompt = f"*** ({datetime.now().strftime('%H:%M:%S')}) - ".encode('UTF-8', 'ignore')
        message = prompt + message + b'\r'
        for ch_id, channel in self.get_channels().items():
            for ch_conn_id, connection in channel.get_channel_members().items():
                if conn_id == ch_conn_id:
                    continue
                connection.send_data(message)
        logger.debug(f"Converse: system message: {safe_text(message.decode('UTF-8', 'replace'))}")

    ##########################################
    def _get_members_channel(self, connection):
        conn_id = int(connection.ch_index)
        with self._lock:
            ch_id = self._participants.get(conn_id)
        channel = self._channels.get(ch_id, None)
        if channel is None:
            logger.warning(f"Converse: {connection.to_call_str} is not in a channel (channel {ch_id})")
        return ch_id, channel

    ##########################################
    def get_participant_count(self):
        """Gibt die Anzahl der Teilnehmer im Kanal zurück"""
        with self._lock:
            return len(self._participants)

    #####################################
    def get_channels(self):
        with self._lock:
            return dict(self._channels)

    def get_channel(self, ch_id: int):
        with self._lock:
            return self._channels.get(ch_id, None)

    def get_channel_name(self, ch_id):
        if ch_id not in self._channels:
            return ''
        return self._channels[ch_id].get_channel_name()

    #####################################
    def close_converse(self):
        with self._lock:
            for ch_name, channel in self._channels.items():
                channel.close_conv_channel()
            self._participants = {}
