#######################################
# PMS/BBS
SQL_CREATE_PMS_OUT_MAIL_TAB = ("CREATE TABLE pms_out_msg (\n"
                               "`MID` INT(6) AUTO_INCREMENT NOT NULL,\n"
                               "`BID` varchar(12),\n"
                               "`from_call` VARCHAR(10) NOT NULL,\n"
                               "`from_bbs` VARCHAR(40) NULL,\n"
                               "`from_bbs_call` VARCHAR(100) NULL,\n"
                               "`to_call` varchar(10) NOT NULL,\n"
                               "`to_bbs` varchar(40) NULL,\n"
                               "`to_bbs_call` varchar(10) NULL,\n"
                               "`size` BIGINT UNSIGNED NULL,\n"
                               "`subject` varchar(100) NULL,\n"
                               "`header` BLOB,\n"
                               "`msg` LONGBLOB,\n"
                               # "`sent_to` VARCHAR(202) DEFAULT '[]' NULL,\n"
                               "`time` varchar(30) NULL,\n"
                               "`tx_time` varchar(30) NULL,\n"
                               "`utctime` varchar(30) NULL,\n"
                               "`type` varchar(1) NOT NULL,\n"
                               "`flag` varchar(2) DEFAULT 'E' ,\n"
                               "PRIMARY KEY (MID)\n"
                               ");\n")

SQLITE_CREATE_PMS_OUT_MAIL_TAB = ("CREATE TABLE pms_out_msg (\n"
                                  "`MID` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                                  "`BID` varchar(12),\n"
                                  "`from_call` VARCHAR(10) NOT NULL,\n"
                                  "`from_bbs` VARCHAR(40) NULL,\n"
                                  "`from_bbs_call` VARCHAR(100) NULL,\n"
                                  "`to_call` varchar(10) NOT NULL,\n"
                                  "`to_bbs` varchar(40) NULL,\n"
                                  "`to_bbs_call` varchar(10) NULL,\n"
                                  "`size` BIGINT UNSIGNED NULL,\n"
                                  "`subject` varchar(100) NULL,\n"
                                  "`header` BLOB,\n"
                                  "`msg` LONGBLOB,\n"
                                  # "`sent_to` VARCHAR(202) DEFAULT '[]' NULL,\n"
                                  "`time` varchar(30) NULL,\n"
                                  "`tx_time` varchar(30) NULL,\n"
                                  "`utctime` varchar(30) NULL,\n"
                                  "`type` varchar(1) NOT NULL,\n"
                                  "`flag` varchar(2) DEFAULT 'E'\n"
                                  ");\n")

SQL_CREATE_PMS_FWD_TASK_TAB = ("CREATE TABLE pms_fwd_q (\n"
                               "`FWDID` varchar(20) NOT NULL,\n"
                               "`BID` varchar(12) NOT NULL,\n"
                               "`MID` INT NOT NULL,\n"
                               "`from_call` varchar(10) NOT NULL,"
                               "`from_bbs` varchar(40) NOT NULL,"
                               "`from_bbs_call` varchar(10) NOT NULL,"
                               "`to_call` varchar(10) NOT NULL,"
                               "`to_bbs` varchar(40) NOT NULL,"
                               "`to_bbs_call` varchar(10) NOT NULL,"
                               "`fwd_bbs_call` varchar(10) NOT NULL,"
                               "`size` BIGINT UNSIGNED NULL,\n"
                               "`subject` varchar(100) NULL,\n"
                               "`type` varchar(1) NOT NULL,\n"
                               "`flag` varchar(2) DEFAULT 'F' NOT NULL,\n"
                               "`try` TINYINT DEFAULT 0,\n"
                               "`tx_time` varchar(30) NULL,\n"
                               "PRIMARY KEY (FWDID)\n"
                               ");\n"
                               )

SQL_CREATE_PMS_IN_MAIL_TAB = ("CREATE TABLE pms_in_msg (\n"
                              "	`MSGID` int NOT NULL AUTO_INCREMENT,\n"
                              "	`BID` varchar(20) NOT NULL,\n"
                              "	`from_call` VARCHAR(100) NOT NULL,\n"
                              "	`from_bbs` VARCHAR(100) NULL,\n"
                              "	`to_call` varchar(100) NOT NULL,\n"
                              "	`to_bbs` varchar(100) NULL,\n"
                              "	`size` BIGINT UNSIGNED NULL,\n"
                              "	`subject` varchar(100) NULL,\n"
                              "	`header` BLOB,\n"
                              "	`msg` LONGBLOB,\n"
                              "	`path` VARCHAR(2048) NULL,\n"
                              "	`time` varchar(30) NULL,\n"
                              "	`rx_time` varchar(30) NULL,\n"
                              "	`new` TINYINT(1) DEFAULT 1 NOT NULL,\n"
                              " `flag` varchar(2) DEFAULT 'IN' NOT NULL,\n"
                              " `typ` varchar(2) NOT NULL,\n"
                              "	PRIMARY KEY (MSGID)\n"
                              ");\n")

SQLITE_CREATE_PMS_IN_MAIL_TAB = ("CREATE TABLE pms_in_msg (\n"
                                 "	`MSGID` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                                 "	`BID` varchar(20) NOT NULL,\n"
                                 "	`from_call` VARCHAR(100) NOT NULL,\n"
                                 "	`from_bbs` VARCHAR(100) NULL,\n"
                                 "	`to_call` varchar(100) NOT NULL,\n"
                                 "	`to_bbs` varchar(100) NULL,\n"
                                 "	`size` BIGINT UNSIGNED NULL,\n"
                                 "	`subject` varchar(100) NULL,\n"
                                 "	`header` BLOB,\n"
                                 "	`msg` LONGBLOB,\n"
                                 "	`path` VARCHAR(2048) NULL,\n"
                                 "	`time` varchar(30) NULL,\n"
                                 "	`rx_time` varchar(30) NULL,\n"
                                 "	`new` TINYINT(1) DEFAULT 1 NOT NULL,\n"
                                 " `flag` varchar(2) DEFAULT 'IN' NOT NULL,\n"
                                 " `typ` varchar(2) NOT NULL\n"
                                 ");\n")

SQL_CREATE_FWD_PATHS_TAB = ("CREATE TABLE fwdPaths (\n"
                            "`path` varchar(300) NOT NULL,\n"
                            "destBBS varchar(30) NOT NULL,\n"
                            "fromBBS varchar(30) NOT NULL,\n"
                            "hops TINYINT DEFAULT 0 NOT NULL,\n"
                            "destR1 varchar(10) NULL,\n"
                            "destR2 varchar(10) NULL,\n"
                            "destR3 varchar(10) NULL,\n"
                            "destR4 varchar(10) NULL,\n"
                            "destR5 varchar(10) NULL,\n"
                            "destR6 varchar(10) NULL,\n"
                            "lastUpdate varchar(30) NOT NULL,\n"
                            "lastPN varchar(30) NULL,\n"
                            "PRIMARY KEY (`path`)\n"
                            ");\n")

SQL_CREATE_FWD_NODES_TAB = ("CREATE TABLE fwdNodes (\n"
                            "`node` varchar(10) NOT NULL,\n"
                            "Address varchar(30) NULL,\n"
                            "destR1 varchar(10) NULL,\n"
                            "destR2 varchar(10) NULL,\n"
                            "destR3 varchar(10) NULL,\n"
                            "destR4 varchar(10) NULL,\n"
                            "destR5 varchar(10) NULL,\n"
                            "destR6 varchar(10) NULL,\n"
                            "locator varchar(8) NULL,\n"
                            "lastUpdate varchar(30) NOT NULL,\n"
                            "PRIMARY KEY (`node`)\n"
                            ");\n")
SQL_GET_LAST_MSG_ID = "SELECT MID FROM pms_out_msg ORDER BY MID DESC LIMIT 1;"
SQL_BBS_OUT_MAIL_TAB_IS_EMPTY = "SELECT CASE WHEN EXISTS(SELECT 1 FROM pms_out_msg) THEN 0 ELSE 1 END AS IsEmpty;"

#######################################
# APRS
SQL_CREATE_APRS_WX_TAB = ("CREATE TABLE APRSwx (\n"
                          "`ID` INT(255) UNSIGNED AUTO_INCREMENT NOT NULL,\n"
                          "`from_call` varchar(9) NOT NULL,\n"
                          "`to_call` varchar(9) NOT NULL,\n"
                          "`via` varchar(9),\n"
                          "`path` varchar(100) NOT NULL,\n"
                          "`port_id` varchar(6) NOT NULL,\n"
                          "`symbol` varchar(2),\n"
                          "`symbol_table` varchar(2),\n"
                          "`locator` varchar(8),\n"
                          "`distance` varchar(8),\n"
                          "`latitude` varchar(9),\n"
                          "`longitude` varchar(9),\n"
                          "`pressure` varchar(8) DEFAULT '',\n"
                          "`humidity` varchar(5) DEFAULT '',\n"
                          "`rain_1h` varchar(8) DEFAULT '',\n"
                          "`rain_24h` varchar(8) DEFAULT '',\n"
                          "`rain_since_midnight` varchar(8) DEFAULT '',\n"
                          "`temperature` varchar(5) DEFAULT '',\n"
                          "`wind_direction` varchar(8) DEFAULT '',\n"
                          "`wind_gust` varchar(8) DEFAULT '',\n"
                          "`wind_speed` varchar(8) DEFAULT '',\n"
                          "`luminosity` varchar(8) DEFAULT '',\n"
                          "`raw_timestamp` varchar(10) NOT NULL,\n"
                          "`rx_time` varchar(19) NOT NULL,\n"
                          "`comment` varchar(200) DEFAULT '', \n"
                          "PRIMARY KEY (ID)\n"
                          ");\n")

SQLITE_CREATE_APRS_WX_TAB = SQL_CREATE_APRS_WX_TAB.replace(
    "`ID` INT(255) UNSIGNED AUTO_INCREMENT NOT NULL,",
    "`ID` INTEGER PRIMARY KEY AUTOINCREMENT,"
).replace(
    ", \nPRIMARY KEY (ID)\n",
    ""
)

#######################################
# PortStatistik
SQL_CREATE_PORT_STATISTIK_TAB = ("CREATE TABLE `PortStatistic`(\n"
                                 "`ID` INT(255) UNSIGNED AUTO_INCREMENT NOT NULL,"
                                 "`time` varchar(19) NOT NULL,\n"
                                 "`port_id` TINYINT(255) UNSIGNED NOT NULL,\n"
                                 "`N_pack` SMALLINT(255) UNSIGNED DEFAULT 0,\n"
                                 "`I` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`SABM` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`DM` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`DISC` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`REJ` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`SREJ` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`RR` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`RNR` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`UA` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`UI` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`FRMR` INT(255) UNSIGNED DEFAULT 0,\n"

                                 "`n_I` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_SABM` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_DM` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_DISC` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_REJ` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_SREJ` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_RR` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_RNR` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_UA` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_UI` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`n_FRMR` INT(255) UNSIGNED DEFAULT 0,\n"

                                 "`DATA_W_HEADER` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "`DATA` INT(255) UNSIGNED DEFAULT 0,\n"
                                 "PRIMARY KEY (`ID`)\n"
                                 ");\n")

# Index for the statistic queries by port and time range (B2). Created by check_tables_exists('port_stat')
# only if it is missing (GROUP_INDEXES below); plain CREATE INDEX works on SQLite and MySQL.
PORT_STATISTIK_IDX = "CREATE INDEX idx_portstat_port_time ON PortStatistic(port_id, time);"

SQLITE_CREATE_PORT_STATISTIK_TAB = ("CREATE TABLE `PortStatistic`(\n"
                                    "`ID` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                                    "`time` varchar(19) NOT NULL,\n"
                                    "`port_id` UNSIGNED TINYINT(255) NOT NULL,\n"
                                    "`N_pack` UNSIGNED SMALLINT(255) DEFAULT 0,\n"
                                    "`I` UNSIGNED INT(255) DEFAULT 0,\n"

                                    "`SABM` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`DM` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`DISC` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`REJ` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`SREJ` UNSIGNED INT(255) DEFAULT 0,\n"

                                    "`RR` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`RNR` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`UA` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`UI` UNSIGNED INT(255)  DEFAULT 0,\n"
                                    "`FRMR` UNSIGNED INT(255) DEFAULT 0,\n"

                                    "`n_I` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_SABM` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_DM` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_DISC` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_REJ` UNSIGNED INT(255) DEFAULT 0,\n"

                                    "`n_SREJ` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_RR` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_RNR` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_UA` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`n_UI` UNSIGNED INT(255)  DEFAULT 0,\n"

                                    "`n_FRMR` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`DATA_W_HEADER` UNSIGNED INT(255) DEFAULT 0,\n"
                                    "`DATA` UNSIGNED INT(255) DEFAULT 0\n"
                                    ");\n")
"""
SQLITE_CREATE_PORT_STATISTIK_TAB = SQL_CREATE_PORT_STATISTIK_TAB.replace(
    "`time` varchar(19) NOT NULL,",
    "`time` varchar(19)  PRIMARY KEY NOT NULL,",
).replace(
    ", \nPRIMARY KEY (`time`)\n",
    ""
)
"""

#######################################
# UserDB
"""
SQL_CREATE_USERDB_TAB = ("CREATE TABLE user_db ("
                              "	`call_str` varchar(9),"
                              "	`Call` VARCHAR(6) NOT NULL,"
                              "	`SSID` TINYINT(15) UNSIGNED DEFAULT 0,"
                              "	`Alias` VARCHAR(6) NULL,"
                              "	`TYP` varchar(15) NULL,"
                              "	`Name` varchar(20) NULL,"
                              "	`Land` varchar(30) NULL,"
                              "	`ZIP` varchar(10) NULL,"
                              "	`QTH` varchar(40) NULL,"
                              "	`LOC` varchar(8) NULL,"
                              "	`Lat` varchar(10) DEFAULT '0',"
                              "	`Lon` varchar(10) DEFAULT '0',"
                              "	`Distance` int UNSIGNED DEFAULT 0,"
                              "	`Language` TINYINT DEFAULT -1,"
                              "	`PRmail` varchar(30) NULL,"
                              "	`Email` varchar(40) NULL,"
                              "	`HTTP` varchar(50) NULL,"
                              "	`Info` varchar(5000) NULL,"
                              "	`NODE` varchar(100) DEFAULT '[]',"
                              "	`BBS` varchar(100) DEFAULT '[]',"
                              "	`Other` varchar(100) DEFAULT '[]',"
                              "	`Sysop_Call` varchar(9) NULL,"
                              "	`via_NODE_HF` varchar(9) NULL,"
                              "	`via_NODE_AXIP` varchar(9) NULL,"
                              "	`AXIP` varchar(40) DEFAULT ' None , 0',"
                              "	`Software` varchar(30) NULL,"
                              "	`Encoding` varchar(10) DEFAULT 'CP437',"
                              "	`last_edit` varchar(25) NULL,"
                              "	`last_seen` varchar(25) NULL,"
                              "	`Connects` int UNSIGNED DEFAULT 0,"
                              "	`pac_len` int(9) UNSIGNED DEFAULT 0,"
                              "	`max_pac` int(4) UNSIGNED DEFAULT 0,"
                              "	`CText` varchar(2000) NULL,"
                              "	`routes` varchar(2000) DEFAULT '[]',"
                              "	`software_str` varchar(30) NULL,"
                              "	`sys_pw` varchar(160) NULL,"
                              "	`sys_pw_autologin` TINYINT(1) UNSIGNED DEFAULT 0,"
                              "	`sys_pw_parm` varchar(20) DEFAULT '[5, 80, ''SYS'']',"
                              " PRIMARY KEY (`call_str`)"
                              ");")

SQLITE_CREATE_USERDB_TAB = ("CREATE TABLE user_db ("
                              "	`call_str` varchar(9) PRIMARY KEY NOT NULL,"
                              "	`Call` VARCHAR(6) NOT NULL,"
                              "	`SSID` UNSIGNED TINYINT(15) DEFAULT 0,"
                              "	`Alias` VARCHAR(6) NULL,"
                              "	`TYP` varchar(15) NULL,"
                              "	`Name` varchar(20) NULL,"
                              "	`Land` varchar(30) NULL,"
                              "	`ZIP` varchar(10) NULL,"
                              "	`QTH` varchar(40) NULL,"
                              "	`LOC` varchar(8) NULL,"
                              "	`Lat` varchar(10) DEFAULT '0',"
                              "	`Lon` varchar(10) DEFAULT '0',"
                              "	`Distance` UNSIGNED INT DEFAULT 0,"
                              "	`Language` TINYINT DEFAULT -1,"
                              "	`PRmail` varchar(30) NULL,"
                              "	`Email` varchar(40) NULL,"
                              "	`HTTP` varchar(50) NULL,"
                              "	`Info` varchar(5000) NULL,"
                              "	`NODE` varchar(100) DEFAULT '[]',"
                              "	`BBS` varchar(100) DEFAULT '[]',"
                              "	`Other` varchar(100) DEFAULT '[]',"
                              "	`Sysop_Call` varchar(9) NULL,"
                            "	`via_NODE_HF` varchar(9) NULL,"
                              "	`via_NODE_AXIP` varchar(9) NULL,"
                              "	`AXIP` varchar(40) DEFAULT 'None, 0',"
                              "	`Software` varchar(30) NULL,"
                              "	`Encoding` varchar(10) DEFAULT 'CP437',"
                              "	`last_edit` varchar(25) NULL,"
                              "	`last_seen` varchar(25) NULL,"
                              "	`Connects` UNSIGNED int DEFAULT 0,"
                              "	`pac_len` UNSIGNED int(9) DEFAULT 0,"
                              "	`max_pac` UNSIGNED int(4) DEFAULT 0,"
                              "	`CText` varchar(2000) NULL,"
                              "	`routes` varchar(2000) DEFAULT '[]',"
                              "	`software_str` varchar(30) NULL,"
                              "	`sys_pw` varchar(160) NULL,"
                              "	`sys_pw_autologin` UNSIGNED TINYINT(1) DEFAULT 0,"
                              "	`sys_pw_parm` varchar(20) DEFAULT '[5, 80, ''SYS'']'"
                              ");")

"""
#######################################
# MH
"""
SQL_CREATE_MH_TAB = ("CREATE TABLE `MH`(\n"
                     "`call` varchar(9) NOT NULL, \n"
                     "`to_call` varchar(9) NOT NULL, \n"
                     "`route` varchar(200) DEFAULT '', \n"
                     "`port_id` varchar(2) NOT NULL, \n"
                     "`pack_len` varchar(3) DEFAULT '0', \n"
                     "`header_len` varchar(3) DEFAULT '0', \n"
                     "`frame_typ` varchar(4) DEFAULT '', \n"   # 
                     "`frame_pid` varchar(4) DEFAULT '', \n"   # 
                     "`rx_tx` varchar(2) DEFAULT 'rx', \n"   # 
                     "`axip_add` varchar(50) DEFAULT '', \n"
                     "`locator` varchar(8) DEFAULT '', \n"
                     "`distance` varchar(8) DEFAULT '', \n"
                     "`first_seen` varchar(19) NOT NULL, \n"
                     "`last_seen` varchar(19) NOT NULL, \n"
                     "PRIMARY KEY (`call`)\n"
                     ");\n")

SQLITE_CREATE_MH_TAB = SQL_CREATE_MH_TAB
"""
"""
SQLITE_CREATE_MH_TAB = SQL_CREATE_MH_TAB.replace(
    "`ID` INTEGER AUTO_INCREMENT NOT NULL,",
    "`ID` INTEGER PRIMARY KEY AUTOINCREMENT,"
).replace(
    ", \nPRIMARY KEY (ID)\n",
    ""
)
"""
# Marks on incoming mails (BBS B0.17, BBS>DB-5): one row per mail and mark, e.g. 'TEXT_INCOMPLETE'.
# Same text for MySQL and SQLite; the BBS repair tool outside PoPT uses exactly this statement.
# pms_in_msg itself stays untouched (older PoPT versions ignore this table).
SQL_CREATE_PMS_IN_MARK_TAB = ("CREATE TABLE IF NOT EXISTS pms_in_mark (\n"
                              "	`MSGID` int NOT NULL,\n"
                              "	`BID` varchar(20) NULL,\n"
                              "	`mark` varchar(30) NOT NULL,\n"
                              "	`ts` varchar(30) NOT NULL,\n"
                              "	PRIMARY KEY (MSGID, mark)\n"
                              ");")
# One automatic reroute of a refused PN (PRIO 154 T3, R80, sql_db/db_bbs_reroute.py): one row per BID, the key
# makes the mark atomic. ts = epoch UTC. Same text for MySQL and SQLite; older PoPT versions ignore the table.
SQL_CREATE_PMS_FWD_REROUTE_TAB = ("CREATE TABLE IF NOT EXISTS pms_fwd_reroute (\n"
                                  "	`BID` varchar(20) NOT NULL,\n"
                                  "	`from_partner` varchar(12) NOT NULL,\n"
                                  "	`to_partner` varchar(12) NOT NULL DEFAULT '',\n"
                                  "	`reason` varchar(16) NOT NULL DEFAULT '',\n"
                                  "	`ts` DOUBLE NOT NULL,\n"
                                  "	PRIMARY KEY (BID)\n"
                                  ");")
# Expired incoming mails of the housekeeping (A7, R83, sql_db/db_bbs_hk.py, DB>BBS-30): flag 'X' in pms_in_msg,
# the flag before here, one row per mail (pms_in_msg keeps its columns, migration rule 1). ts = epoch.
SQL_CREATE_PMS_IN_HK_TAB = ("CREATE TABLE IF NOT EXISTS pms_in_hk (\n"
                            "	`MSGID` int NOT NULL,\n"
                            "	`BID` varchar(20) NOT NULL,\n"
                            "	`prev_flag` varchar(2) NOT NULL DEFAULT '',\n"
                            "	`ts` DOUBLE NOT NULL,\n"
                            "	PRIMARY KEY (MSGID)\n"
                            ");")
# Held incoming mails (R41, DEV-BBS SKIZZE_HELD_MAILS, BBS>DB-20, sql_db/db_bbs_hold.py). pms_in_msg stays
# untouched (migration rule 1): the reason of a held mail lives in pms_in_hold, one row per mail, kept after
# release/discard so a restore shows it again. pms_hold_log: who released, discarded or restored what (ts = epoch).
SQL_CREATE_PMS_IN_HOLD_TAB = ("CREATE TABLE IF NOT EXISTS pms_in_hold (\n"
                              "	`MSGID` int NOT NULL,\n"
                              "	`BID` varchar(20) NOT NULL,\n"
                              "	`reason` varchar(16) NOT NULL DEFAULT '',\n"
                              "	`ts` DOUBLE NOT NULL,\n"
                              "	PRIMARY KEY (MSGID)\n"
                              ");")
_HOLD_LOG_COLS = ("	`ts` DOUBLE NOT NULL,\n"
                  "	`bid` varchar(20) NOT NULL,\n"
                  "	`msgid` int NULL,\n"
                  "	`action` varchar(8) NOT NULL,\n"
                  "	`reason` varchar(16) NOT NULL DEFAULT '',\n"
                  "	`by_call` varchar(12) NOT NULL DEFAULT '',\n"
                  "	`via` varchar(8) NOT NULL DEFAULT ''")
SQL_CREATE_PMS_HOLD_LOG_TAB = ("CREATE TABLE IF NOT EXISTS pms_hold_log (\n"
                               "	`id` BIGINT NOT NULL AUTO_INCREMENT,\n"
                               + _HOLD_LOG_COLS + ",\n"
                               "	PRIMARY KEY (id),\n"
                               "	KEY idx_holdlog_ts (ts, id),\n"
                               "	KEY idx_holdlog_bid (bid, id)\n"
                               ");")
SQLITE_CREATE_PMS_HOLD_LOG_TAB = ("CREATE TABLE IF NOT EXISTS pms_hold_log (\n"
                                  "	`id` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                                  + _HOLD_LOG_COLS + "\n"
                                  ");")
# Connection history (Autosave V2 S3, sql_db/db_conn_hist.py). time as fixed text with microseconds
# ('%Y-%m-%d %H:%M:%S.%f'); the UNIQUE key (with disco: CONN and DISCO may share a time) makes the
# import from popt_cfg.popt repeatable. Pages go by (time, ID).
# MySQL: indexes inside CREATE TABLE (MySQL has no CREATE INDEX IF NOT EXISTS).
SQL_CREATE_CONN_HIST_TAB = ("CREATE TABLE IF NOT EXISTS ConnHistory (\n"
                    "	`ID` int NOT NULL AUTO_INCREMENT,\n"
                    "	`time` varchar(26) NOT NULL,\n"
                    "	`ch_id` int NOT NULL,\n"
                    "	`port_id` int NOT NULL,\n"
                    "	`from_call` varchar(15) NOT NULL,\n"
                    "	`own_call` varchar(15) NOT NULL,\n"
                    "	`via` varchar(100) NOT NULL,\n"
                    "	`locator` varchar(10) NOT NULL,\n"
                    "	`distance` int NOT NULL,\n"
                    "	`typ` varchar(30) NOT NULL,\n"
                    "	`image_typ` varchar(40) NOT NULL,\n"
                    "	`conn_incoming` int NOT NULL,\n"
                    "	`disco` int NOT NULL,\n"
                    "	`inter_connect` int NOT NULL,\n"
                    "	`duration_s` double NOT NULL,\n"
                    "	`tx_bytes_n` bigint NOT NULL,\n"
                    "	`rx_bytes_n` bigint NOT NULL,\n"
                    "	`tx_pack_n` int NOT NULL,\n"
                    "	`rx_pack_n` int NOT NULL,\n"
                    "	PRIMARY KEY (ID),\n"
                    "	UNIQUE KEY uq_connhist (time, port_id, ch_id, from_call, disco),\n"
                    "	KEY idx_connhist_time (time, ID),\n"
                    "	KEY idx_connhist_call (from_call, time, ID),\n"
                    "	KEY idx_connhist_port (port_id, time, ID),\n"
                    "	KEY idx_connhist_route (inter_connect, from_call, own_call, port_id, via, time, disco, "
                    "duration_s, rx_bytes_n, tx_bytes_n)\n"
                    ");")
CONN_HIST_ROUTE_IDX = ("CREATE INDEX idx_connhist_route ON ConnHistory(inter_connect, from_call, own_call, port_id, "
                       "via, time, disco, duration_s, rx_bytes_n, tx_bytes_n);")
SQLITE_CREATE_CONN_HIST_TAB = ("CREATE TABLE IF NOT EXISTS ConnHistory (\n"
                    "	`ID` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                    "	`time` varchar(26) NOT NULL,\n"
                    "	`ch_id` int NOT NULL,\n"
                    "	`port_id` int NOT NULL,\n"
                    "	`from_call` varchar(15) NOT NULL,\n"
                    "	`own_call` varchar(15) NOT NULL,\n"
                    "	`via` varchar(100) NOT NULL,\n"
                    "	`locator` varchar(10) NOT NULL,\n"
                    "	`distance` int NOT NULL,\n"
                    "	`typ` varchar(30) NOT NULL,\n"
                    "	`image_typ` varchar(40) NOT NULL,\n"
                    "	`conn_incoming` int NOT NULL,\n"
                    "	`disco` int NOT NULL,\n"
                    "	`inter_connect` int NOT NULL,\n"
                    "	`duration_s` REAL NOT NULL,\n"
                    "	`tx_bytes_n` bigint NOT NULL,\n"
                    "	`rx_bytes_n` bigint NOT NULL,\n"
                    "	`tx_pack_n` int NOT NULL,\n"
                    "	`rx_pack_n` int NOT NULL,\n"
                    "	UNIQUE (time, port_id, ch_id, from_call, disco)\n"
                    ");")
CONN_HIST_TABLES = {
    "ConnHistory": SQL_CREATE_CONN_HIST_TAB,
}
SQLITE_CONN_HIST_TABLES = {
    "ConnHistory": SQLITE_CREATE_CONN_HIST_TAB,
}
# Guestbook of the node CLI (sql_db/db_guestbook.py, CLI>DB-1). ts as fixed text 'YYYY-MM-DD HH:MM:SS'.
# pinned (R82, KOORDINATION>DB-52): last column, DEFAULT 0, so 2.127.99 (INSERT with named columns) still writes.
# MySQL: utf8mb4 for the text (any language), VARCHAR counts characters.
SQL_CREATE_GUESTBOOK_TAB = ("CREATE TABLE IF NOT EXISTS cli_guestbook (\n"
                    "	`id` int NOT NULL AUTO_INCREMENT,\n"
                    "	`ts` varchar(19) NOT NULL,\n"
                    "	`call` varchar(10) NOT NULL,\n"
                    "	`text` varchar(140) NOT NULL,\n"
                    "	`pinned` tinyint NOT NULL DEFAULT 0,\n"
                    "	PRIMARY KEY (id),\n"
                    "	KEY idx_gb_ts (ts, id),\n"
                    "	KEY idx_gb_call (`call`, ts)\n"
                    ") DEFAULT CHARSET=utf8mb4;")
SQLITE_CREATE_GUESTBOOK_TAB = ("CREATE TABLE IF NOT EXISTS cli_guestbook (\n"
                    "	`id` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                    "	`ts` varchar(19) NOT NULL,\n"
                    "	`call` varchar(10) NOT NULL,\n"
                    "	`text` varchar(140) NOT NULL,\n"
                    "	`pinned` INTEGER NOT NULL DEFAULT 0\n"
                    ");")
GUESTBOOK_TABLES = {
    "cli_guestbook": SQL_CREATE_GUESTBOOK_TAB,
}
SQLITE_GUESTBOOK_TABLES = {
    "cli_guestbook": SQLITE_CREATE_GUESTBOOK_TAB,
}
# BID table and counter of the BBS (sql_db/db_bbs_bid.py, PRIO 58a, BBS>DB-9). bid ascii, upper case;
# origin 'O'/'F'; status 'S'/'R'/'D'; first_seen as fixed text 'YYYY-MM-DD HH:MM:SS' (UTC).
SQL_CREATE_BBS_BID_TAB = ("CREATE TABLE IF NOT EXISTS bbs_bid (\n"
                    "	`bid` varchar(20) CHARACTER SET ascii NOT NULL,\n"
                    "	`origin` char(1) NOT NULL,\n"
                    "	`first_seen` varchar(19) NOT NULL,\n"
                    "	`msg_ref` int NULL,\n"
                    "	`status` char(1) NOT NULL,\n"
                    "	PRIMARY KEY (bid)\n"
                    ");")
SQLITE_CREATE_BBS_BID_TAB = ("CREATE TABLE IF NOT EXISTS bbs_bid (\n"
                    "	`bid` varchar(20) NOT NULL PRIMARY KEY,\n"
                    "	`origin` char(1) NOT NULL,\n"
                    "	`first_seen` varchar(19) NOT NULL,\n"
                    "	`msg_ref` int NULL,\n"
                    "	`status` char(1) NOT NULL\n"
                    ");")
SQL_CREATE_BBS_BID_COUNTER_TAB = ("CREATE TABLE IF NOT EXISTS bbs_bid_counter (\n"
                    "	`name` varchar(20) NOT NULL,\n"
                    "	`value` bigint NOT NULL,\n"
                    "	PRIMARY KEY (name)\n"
                    ");")
SQLITE_CREATE_BBS_BID_COUNTER_TAB = ("CREATE TABLE IF NOT EXISTS bbs_bid_counter (\n"
                    "	`name` varchar(20) NOT NULL PRIMARY KEY,\n"
                    "	`value` bigint NOT NULL\n"
                    ");")
BBS_BID_TABLES = {
    "bbs_bid": SQL_CREATE_BBS_BID_TAB,
    "bbs_bid_counter": SQL_CREATE_BBS_BID_COUNTER_TAB,
}
SQLITE_BBS_BID_TABLES = {
    "bbs_bid": SQLITE_CREATE_BBS_BID_TAB,
    "bbs_bid_counter": SQLITE_CREATE_BBS_BID_COUNTER_TAB,
}
# Indexes per table group: (table, index name, DDL for SQLite, DDL for MySQL or None = part of CREATE TABLE).
# check_tables_exists creates an index only if it is missing, with a log line before and after (may take a
# while on a big existing table).
_PMSIN_TYP_TO_IDX = "CREATE INDEX idx_pmsin_typ_to ON pms_in_msg(typ, to_call, MSGID, flag);"
_PMSIN_TYP_ID_IDX = "CREATE INDEX idx_pmsin_typ_id ON pms_in_msg(typ, MSGID, flag);"
_PMSIN_FLAG_IDX = "CREATE INDEX idx_pmsin_flag ON pms_in_msg(flag, MSGID);"
_APRSWX_CALL_TIME_IDX = "CREATE INDEX idx_aprswx_call_time ON APRSwx(from_call, rx_time);"
_APRSWX_TIME_CALL_IDX = "CREATE INDEX idx_aprswx_time_call ON APRSwx(rx_time, from_call);"

GROUP_INDEXES = {
    'guestbook': (
        ('cli_guestbook', 'idx_gb_ts', "CREATE INDEX IF NOT EXISTS idx_gb_ts ON cli_guestbook(ts, id);", None),
        ('cli_guestbook', 'idx_gb_call', "CREATE INDEX IF NOT EXISTS idx_gb_call ON cli_guestbook(`call`, ts);", None),
    ),
    'aprs': (
        # WX series of one station; stations heard since a time (APRS>DB-1, forced in db_aprs_wx).
        # Same DDL on both backends.
        ('APRSwx', 'idx_aprswx_call_time', _APRSWX_CALL_TIME_IDX, _APRSWX_CALL_TIME_IDX),
        ('APRSwx', 'idx_aprswx_time_call', _APRSWX_TIME_CALL_IDX, _APRSWX_TIME_CALL_IDX),
    ),
    'bbs': (
        # BBS-Web pages newest first (WEB>DB-1), by type and rubric/recipient or by type only; flag inside, so the
        # COUNT and the hidden-flag filter never read the rows (flag is stored after the mail text).
        # Same DDL on both backends.
        ('pms_in_msg', 'idx_pmsin_typ_to', _PMSIN_TYP_TO_IDX, _PMSIN_TYP_TO_IDX),
        ('pms_in_msg', 'idx_pmsin_typ_id', _PMSIN_TYP_ID_IDX, _PMSIN_TYP_ID_IDX),
        # Held mails (R41, BBS>DB-20): count every 60 s in the BBS worker, list, get and apply read only the
        # rows with this flag. Same DDL on both backends.
        ('pms_in_msg', 'idx_pmsin_flag', _PMSIN_FLAG_IDX, _PMSIN_FLAG_IDX),
        ('pms_hold_log', 'idx_holdlog_ts', "CREATE INDEX idx_holdlog_ts ON pms_hold_log(ts, id);", None),
        ('pms_hold_log', 'idx_holdlog_bid', "CREATE INDEX idx_holdlog_bid ON pms_hold_log(bid, id);", None),
    ),
    'port_stat': (
        ('PortStatistic', 'idx_portstat_port_time', PORT_STATISTIK_IDX, PORT_STATISTIK_IDX),
    ),
    'conn_hist': (
        ('ConnHistory', 'idx_connhist_time', "CREATE INDEX idx_connhist_time ON ConnHistory(time, ID);", None),
        ('ConnHistory', 'idx_connhist_call',
         "CREATE INDEX idx_connhist_call ON ConnHistory(from_call, time, ID);", None),
        ('ConnHistory', 'idx_connhist_port',
         "CREATE INDEX idx_connhist_port ON ConnHistory(port_id, time, ID);", None),
        # TW-P147-8: covers the route audit's grouping (conn_hist_route_stats) - no table rows, no sort for GROUP BY
        ('ConnHistory', 'idx_connhist_route', CONN_HIST_ROUTE_IDX, None),
    ),
}

########################################################################
SQL_BBS_TABLES = {
    "pms_in_msg": SQL_CREATE_PMS_IN_MAIL_TAB,
    "fwdPaths": SQL_CREATE_FWD_PATHS_TAB,
    "fwdNodes": SQL_CREATE_FWD_NODES_TAB,
    "pms_out_msg": SQL_CREATE_PMS_OUT_MAIL_TAB,
    "pms_fwd_q": SQL_CREATE_PMS_FWD_TASK_TAB,
    "pms_in_mark": SQL_CREATE_PMS_IN_MARK_TAB,
    "pms_in_hold": SQL_CREATE_PMS_IN_HOLD_TAB,
    "pms_in_hk": SQL_CREATE_PMS_IN_HK_TAB,
    "pms_fwd_reroute": SQL_CREATE_PMS_FWD_REROUTE_TAB,
    "pms_hold_log": SQL_CREATE_PMS_HOLD_LOG_TAB,
}
SQLITE_BBS_TABLES = {
    "pms_in_msg": SQLITE_CREATE_PMS_IN_MAIL_TAB,
    "fwdPaths": SQL_CREATE_FWD_PATHS_TAB,
    "fwdNodes": SQL_CREATE_FWD_NODES_TAB,
    "pms_out_msg": SQLITE_CREATE_PMS_OUT_MAIL_TAB,
    "pms_fwd_q": SQL_CREATE_PMS_FWD_TASK_TAB,
    "pms_in_mark": SQL_CREATE_PMS_IN_MARK_TAB,
    "pms_in_hold": SQL_CREATE_PMS_IN_HOLD_TAB,
    "pms_in_hk": SQL_CREATE_PMS_IN_HK_TAB,
    "pms_fwd_reroute": SQL_CREATE_PMS_FWD_REROUTE_TAB,
    "pms_hold_log": SQLITE_CREATE_PMS_HOLD_LOG_TAB,
}
USERDB_TABLES = {
    # "user_db": SQL_CREATE_USERDB_TAB,
}
SQLITE_USERDB_TABLES = {
    # "user_db": SQLITE_CREATE_USERDB_TAB,
}
APRS_TABLES = {
    'APRSwx': SQL_CREATE_APRS_WX_TAB
}
SQLITE_APRS_TABLES = {
    'APRSwx': SQLITE_CREATE_APRS_WX_TAB
}
PORT_STATISTIK_TAB = {
    'PortStatistic': SQL_CREATE_PORT_STATISTIK_TAB
}
SQLITE_PORT_STATISTIK_TAB = {
    'PortStatistic': SQLITE_CREATE_PORT_STATISTIK_TAB
}
"""
MH_TABLES = {
    'MH': SQL_CREATE_MH_TAB
}
SQLITE_MH_TABLES = {
    'MH': SQLITE_CREATE_MH_TAB
}
"""
