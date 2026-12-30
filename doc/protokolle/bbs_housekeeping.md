# BBS housekeeping (audit A7, N3/H1+H2) – spec

| | |
|---|---|
| Status | **spec first, nothing built** (R82/R83). Read by DEV-Security: OK with 2 MUSS, 4 SOLL, 2 KANN, all taken in (SECURITY>BBS-127). Sketch `DEV-BBS/berichte/SKIZZE_A7_BBS_HOUSEKEEPING.md`; user decisions 29.12. (KOORDINATION>BBS-247) marked **[Nutzer 29.12.]**, coordination decisions **[K 29.12.]**. Security reading and Testwache tests before the build. |
| Owner | DEV-BBS (rules, run, archive, return, facades); DEV-DB (table `pms_in_hk`, portions, flag X; co-owner per audit); DEV-Core (night-job step); DEV-GUI (window part, optional) |
| Code (planned) | `bbs/bbs_housekeeping.py` (no Tk, no network), `sql_db/db_bbs_hk.py` (DEV-DB), the step in `core/db_nightjob.py`, checks in `bbs/bbs_cfg_check.py` |
| Related | `bbs_forward.md` 3.8 (no-route answers, 3.8.3), `bbs_netx.md` 3.2.2 (route ask), P164 (`DEV-Core/planung/SKIZZE_P164_SD_SCHONUNG.md`) |

## Kurzfassung (Deutsch)

- Die BBS räumt einmal je Nacht im Nachtjob auf, gestückelt und gedeckelt (P164).
- Ab Werk ist das Housekeeping an. Der erste Lauf ist ein Trockenlauf mit Bericht, bis der Sysop bestätigt.
- Fristen: gelesene PN 90 Tage, ungelesene PN 180, weitergeleitete PN 30, Bulletins 60. `LT:` gilt, gekappt auf 365.
- Abgelaufene Mails bekommen das neue Flag `X`, sie sind dann „abgelaufen“. `DL` bleibt „vom Nutzer gelöscht“.
- Nach 14 Tagen im Papierkorb werden Mails archiviert (ein ZIP je Nacht, 24 Monate behalten) und gelöscht. Die BID bleibt bekannt.
- HOLDTIME ist ab Werk aus. Die Rücksendung einer PN ohne Weg an den Absender ist ab Werk aus.
- Der frühere Stand liegt in einer eigenen Tabelle `pms_in_hk`. Es gibt keine Migration einer bestehenden Tabelle.

## 1. Run

- **DB interface** (DEV-DB, `sql_db/db_bbs_hk.py`, DB>BBS-31): `bbs_hk_candidates(after_msgid, limit, skip_flags)`
  in MSGID order, `bbs_hk_expire`, `bbs_hk_restore`, `bbs_hk_purge` (the archive is written before it),
  `bbs_hk_counts`. With the DB off, each gives `[]` or `{}`.
- **Where:** one step `bbs_housekeeping` of the night job (`core/db_nightjob.py`), after the held-mail log retention
  and before the backup. SQLite and MySQL. Worker thread of the night job, never the tasker loop.
- **Portions:** at most `hk_portion` (200) mails per transaction, stop check and WAL pace between portions, at most
  `hk_max_portions` (50) portions a night. The rest waits for the next night, so the first run on an old box spreads
  over several nights.
- **Not under a forward session:** while a forward session runs, the step waits up to 30 min; then the night is
  "skipped" (one INFO line, no retry that night).
- **Dry run [Nutzer 29.12.]:**
  - `hk_on` defaults to True, `hk_dry_run` to True.
  - A dry run counts what each stage would do and changes nothing. It writes the report (sysop PN plus the status
    of the facade).
  - The sysop ends the dry run once (`bbs.hk_confirm`, GUI, CLI); after that the runs are real.
  - A config import never ends the dry run.
- **Result:**
  - one BBS_LOG INFO line with the numbers per stage;
  - a sysop PN only for the dry run report and on errors (no daily mail);
  - an event for the night-job listeners.

## 2. Stages of a mail

`active` → (lifetime) → **`X` expired** → (`hk_trash_days`) → archived + deleted.

- **X [K 29.12.]:** a flag of its own, so that "expired" and "deleted by the user" stay apart.
  - Lists filter `X` like `DL`. The trash shows `X` ("expired") apart from `DL`.
  - Restore sets the flag back from the new table `pms_in_hk` (`MSGID` key, `prev_flag`, `ts`; DB>BBS-30, like
    `pms_in_hold`), so `pms_in_msg` gets no ALTER.
  - An older PoPT after a step back does not know `X` and shows such mails as normal mails again; nothing is lost.
  - The final stage deletes the `pms_in_hk` row with the mail.
- **Final:** after `hk_trash_days` in `X` or `DL`. The clock starts when the flag was set:
  - for `X`, `pms_in_hk.ts`;
  - for `DL`, the last `trash`/`discard` entry of the held-mail log;
  - for a `DL` without such an entry (older versions), the first night the run sees it (noted in `pms_in_hk` with
    `prev_flag` `DL`).

  Then:
  1. the archive (4), when on;
  2. DELETE of the mail in `pms_in_msg`, its `pms_out_msg` copies and its `pms_fwd_q` rows;
  3. `bbs_bid.status = 'D'`: the BID stays known, so the mail is never taken again.
- **Never by age:**
  - held mails `H` (only HOLDTIME, 3);
  - drafts `E`;
  - mails with open queue rows (`F`, `$`, `SW`, `S=` a running session; `FWD_Q_GUI_ACTIVE_FLAGS`, DB>BBS-31);
  - mails marked by the user (`MC:` marks, `bbs_mark_set`).
- **Age:** `rx_time` (local arrival). Never `time`, which comes from the R: line and has outliers.

## 3. Lifetimes (`bbs_hk_cfg` in `getNew_BBS_cfg`, days, 0 = never) [Nutzer 29.12.]

| Key | Default | Effect |
|---|---|---|
| `hk_on` | True | main switch |
| `hk_dry_run` | True | until the sysop confirms (1) |
| `hk_pn_read_days` | 90 | read PN to a local user → X |
| `hk_pn_unread_days` | 180 | unread PN to a local user → X |
| `hk_pn_fwd_days` | 30 | forwarded PN (every queue row done: `S+`, `S-`, `S=`, `R`, `EE`) → X |
| `hk_bl_days` | 60 | bulletins → X |
| `hk_rules` | `[]` | special lifetimes `{match: to/from/at/subject, value, days}`, at most 50, first hit wins (e.g. daily PN of a machine 7 days, H2); `value` is a fixed text or a wildcard (`fnmatch`, `*` and `?`), never a regex, at most 40 characters (SOLL 4) |
| `hk_lifetime` | True | `LT:nnn` of the R: line or field 8 of an FA/FB proposal as lifetime, cut to 1..`hk_lifetime_max` |
| `hk_lifetime_max` | 365 | cap of `LT:` |
| `hk_lifetime_min_pn` | 7 | KANN 2: `LT:` of a PN to a local user is never shorter than this (an `LT:1` of the sender does not take an unread PN after one day) |
| `hk_hold_hours` | 0 (off) | HOLDTIME: release a held mail after n hours (audit `release`, by `system`, via `holdtime`) |
| `hk_noroute_return_days` | 0 (off) | PN without a way back to the sender after n days (5) |
| `hk_trash_days` | 14 | X / DL → final |
| `hk_archive` | True | archive at the final stage (H1 a) |
| `hk_archive_keep` | 24 | months of archives kept (night files, 4) |
| `hk_portion`, `hk_max_portions` | 200, 50 | 1 |

All keys of this table have a field on the page BBS settings › Housekeeping (since R83, Luecken-Audit N1: the
return limits `hk_return_lines`/`hk_return_per_day` in the group with HOLDTIME, the portions in the archive group).

The checks are in `bbs_cfg_check` (one source for GUI, CLI, Web and wizard): ranges 0..3650 days, rule form, rule
count. A rule with a bad form is not saved (error), never guessed.

## 4. Archive (H1 a)

- One file per night that archives: `data/bbs/archive/bbs_YYYY-MM-DD.zip`, holding `bbs_YYYY-MM-DD.txt` in the
  import format (`bbs_mail_import.md`, `S<typ> … /EX`; a text line `/EX` gets a leading `>`), so the import of PoPT
  reads it back. The ZIP is written atomically (temp + rename).
- **SECURITY>BBS-129 SOLL 1 (P164):** a night writes only its own mails, never the month again (no write load or RAM
  that grows over the month). A second run in the same night writes that night's file anew (it holds one night).
- `hk_archive_keep` counts months: the night files of the oldest months over it go. Only names of the form
  `bbs_YYYY-MM-DD.zip` are removed, never another file of the sysop in the folder (KANN 2).
- Any error while writing (also MemoryError, LargeZipFile) leaves no temp file and writes nothing; the mails stay X
  (KANN 1). Temp files `.bbs_arch_*.tmp` older than an hour (power cut) go at the next run (KANN 3).
- **SECURITY>BBS-127 MUSS 2:** the archive holds PNs (private data). The dir `data/bbs/archive` is made with mode
  0700 (`make_private_dir` / `secure_dir` as `data/security`), the files 0600, written atomically. Never under a web
  or FTP path. Test: the mode of dir and file.
- Free space below twice the estimated size: no archive and no final stage that night; the mails stay X (nothing
  lost), with a WARNING.
- In the SD mode of P164 the archive and the final stage run once a week (Sunday night); the X stage stays nightly.

## 5. PN without a way: return to the sender [Nutzer 29.12.]

- Off by default (`hk_noroute_return_days` 0).
- When on: a PN that has stood with no forward way (no partner from the PN lookup) for n days goes back to its
  sender as a new PN of this box.
- Format, as FBB does it (described from its documentation and behaviour, no text taken over):
  - To the sender at the box of the **lowest** R: line (the origin), from this box.
  - Subject `Undelivered mail in <own call>`.
  - Text: one line naming this box and the date, then the reason (an own text, `bbs_spn_hk_return_noroute`, 11
    languages), a blank line, the head line of the original (`SP <to> @ <at> < <from>`), its subject and at most
    `hk_return_lines` (10) lines of its text.
- At most one return per BID (the memory of `bbs_forward.md` 3.8.1, reason `hk_return`), and at most
  `hk_return_per_day` (20) returns a day in all (KANN 1: the lowest R: line can be forged). Never for a bulletin,
  never for a mail of a service address, never for a return itself (subject check).
- Built (R82; SECURITY>BBS-130: the BID is saved before the send, a memory that cannot be written stops the
  returns of the night; loaded once a night): the night run picks the PN (`bbs_housekeeping.noroute_due`: a PN not for a local user, never queued,
  not held, draft, gone or marked, older than n days, no return itself); the dry run only counts (`returned`). The
  BBS sends it only while there is still no way (`_get_fwd_bbs_pn` asked again: a partner may have come meanwhile)
  as a PN of this box, flag `S+` (`BBS._hk_return`). The memory is `data/bbs/hk_returns.json` (0600, atomic; BIDs
  365 days, at most 5000; the count of the UTC day) - `bbs/bbs_hk_return.py`. The original PN stays and expires by
  its lifetime.
- Settings part: `hk_noroute_return_days` in the group "Held and undeliverable mails" (0 = off).
- The no-route answers of other boxes are read in `bbs_forward.md` 3.8.3.

## 6. Schema and backup [K 29.12.]

- Schema (DEV-DB, DB>BBS-30): only the new table `pms_in_hk`, created at the first use (migration rule 1). There is
  no change of an existing table, so A7 needs **no migration**.
- The backup before migrations (audit A10), a shared block of DEV-Core / DEV-DB for every other migration, is
  therefore not a condition of A7. It stays its own task.

## 7. Facades, GUI, rights

- Queries and commands, admin, remote with audit (N172/N173):
  - query `bbs.hk_status`: last run, numbers per stage, dry run report, next run;
  - command `bbs.hk_confirm`: ends the dry run, audit;
  - command `bbs.hk_run_now`: one run now, in portions, audit.
- **From the network (SOLL 3, with DEV-Core's STEP_UP / STEP_UP_IF table):** these need the step-up `switch`:
  - `bbs.hk_confirm` (real deletions start after it);
  - `bbs.hk_run_now` when the dry run is over;
  - config changes that delete more: a shorter `hk_*_days` or `hk_trash_days`, `hk_archive` off, `hk_dry_run`
    False, a new rule or a rule with fewer days.
- Settings: a part "Housekeeping" in the BBS settings window, without scrolling (a sub-tab only after asking the
  user).
- Trash: column "expired", restore for X.

## 8. Tests (Testwache, before the build is picked)

- every lifetime and rule, edge days, `LT:` and its cap;
- the dry run changes nothing and reports the same numbers as the real run;
- portions, the limit per night, stop, skip under a forward session;
- X and restore;
- the final stage keeps the BID (a mail offered again is refused);
- the archive reads back through the import;
- low disk: no loss;
- HOLDTIME; the return (once per BID, never for a bulletin or a return);
- the `pms_in_hk` table created at the first use and the step back to an older version;
- SQLite and MySQL;
- budget run S8 with seed ×10 below 5 MB a night.
