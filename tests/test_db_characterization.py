""" DEV-DB round D1: characterization of sql_db as it is today (ai-dev cb98a6f8).

These tests pin the current behaviour before sql_db is reworked (lock, split into modules, schema versions):
public method names, result row shapes (readers access rows by position), write effects, and the MySQL/SQLite
schema parity. Known bugs are pinned as they are today in the class TestKnownBugs; each test names the bug id
from DEV-DB/berichte/BERICHT_DB_ANALYSE.md and is turned around in the round that fixes it.

In-memory SQLite and a MySQL stand-in only; no files, no network. All data is invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import re
import threading
import time
import unittest
from datetime import datetime

from sql_db import sql_str
from sql_db.db_statistic import stat_tables
from sql_db.db_main import SQL_Database
from sql_db.sql_Error import SQLIntegrityError, SQLSyntaxError
from db_fixtures import (DEST_BBS, OTHER, OWN, OWN_BBS, STAT_TIME, lock_is_free, make_memory_db, make_mysql_db,
                         make_sqlite_backend)

PUBLIC_METHODS = [
    'PortStat_delete_data', 'PortStat_get_data_f_port', 'PortStat_get_data_f_port_range', 'PortStat_insert_data',
    'aprsWX_delete_call', 'aprsWX_delete_data', 'aprsWX_delete_older', 'aprsWX_flush_pending',
    'aprsWX_get_data_f_CLItree',
    'aprsWX_get_data_f_call', 'aprsWX_get_data_f_wxTree', 'aprsWX_get_series', 'aprsWX_get_stations',
    'aprsWX_insert_data', 'bbs_add_in_marks', 'bbs_get_in_marks',
    'bbs_ack_fwdQ_by_FWD_ID', 'bbs_ack_outMsg_by_BID', 'bbs_check_fwdID_exists',
    'bbs_check_mid_exists', 'bbs_count_active', 'bbs_del_fwdQ_by_FWDID', 'bbs_del_in_msg_by_BID',
    'bbs_del_in_msg_by_BID_list', 'bbs_del_old_pn_msg_by_call', 'bbs_del_out_msg_by_BID',
    'bbs_del_out_msg_by_BID_list', 'bbs_del_pn_in_msg_by_IDs', 'bbs_del_sv_msg_by_MID',
    'bbs_fwd_paths_delete_older', 'bbs_fwd_q_reoffer', 'bbs_fwd_q_tries', 'bbs_get_MID',
    'bbs_get_bl_msg_Tab_for_CLI', 'bbs_get_bl_msg_Tab_for_GUI', 'bbs_get_bl_msg_by_msg_id',
    'bbs_get_bl_msg_for_GUI', 'bbs_get_fwdPaths', 'bbs_get_fwdPaths_lowHop', 'bbs_get_fwdPaths_mostCurrent',
    'fwd_paths_migrate_columns',
    'bbs_get_fwd_q_Tab_for_BBS_gui', 'bbs_get_fwd_q_Tab_for_GUI', 'bbs_get_fwd_q_Tab_for_PMS',
    'bbs_get_hold_Tab_for_BBS_gui', 'bbs_get_in_msg_by_BID', 'bbs_get_in_msg_by_MID', 'bbs_get_l_at',
    'bbs_get_l_from', 'bbs_get_l_to', 'bbs_get_ll', 'bbs_get_msg_fm_outTab_by_mid', 'bbs_get_msg_fwd_check',
    'bbs_get_new_pn_calls', 'bbs_get_new_pn_msgCount_for_Call', 'bbs_get_outMsg_by_BID', 'bbs_get_out_Tab_for_GUI',
    'bbs_get_out_msg_by_MID', 'bbs_get_out_msg_for_GUI', 'bbs_get_pn_msg_Tab_by_call', 'bbs_get_pn_msg_Tab_for_GUI',
    'bbs_get_pn_msg_Tab_for_PMS', 'bbs_get_pn_msg_by_msg_id', 'bbs_get_sv_msg_Tab_for_GUI',
    'bbs_get_sv_msg_for_GUI', 'bbs_get_trash_inTab_for_BBS_gui', 'bbs_get_trash_outTab_for_BBS_gui',
    'bbs_in_empty_at', 'bbs_in_set_empty_at',
    'bbs_insert_incoming_msg_to_fwd', 'bbs_insert_local_msg_to_fwd', 'bbs_insert_msg_fm_fwd',
    'bbs_insert_msg_to_fwd', 'bbs_insert_new_msg', 'bbs_outMsg_release_all_wait', 'bbs_outMsg_release_wait_by_list',
    'bbs_outMsg_wait_by_FWD_ID', 'bbs_set_all_bl_msg_notNew', 'bbs_set_all_pn_msg_notNew',
    'bbs_set_all_pn_msg_notNew_for_call', 'bbs_set_fwd_q_fwdActive', 'bbs_set_in_msg_notNew',
    'bbs_trash_in_msg_by_MID', 'bbs_trash_out_msg_by_MID', 'bbs_unhold_msg_by_BID', 'bbs_update_out_msg',
    'bbs_web_in_count', 'bbs_web_in_get', 'bbs_web_in_page', 'bbs_web_in_set_read', 'bbs_web_out_page',
    'bbs_web_rubrics',
    'bbs_search_in', 'bbs_search_out',
    'bbs_reroute_cleanup', 'bbs_reroute_for', 'bbs_reroute_get', 'bbs_reroute_take',
    'bbs_hk_archive_rows', 'bbs_hk_candidates', 'bbs_hk_counts', 'bbs_hk_expire', 'bbs_hk_purge', 'bbs_hk_restore',
    'bbs_hk_seen',
    'bbs_pop3_get', 'bbs_pop3_list', 'bbs_pop3_set_read', 'bbs_pop3_update',       # BBS-126: the POP3 maildrop
    'bbs_nntp_by_bid', 'bbs_nntp_get', 'bbs_nntp_groups', 'bbs_nntp_numbers', 'bbs_nntp_over',     # BBS-141: NNTP
    'bbs_nntp_over_bid', 'bbs_nntp_stat', 'bbs_nntp_step',
    'bbs_mark_get', 'bbs_mark_set', 'bbs_set_in_msg_new', 'bbs_set_out_flag_by_MID',
    'index_build_running', 'pending_indexes', 'start_index_build', 'stop_index_build', 'wait_index_build',
    'schema_marker_get', 'schema_marker_set', 'stat_delete_older', 'stat_drop_duplicate_minutes',
    'stat_duplicate_minutes', 'stat_oldest', 'stat_roll_up', 'stat_rows', 'stat_station_day_add',
    'stat_station_day_delete_older', 'stat_station_day_list', 'stat_uptime_delete_older', 'stat_uptime_list',
    'stat_uptime_seen', 'stat_uptime_start',
    'bbs_bid_add_foreign', 'bbs_bid_allocate', 'bbs_bid_backfill', 'bbs_bid_counter', 'bbs_bid_exists', 'bbs_bid_get',
    'bbs_bid_set_ref',
    'gb_add', 'gb_count', 'gb_delete', 'gb_list', 'gb_list_ex', 'gb_migrate_columns', 'gb_pin', 'gb_pinned_total',
    'gb_total',
    'bbs_in_paths_page', 'bbs_net_edges_since', 'bbs_net_edges_upsert', 'bbs_net_hint_get', 'bbs_net_hint_set',
    'bbs_net_hints', 'bbs_net_node_upsert', 'bbs_net_nodes', 'bbs_net_origins_since', 'bbs_net_origins_upsert',
    'bbs_net_prune', 'bbs_fwd_q_move', 'bbs_db_size', 'bbs_hold_apply', 'bbs_hold_by_bid', 'bbs_hold_by_hand', 'bbs_hold_counts', 'bbs_hold_get', 'bbs_hold_list',
    'bbs_hold_log_list', 'bbs_hold_log_prune', 'bbs_trash_apply', 'mysql_check', 'mysql_export',
    'start_checkpointer', 'stop_checkpointer', 'wal_checkpoint', 'wal_checkpoint_stats', 'wal_pace',
    'db_state', 'add_state_listener', 'remove_state_listener',     # L2: state of the connection for the user
    'stat_migrate_columns', 'stat_tx_add', 'stat_tx_sums',
    'peer_params_count', 'peer_params_delete', 'peer_params_get', 'peer_params_paclen_rows', 'peer_params_purge',
    'peer_params_put',
    'peer_params_update', 'peer_params_migrate',
    'net_event_add', 'net_inventory_purge', 'net_inventory_write', 'net_seen_call', 'net_link_day_add', 'net_link_upsert',
    'net_links', 'net_node_profile_get', 'net_node_profile_upsert', 'net_port_sync', 'net_pos_hist_add',
    'net_seen_day_add', 'net_station_get', 'net_station_info',
    'net_station_upsert', 'net_stations', 'net_summary',
    'check_tables_exists', 'close_db', 'conn_hist_count', 'conn_hist_delete_all', 'conn_hist_delete_older', 'conn_hist_import',
    'conn_hist_insert', 'conn_hist_page', 'conn_hist_route_stats', 'conn_hist_set_image_typ', 'create_db_tables',
    'db_commit', 'fwd_node_get',
    'pms_copy_outMsg_by_MID',
    'pms_get_active_fwd_q', 'pms_get_active_fwd_q_for_GUI', 'pms_get_bid', 'pms_get_fwd_q_for_GUI',
    'pms_save_outMsg_by_MID',
    'pms_setFlag_fwdQ_by_MID', 'pms_setFlag_outMsg_by_MID', 'pms_set_bid', 'transaction', 'update_db_tables',
]

# (method, args, row count, row length, first column of each row) on make_memory_db(all_states=True)
ROW_SHAPES = [
    ('PortStat_get_data_f_port', (1,), 1, 28, [1]),
    ('PortStat_get_data_f_port_range', (1, datetime(2026, 12, 1)), 1, 28, [1]),
    ('bbs_get_bl_msg_Tab_for_CLI', (), 2, 9, [1, 5]),
    ('bbs_get_bl_msg_Tab_for_GUI', (), 2, 10, [1, 5]),
    ('bbs_get_bl_msg_by_msg_id', (1,), 1, 16, [1]),
    ('bbs_get_bl_msg_for_GUI', ('B1',), 1, 16, [1]),
    ('bbs_get_fwdPaths', (), 1, 11, [DEST_BBS + '>' + OWN_BBS]),
    ('bbs_get_fwdPaths_lowHop', (DEST_BBS,), 1, 3, [DEST_BBS]),
    ('bbs_get_fwdPaths_mostCurrent', (DEST_BBS,), 1, 3, [DEST_BBS]),
    ('bbs_get_fwd_q_Tab_for_BBS_gui', (), 2, 13, [1, 2]),
    ('bbs_get_fwd_q_Tab_for_GUI', (), 2, 11, ['O1', 'O2']),
    ('bbs_get_fwd_q_Tab_for_PMS', ([OWN],), 2, 11, ['O1', 'O2']),
    ('bbs_get_hold_Tab_for_BBS_gui', (), 1, 10, [7]),
    ('bbs_get_in_msg_by_BID', ('P1',), 1, 16, [2]),
    ('bbs_get_in_msg_by_MID', (2,), 1, 15, ['P']),
    ('bbs_get_l_at', (OWN_BBS, OWN), 1, 10, [5]),
    ('bbs_get_l_from', ('MD1XYZ',), 2, 10, [5, 1]),
    ('bbs_get_l_to', (OTHER, OWN), 1, 10, [8]),
    ('bbs_get_msg_fwd_check', (), 1, 16, [8]),
    ('bbs_get_outMsg_by_BID', (['O1', 'O2'],), 2, 4, ['O1', 'O2']),
    ('bbs_get_out_Tab_for_GUI', (), 3, 10, ['O1', 'O2', '']),
    ('bbs_get_out_msg_by_MID', (1,), 1, 13, ['P']),
    ('bbs_get_out_msg_for_GUI', ('O1',), 1, 17, [1]),
    ('bbs_get_pn_msg_Tab_by_call', (OWN,), 1, 9, [2]),
    ('bbs_get_pn_msg_Tab_for_GUI', (), 5, 10, [2, 3, 4, 7, 8]),
    ('bbs_get_pn_msg_Tab_for_PMS', ([OWN, OTHER],), 5, 10, ['P1', 'P2', 'P3', 'P4', 'P5']),
    ('bbs_get_pn_msg_by_msg_id', (2, OWN), 1, 16, [2]),
    ('bbs_get_sv_msg_Tab_for_GUI', (), 1, 8, [3]),
    ('bbs_get_sv_msg_for_GUI', (1,), 1, 17, [1]),
    ('bbs_get_trash_inTab_for_BBS_gui', (), 1, 10, [6]),
    ('bbs_get_trash_outTab_for_BBS_gui', (), 1, 10, [4]),
    ('fwd_node_get', (), 1, 10, [DEST_BBS]),
    ('pms_get_active_fwd_q', (), 2, 16, ['O1-' + DEST_BBS, 'O2-' + DEST_BBS]),
    ('pms_get_active_fwd_q_for_GUI', (), 2, 12, ['O1-' + DEST_BBS, 'O2-' + DEST_BBS]),
    ('pms_get_fwd_q_for_GUI', (False,), 2, 12, ['O1-' + DEST_BBS, 'O2-' + DEST_BBS]),
]

WX = {
    'from': 'MD1WX', 'to': 'APRS', 'via': 'MD1GW', 'path': ['MD1GW', 'qAR'], 'port_id': 1, 'symbol': '_',
    'symbol_table': '/', 'locator': 'JO00aa00', 'distance': 3.14, 'latitude': 50.0, 'longitude': 10.0,
    'raw_timestamp': '191200z', 'comment': 'test wx',
    'weather': {'pressure': 1013.25, 'humidity': 80, 'temperature': 2.04, 'wind_direction': 90, 'wind_gust': 3.0,
                'wind_speed': 1.5, 'rain_1h': 0.25, 'rain_24h': 1.0, 'rain_since_midnight': 0.5, 'luminosity': 120},
}

FWD_MSG = {
    'bid_mid': 'F1', 'sender': 'MD4AAA', 'sender_bbs': 'MD4BBS.#XX.DEU.EU', 'receiver': OWN,
    'recipient_bbs': OWN_BBS, 'subject': 'hello', 'message_type': 'P', 'flag': 'IN', 'message_size': '12',
    'msg': b'line1\r\nline2', 'header': b'R:261219/0500Z\r\n', 'time': '2026-12-19 05:00:00',
    'path': [], 'fwd_path': [],
}


def table_columns(create_sql: str) -> list:
    """ Column names of a CREATE TABLE text, in order (constraint lines skipped). """
    body = create_sql[create_sql.index('(') + 1:create_sql.rindex(')')]
    cols = []
    for part in re.split(r',\s*(?![^()]*\))', body):
        part = part.strip()
        if not part or re.match(r'(PRIMARY|UNIQUE|KEY|INDEX|CONSTRAINT|FOREIGN)\b', part, re.I):
            continue
        cols.append(part.split()[0].strip('`'))
    return cols


class TestInventory(unittest.TestCase):
    """ The public interface of SQL_Database; the split into modules (D3) must keep it. """

    def test_public_methods(self):
        names = sorted(n for n, _ in inspect.getmembers(SQL_Database, inspect.isfunction) if not n.startswith('_'))
        self.assertEqual(names, sorted(PUBLIC_METHODS))


class TestSchemaParity(unittest.TestCase):
    """ MySQL and SQLite DDL: same tables, same column names in the same order (rows are read by position). """

    PAIRS = [
        (sql_str.SQL_BBS_TABLES, sql_str.SQLITE_BBS_TABLES),
        (sql_str.APRS_TABLES, sql_str.SQLITE_APRS_TABLES),
        (sql_str.PORT_STATISTIK_TAB, sql_str.SQLITE_PORT_STATISTIK_TAB),
        (sql_str.CONN_HIST_TABLES, sql_str.SQLITE_CONN_HIST_TABLES),
        (stat_tables(True), stat_tables(False)),
    ]

    def test_same_tables_and_columns(self):
        for mysql_tabs, sqlite_tabs in self.PAIRS:
            self.assertEqual(sorted(mysql_tabs), sorted(sqlite_tabs))
            for tab in mysql_tabs:
                self.assertEqual(table_columns(mysql_tabs[tab]), table_columns(sqlite_tabs[tab]), tab)

    def test_parser_matches_sqlite(self):
        conn = make_sqlite_backend().conn
        for _, sqlite_tabs in self.PAIRS:
            for tab, ddl in sqlite_tabs.items():
                if 'IF NOT EXISTS' in ddl:
                    conn.execute(ddl)                   # tables make_sqlite_backend does not create (S2b)
                real = [r[1] for r in conn.execute(f"PRAGMA table_info(`{tab}`)")]
                self.assertEqual(table_columns(ddl), real, tab)


class TestRowShapes(unittest.TestCase):
    """ Result rows of the read methods: count, length, first column. """

    def setUp(self):
        self.db = make_memory_db(all_states=True)

    def test_row_shapes(self):
        for name, args, count, length, first in ROW_SHAPES:
            with self.subTest(name):
                rows = getattr(self.db, name)(*args)
                self.assertEqual(len(rows), count)
                self.assertEqual({len(r) for r in rows}, {length})
                self.assertEqual([r[0] for r in rows], first)

    def test_scalar_results(self):
        self.assertIs(self.db.bbs_check_fwdID_exists('O1-' + DEST_BBS), True)
        self.assertIs(self.db.bbs_check_mid_exists('P1'), True)
        self.assertIs(self.db.bbs_check_mid_exists('NOPE'), False)
        self.assertEqual(self.db.bbs_get_MID(), 4)
        self.assertEqual(self.db.pms_get_bid(), 4)
        self.assertEqual(self.db.bbs_get_new_pn_msgCount_for_Call(OTHER), 2)

    def test_out_msg_as_dict(self):
        msg = self.db.bbs_get_msg_fm_outTab_by_mid(1)
        self.assertEqual(list(msg), ['mid', 'bid_mid', 'sender', 'sender_bbs', 'sender_bbs_call', 'receiver',
                                     'recipient_bbs', 'recipient_bbs_call', 'message_size', 'subject', 'header',
                                     'msg', 'time', 'tx-time', 'utctime', 'message_type', 'flag'])
        self.assertEqual((msg['bid_mid'], msg['msg'], msg['flag']), ('O1', b'm1', 'F'))

    def test_aprs_wx_reads(self):
        self.db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        self.db.db_commit()
        self.assertEqual({len(r) for r in self.db.aprsWX_get_data_f_wxTree()}, {16})
        self.assertEqual({len(r) for r in self.db.aprsWX_get_data_f_CLItree()}, {11})
        self.assertEqual(len(self.db.aprsWX_get_data_f_call('MD1WX')), 1)

    def test_ll_hides_deleted_and_held(self):
        """ B7 fixed (BBS>DB-1, B0.4): LL lists own mails and bulletins, never deleted (DL) or held (H) ones. """
        db = self.db
        db.db.conn.execute("UPDATE pms_in_msg SET flag='H' WHERE MSGID=5")
        self.assertEqual([r[0] for r in db.bbs_get_ll(OWN)], [2, 1])
        self.assertEqual([r[0] for r in db.bbs_get_ll(OTHER)], [8, 4, 3, 1])

    def test_empty_db(self):
        db = make_memory_db(with_data=False)
        self.assertEqual(db.bbs_get_MID(), 0)
        self.assertEqual(db.bbs_get_ll(OWN), [])
        self.assertEqual(db.aprsWX_get_data_f_wxTree(), [])
        self.assertEqual(db.PortStat_get_data_f_port(1), [])
        self.assertEqual(db.PortStat_get_data_f_port(None), [])


class TestWrites(unittest.TestCase):
    """ Effects of write methods on the in-memory DB. """

    def setUp(self):
        self.db = make_memory_db(all_states=True)
        self.conn = self.db.db.conn

    def one(self, query, args=()):
        return self.conn.execute(query, args).fetchone()

    def test_insert_msg_fm_fwd(self):
        self.assertTrue(self.db.bbs_insert_msg_fm_fwd(dict(FWD_MSG)))
        row = self.one("SELECT MSGID, BID, to_call, size, msg, header, flag, typ, new FROM pms_in_msg WHERE BID='F1'")
        # GCV-68: stored with CR line ends (before CR LF became LF)
        self.assertEqual(row, (9, 'F1', OWN, 12, b'line1\rline2', b'R:261219/0500Z\r', 'IN', 'P', 1))

    def test_insert_msg_fm_fwd_rejects(self):
        for key, value in (('bid_mid', ''), ('message_size', 'x'), ('message_type', 'X'), ('receiver', '')):
            with self.subTest(key):
                self.assertFalse(self.db.bbs_insert_msg_fm_fwd(dict(FWD_MSG, **{key: value})))
        self.assertEqual(self.one("SELECT COUNT(*) FROM pms_in_msg")[0], 8)

    def test_flag_changes(self):
        self.db.bbs_set_in_msg_notNew('P1')
        self.assertEqual(self.one("SELECT new FROM pms_in_msg WHERE BID='P1'")[0], 0)
        self.db.bbs_outMsg_wait_by_FWD_ID('O1-' + DEST_BBS)
        self.assertEqual(self.one("SELECT flag, try FROM pms_fwd_q WHERE BID='O1'"), ('SW', 1))
        self.db.bbs_outMsg_release_all_wait()
        self.assertEqual(self.one("SELECT flag FROM pms_fwd_q WHERE BID='O1'")[0], 'S=')
        self.db.bbs_set_all_pn_msg_notNew()
        self.db.bbs_set_all_bl_msg_notNew()
        self.assertEqual(self.one("SELECT SUM(new) FROM pms_in_msg")[0], 0)

    def test_ack_out_msg_partner_hold(self):
        """ BBS>DB-7: a partner's 'H' only marks our out mail; the incoming copy with the same BID keeps its flag. """
        self.conn.execute("UPDATE pms_in_msg SET BID='O1' WHERE MSGID=3")
        self.conn.commit()
        self.db.bbs_ack_outMsg_by_BID('O1', 'H')
        self.assertEqual(self.one("SELECT flag FROM pms_out_msg WHERE BID='O1'")[0], 'H')
        self.assertEqual(self.one("SELECT flag FROM pms_in_msg WHERE BID='O1'")[0], 'E')
        self.assertEqual([r[0] for r in self.db.bbs_get_hold_Tab_for_BBS_gui()], [7])
        self.db.bbs_ack_outMsg_by_BID('O1', 'S+')
        self.assertEqual(self.one("SELECT flag FROM pms_out_msg WHERE BID='O1'")[0], 'S+')
        self.assertEqual(self.one("SELECT flag FROM pms_in_msg WHERE BID='O1'")[0], 'S+')
        self.assertFalse(self.conn.in_transaction)

    def test_fwd_check_resets_flag(self):
        self.assertEqual([r[0] for r in self.db.bbs_get_msg_fwd_check()], [8])
        self.assertEqual(self.one("SELECT flag FROM pms_in_msg WHERE MSGID=8")[0], 'F')

    def test_trash_and_delete(self):
        self.db.bbs_del_sv_msg_by_MID(3)
        self.assertEqual(self.one("SELECT flag FROM pms_out_msg WHERE MID=3")[0], 'DL')
        self.db.bbs_del_fwdQ_by_FWDID(['O2-' + DEST_BBS])
        self.assertEqual(self.one("SELECT flag FROM pms_fwd_q WHERE BID='O2'")[0], 'DL')
        self.db.bbs_trash_out_msg_by_MID([4])
        self.assertIsNone(self.one("SELECT MID FROM pms_out_msg WHERE MID=4"))

    def test_in_mark_table(self):
        """ BBS B0.17 (BBS>DB-5): marks live in pms_in_mark; created on start for old DBs, removed with the mail. """
        old = make_memory_db(with_data=False)
        old.db.conn.execute("DROP TABLE pms_in_mark")
        with self.assertLogs('PoPT', 'INFO'):
            old.check_tables_exists('bbs')
        old.db.conn.execute(sql_str.SQL_CREATE_PMS_IN_MARK_TAB)       # the repair tool: no error on a second run
        mark = "INSERT INTO pms_in_mark (MSGID, BID, mark, ts) VALUES (?,?,'TEXT_INCOMPLETE',?)"
        self.conn.executemany(mark, [(6, 'B3', STAT_TIME), (2, 'P1', STAT_TIME)])
        self.conn.commit()
        self.db.bbs_trash_in_msg_by_MID([6])
        self.assertIsNone(self.one("SELECT MSGID FROM pms_in_msg WHERE MSGID=6"))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT MSGID FROM pms_in_mark")], [2])

    def test_bid_counter(self):
        self.db.pms_set_bid(100)
        self.assertEqual(self.db.pms_get_bid(), 99)
        self.conn.execute("INSERT INTO pms_out_msg (from_call, to_call, type) VALUES (?,?,?)", (OWN, OTHER, 'P'))
        self.assertEqual(self.db.bbs_get_MID(), 100)

    def test_port_stat(self):
        self.db.PortStat_insert_data({'time': '2026-12-19 05:01:00', 'port_id': 2, 'N_pack': 7, 'DATA': 99})
        rows = self.db.PortStat_get_data_f_port(2)
        self.assertEqual([(r[1], r[2], r[3], r[27]) for r in rows], [('2026-12-19 05:01:00', 2, 7, 99)])
        self.assertIsNone(self.db.PortStat_insert_data({'port_id': 2}))
        rng = self.db.PortStat_get_data_f_port_range(1, datetime(2026, 12, 19, 4), datetime(2026, 12, 19, 6), 10)
        self.assertEqual([r[1] for r in rng], [STAT_TIME])
        self.db.PortStat_delete_data()
        self.assertEqual(self.one("SELECT COUNT(*) FROM PortStatistic")[0], 0)

    def test_aprs_wx_delete(self):
        self.db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        self.db.aprsWX_delete_data()
        self.assertEqual(self.one("SELECT COUNT(*) FROM APRSwx")[0], 0)


class TestKnownBugs(unittest.TestCase):
    """ Today's behaviour of known bugs (ids from BERICHT_DB_ANALYSE.md). Each test flips in the round fixing it. """

    def test_b5_wx_call_comma_fixed(self):
        """ B5 fixed (APRS>DB-1 W4): 18 columns, rx_time at 15 (the plot reads it), distance at 16 (the CLI). """
        db = make_memory_db()
        db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        rows = db.aprsWX_get_data_f_call('MD1WX')
        self.assertEqual(len(rows[0]), 18)
        datetime.strptime(rows[0][15], '%Y-%m-%d %H:%M:%S')
        self.assertEqual(rows[0][16], db.db.conn.execute("SELECT distance FROM APRSwx").fetchone()[0])
        self.assertEqual(rows[0][17], '1')

    def test_b6_luminosity_not_stored(self):
        """ B6 (D6): luminosity is read from data_struc['luminosity'] instead of data_struc['weather']. """
        db = make_memory_db()
        db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        db.aprsWX_flush_pending()   # PRIO 164 S3b: a holding StatBatch keeps the row; readers flush first
        self.assertEqual(db.db.conn.execute("SELECT luminosity FROM APRSwx").fetchone()[0], '')


    def test_b16_injection_filter_fixed(self):
        """ B16 fixed (D6, BBS>DB-3; audit A8, KOORDINATION>BBS-244 R82): a harmless text that looks like SQL is
            stored (the INSERT is parameterised), only a hint without the text goes to the log. """
        db = make_memory_db()
        msg = dict(FWD_MSG, msg=b"SQL quiz: what does ' or 1=1 do in a login form?")
        self.assertTrue(db.bbs_insert_msg_fm_fwd(msg))
        self.assertTrue(db.bbs_check_mid_exists('F1'))


class TestLockAndErrors(unittest.TestCase):
    """ D2: RLock instead of the _access flag (B1), driver errors as sql_Error classes, commits for writes (B3),
    safe results with the database switched off (B8). """

    FWD_DUP = ("INSERT INTO pms_fwd_q (FWDID, BID, MID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, "
               "to_bbs_call, fwd_bbs_call, type) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s);")
    FWD_DUP_DATA = ('O1-' + DEST_BBS, 'O1', 1, OWN, OWN_BBS, OWN_BBS, 'MD3AAA', DEST_BBS, DEST_BBS, DEST_BBS, 'P')

    def test_b1_lock_free_after_integrity_error(self):
        db = make_memory_db()
        with self.assertLogs('PoPT', 'ERROR'):
            with self.assertRaises(SQLIntegrityError):
                db._commit_query_bin(self.FWD_DUP, self.FWD_DUP_DATA)
        self.assertTrue(lock_is_free(db))
        self.assertEqual(db.bbs_get_MID(), 2)

    def test_b1_lock_free_after_syntax_error(self):
        db = make_memory_db()
        for call in (lambda: db._commit_query("SELECT * FROM no_such_table;"),
                     lambda: db._send_query_bin("SELECT * FROM no_such_table WHERE a=%s;", (1,))):
            with self.assertLogs('PoPT', 'ERROR'):
                with self.assertRaises(SQLSyntaxError):
                    call()
            self.assertTrue(lock_is_free(db))

    def test_b1_lock_free_after_success(self):
        db = make_memory_db()
        db.bbs_get_ll(OWN)
        self.assertTrue(lock_is_free(db))

    def test_b1_error_in_one_thread_does_not_block_another(self):
        """ Thread A fails inside a transaction, thread B (waiting for the lock) gets its answer right after. """
        db = make_memory_db()
        a_inside, results = threading.Event(), []

        def thread_a():
            try:
                with db.transaction():
                    a_inside.set()
                    time.sleep(0.2)
                    db._run(self.FWD_DUP, self.FWD_DUP_DATA)
            except SQLIntegrityError:
                results.append('A failed')

        def thread_b():
            a_inside.wait(2)
            results.append(db.bbs_get_MID())

        with self.assertLogs('PoPT', 'ERROR'):
            workers = [threading.Thread(target=thread_a, daemon=True), threading.Thread(target=thread_b, daemon=True)]
            for w in workers:
                w.start()
            for w in workers:
                w.join(3)
        self.assertEqual(results, ['A failed', 2])

    def test_lock_serialises_threads(self):
        db = make_memory_db()
        with db.transaction():
            done = threading.Event()
            threading.Thread(target=lambda: (db.bbs_get_MID(), done.set()), daemon=True).start()
            self.assertFalse(done.wait(0.2))
        self.assertTrue(done.wait(2))

    def test_b3_writes_are_committed(self):
        db = make_memory_db()
        db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        self.assertFalse(db.db.conn.in_transaction)
        db.bbs_ack_fwdQ_by_FWD_ID('O1-' + DEST_BBS, 'S+')
        self.assertFalse(db.db.conn.in_transaction)
        db.bbs_ack_outMsg_by_BID('O1', 'S+')
        self.assertFalse(db.db.conn.in_transaction)
        db.pms_set_bid(100)
        self.assertFalse(db.db.conn.in_transaction)
        self.assertEqual(db.pms_get_bid(), 99)

    def test_b8_db_off_safe_results(self):
        db = make_memory_db()
        db.db = None
        self.assertIs(db.bbs_check_mid_exists('P1'), False)
        self.assertIs(db.bbs_check_fwdID_exists('x'), False)
        self.assertEqual(db.bbs_get_MID(), 0)
        self.assertEqual(db.pms_get_bid(), 1)
        self.assertIs(db.pms_set_bid(5), False)
        self.assertIsNone(db.bbs_get_ll(OWN))
        db.db_commit()
        with db.transaction():
            self.assertIsNone(db._run("SELECT 1;"))

    def test_connection_lost_switches_db_off(self):
        db = make_memory_db()
        db.db.close()      # backend without connection -> SQLConnectionError
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(db.bbs_get_ll(OWN))
        self.assertIsNone(db.db)
        self.assertTrue(db.error)
        self.assertTrue(lock_is_free(db))

    def test_rollback_after_error_outside_transaction(self):
        """ A failing statement leaves no open transaction behind. """
        db = make_memory_db()
        with self.assertLogs('PoPT', 'ERROR'):
            with self.assertRaises(SQLIntegrityError):
                db._commit_query_bin(self.FWD_DUP, self.FWD_DUP_DATA)
        self.assertFalse(db.db.conn.in_transaction)


class TestGroupIndexes(unittest.TestCase):
    """ B2 fixed (KOORDINATION>DB-7): the PortStatistic index is created on start if missing, logged with time. """

    def indexes(self, db):
        return [r[0] for r in db.db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='PortStatistic'")]

    def test_b2_port_stat_index_created_once(self):
        db = make_memory_db(all_states=True)
        with self.assertLogs('PoPT', 'INFO') as logs:
            db.check_tables_exists('port_stat')
        self.assertEqual(self.indexes(db), ['idx_portstat_port_time'])
        lines = [line for line in logs.output if 'idx_portstat_port_time' in line]
        self.assertEqual(len(lines), 2)
        self.assertIn('missing, creating', lines[0])
        self.assertRegex(lines[1], r'created in \d+\.\d s')
        with self.assertLogs('PoPT', 'INFO') as logs:
            db.check_tables_exists('port_stat')
        self.assertFalse([line for line in logs.output if 'idx_portstat' in line])
        self.assertEqual(db.PortStat_get_data_f_port(1)[0][0], 1)
        plan = db.db.conn.execute("EXPLAIN QUERY PLAN SELECT * FROM PortStatistic WHERE port_id=1 "
                                  "AND time >= '2026-12-01'").fetchall()
        self.assertIn('idx_portstat_port_time', str(plan))

    def test_index_failure_does_not_stop_start(self):
        db = make_memory_db(with_data=False)
        db.db.conn.execute("DROP TABLE PortStatistic")
        db.db.conn.execute("CREATE TABLE PortStatistic (ID INTEGER)")       # broken table without the columns
        with self.assertLogs('PoPT', 'WARNING') as logs:
            db.check_tables_exists('port_stat')
        self.assertTrue(any('not created' in line for line in logs.output))
        self.assertTrue(lock_is_free(db))

    def test_mysql_index_ddl(self):
        db, fake = make_mysql_db(self, result=[(0,)])
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('port_stat')
        created = [q for q, _ in fake.queries if q.startswith('CREATE INDEX')]
        self.assertEqual(created, ["CREATE INDEX idx_portstat_port_time ON PortStatistic(port_id, time);"])
        self.assertTrue(any('information_schema.statistics' in q for q, _ in fake.queries))
        db, fake = make_mysql_db(self, result=[(1,)])
        with self.assertLogs('PoPT', 'INFO'):             # the stand-in has no tables: "creating" info
            db.check_tables_exists('port_stat')
        self.assertFalse([q for q, _ in fake.queries if q.startswith('CREATE INDEX')])


class TestTransaction(unittest.TestCase):
    """ D2: transaction() commits several statements together or none of them. """

    SET_FLAG = "UPDATE pms_out_msg SET flag=%s WHERE MID=%s;"

    def flags(self, db):
        return [r[0] for r in db.db.conn.execute("SELECT flag FROM pms_out_msg ORDER BY MID")]

    def test_commit_together(self):
        db = make_memory_db()
        with db.transaction():
            db._commit_query_bin(self.SET_FLAG, ('S+', 1))
            self.assertTrue(db.db.conn.in_transaction)      # no commit inside the block
            db._commit_query_bin(self.SET_FLAG, ('S+', 2))
        self.assertFalse(db.db.conn.in_transaction)
        self.assertEqual(self.flags(db), ['S+', 'S+'])

    def test_rollback_on_error(self):
        db = make_memory_db()
        with self.assertRaises(ValueError):
            with db.transaction():
                db._commit_query_bin(self.SET_FLAG, ('S+', 1))
                raise ValueError('stop')
        self.assertEqual(self.flags(db), ['F', 'F'])
        self.assertTrue(lock_is_free(db))

    def test_rollback_on_sql_error(self):
        db = make_memory_db()
        with self.assertLogs('PoPT', 'ERROR'):
            with self.assertRaises(SQLIntegrityError):
                with db.transaction():
                    db._commit_query_bin(self.SET_FLAG, ('S+', 1))
                    db._commit_query_bin(TestLockAndErrors.FWD_DUP, TestLockAndErrors.FWD_DUP_DATA)
        self.assertEqual(self.flags(db), ['F', 'F'])

    def test_nested_joins_outer(self):
        db = make_memory_db()
        with self.assertRaises(ValueError):
            with db.transaction():
                with db.transaction():
                    db._commit_query_bin(self.SET_FLAG, ('S+', 1))
                self.assertTrue(db.db.conn.in_transaction)  # inner end does not commit
                raise ValueError('stop')
        self.assertEqual(self.flags(db), ['F', 'F'])

    def test_mysql_commit_once(self):
        db, fake = make_mysql_db(self)
        with db.transaction():
            db._commit_query_bin(self.SET_FLAG, ('S+', 1))
            db._commit_query_bin(self.SET_FLAG, ('S+', 2))
        self.assertEqual(fake.commits, 1)


class TestMySqlPath(unittest.TestCase):
    """ MySQL-only branches on the stand-in: dialect texts and placeholders. """

    def test_dialect_branches(self):
        db, fake = make_mysql_db(self)
        db.aprsWX_delete_data()
        db.PortStat_delete_data()
        self.assertEqual([q for q, _ in fake.queries], ["TRUNCATE TABLE APRSwx;", "TRUNCATE TABLE PortStatistic;"])

    def test_fwd_path_upsert(self):
        db, fake = make_mysql_db(self)
        db._fwd_paths_insert([DEST_BBS, OWN_BBS])
        upserts = [q for q, _ in fake.queries if 'fwdPaths' in q]
        self.assertTrue(upserts)
        self.assertTrue(all('ON DUPLICATE KEY UPDATE' in q for q in upserts))

    def test_writes_use_placeholders(self):
        db, fake = make_mysql_db(self, result=[(0, 0)])
        db.PortStat_insert_data({'time': STAT_TIME, 'port_id': 1})
        db.aprsWX_insert_data(dict(WX, weather=dict(WX['weather'])))
        db.bbs_insert_msg_fm_fwd(dict(FWD_MSG))
        for query, data in fake.queries:
            self.assertIsNotNone(data, query)
            self.assertNotIn('MD4AAA', query)
            self.assertNotIn('MD1WX', query)


if __name__ == '__main__':
    unittest.main()
