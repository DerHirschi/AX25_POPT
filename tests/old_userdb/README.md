User DB and MH files written by PoPT 2.127.11 itself (5f836cd4^, the last release before the R series), for
tests/test_userdb_upgrade_2127.py (upgrade path KOORDINATION>USERDB-24). Built with the old code (git archive of
5f836cd4^, its own USER_DB.save_data(); the MH file in the format of its MH.save_mh_data()). Only example values
(MD calls, RFC 5737 addresses, example.org, invented passwords). Not real user data.

- UserDB.json: level, custom rights (with 'all' without and with login), a blocked entry, AXIP, passwords,
  umlauts, empty and heard-only entries; last_conn of never connected entries is the old save time (U2).
- mh_data.popt: five entries on three ports, a digipeated route, an AXIP address.

Way back (r42 files loaded by 2.127.11) was checked by hand on 2026-12-22: loads without a warning, no field
of 2.127.11 lost, rights, block and passwords kept.
