# PoPT BBS bulletin themes (PRIO 163)

| | |
|---|---|
| Status | built (R80): step 1 config, check, factory themes, assignment, unassigned rubrics and their warning; step 3 CLI `LT`; step 4 NNTP theme groups (`bbs_nntp.md` 2.3, 3.3a, 10). Import (step 2), theme dialog and message center tree (5) follow |
| Decisions | KOORDINATION>BBS-210/211/212 (user 28.12.), sketch `DEV-BBS/planung/SKIZZE_P163_THEMEN.md` |
| Code | `bbs/bbs_themes.py` (pure: `norm`, `factory`, `Assignment`, `Unassigned`), `bbs/bbs_cfg_check.check_themes`, K1 `bbs/bbs_cfg_compat.NEW_KEYS['bl_themes']`, `BBS.get_themes` / `get_themes_unassigned` / `_themes_task` |
| Tests | `tests/test_bbs_themes_p163.py` |

## Kurzfassung (Deutsch)

Ein **Thema** fasst Bulletin-Rubriken zusammen (wie die „theme zones“ von FBB THEMES.SYS; nur Format und
Verhalten, kein Code). Das erste Thema, das eine Rubrik trifft, bekommt sie; eine Rubrik ohne Thema landet im
**Default-Thema** (Werk `DIVERS`) und wird einmal gemeldet. Themen ordnen nur die Anzeige (NNTP-Gruppen,
Nachrichten-Center, CLI `LT`) – Speicherung, Forward, Rechte und `hide_rubrics` bleiben unverändert. Eine
bestehende Box hat keine Themen, bis der Sysop sie einrichtet; eine neue Installation bekommt die Werksvorgabe.

## 1. Config

BBS key **`bl_themes`** (`bbs_main`), K1 box key: missing = `None` = no themes (as before). Only a new installation
gets the factory value written (`popt_config._factory_new_install` at the first start, F4); a kept box loads
it with a button (step 5).

```python
'bl_themes': {
    'themes': [{'id': 'SAT', 'label': 'Satellit', 'match': ['AMSAT', 'KEPS', 'SAT*']},
               {'id': 'DIVERS', 'label': '', 'match': []}],
    'default': 'DIVERS',
}
```

| Field | Rule |
|---|---|
| `id` | `[A-Z0-9][A-Z0-9-]{0,11}`, unique; the NNTP group `bbs.<id lower>` and the CLI name; stays when the label changes |
| `label` | 0–24 printable characters; `''` = the translated factory name (string key `bbs_theme_<id>`, 11 languages) or the id |
| `match` | 0–64 entries: a rubric `[A-Z0-9]{1,8}`, a prefix `SAT*` (1–7 characters, one `*` at the end) or `@LOCAL` (the rubrics of `local_theme`). No other wildcard, no regular expression |
| `themes` | 1–50 |
| `default` | the id of one theme of the list; takes every rubric no theme matches (it may have entries itself) |

The check (`bbs_cfg_check.check_general` → `check_themes`, the one save path `apply_cfg`) refuses the whole
value on any error. Every error is on the field `bl_themes` (no dotted field: the settings window reads `a.b` as
partner `a`); the value names the theme, `'2 DX: D X'`. Text keys `bbs_err_themes_*` (11 languages).

## 2. Assignment

`Assignment(cfg, local_theme)`: the themes in list order; the first theme that matches a rubric takes it. Inside
a theme an exact entry or a prefix matches (the same rubric in two themes: the first). `@LOCAL` = the current
`local_theme` list. The case is ignored. A rubric no theme matches → `default` (`is_assigned` False). Lookups are
cached per config (`BBS.get_themes`, rebuilt when `bl_themes` or `local_theme` change). `group(counts)` gives the
themes with bulletins in list order, each with its rubrics sorted by name (the view of NNTP, message center and
CLI). 500 rubrics × 50 themes × 64 entries: well under 0.5 s (test).

### Factory themes

AFU, TECHNIK, SAT, DX, DIGI, SOFT, WX, INFO, LOKAL (`@LOCAL`, TEST), DIVERS (default, no entries) – usual rubric
names as a start, not taken from any live box (`bbs_themes.FACTORY`).

## 3. Rubrics without a theme (KOORDINATION>BBS-212)

- The BBS cron step `themes` (every 60 s, the first after 30 s; only with themes) reads the rubric list of the box
  (`bbs_web_rubrics`, bulletins not trashed or held – the set the views show). Every way a bulletin comes in
  (forward, local, SMTP, NNTP, import) ends there, so no way is left out.
- `Unassigned.sync` keeps the rubrics no theme takes with the number of their bulletins, the time first and last
  seen, the BID and the sending box of the newest one (`data/bbs/themes_unassigned.json`, 0600, atomic, at most
  once a minute and at the end; at most 500 rubrics, 256 KiB; a broken or too big file is set aside as `.bad`).
- **One warning per rubric**, kept over a restart: BBS log `Bulletin <BID> / rubric <Y> has no theme (-> DIVERS),
  from <box>`, the BBS event log (kind `theme`, severity `warn`, PRIO 119) and notify category **`bbs_theme`**
  (on by default; short text with the rubric, BID and box only in the detail part). Later bulletins of that
  rubric only count. `bbs_changed(what='themes')` for open views.
- **Switching themes on** (the first sync with themes, e.g. the factory themes on a kept box): one summary
  `<n> rubrics have no theme ...` instead of a warning each.
- **Against a flood** (SECURITY>BBS-101 SOLL 1; rubrics come from foreign boxes): only rubrics of the form
  `[A-Z0-9]{1,8}` are listed, others are counted and left out (one info line, throttled). With 500 rubrics in the
  list a new one gets no warning of its own: one summary `<n> more rubrics have no theme, the list of 500 is
  full` a day (BBS log, event log, notify `bbs_theme_many`), the day kept over a restart (`od`).
- A rubric that gets a theme, or has no bulletin left, leaves the list; it is warned about again if it comes back
  without a theme. Themes switched off: the list is emptied, the next switching on is a summary again.

## 4. CLI `LT` and NNTP

- `LT [<no>|<id>|ALL]` (user command, rights like `LB`): per theme the number of bulletins and its rubrics, the
  default theme marked `*`; `LT <no>|<id>` the rubrics of one theme with their counts; `ALL` also the themes
  without bulletins. 7-bit, 79 columns. Without themes it lists all rubrics.
- NNTP: the themes are the groups (`bbs_nntp.md` 3.3a): `bbs.<theme id>`, the rubric in `Keywords` and before the
  subject, old rubric groups as aliases, the rubric of a POST from `Keywords`, the answered article or the one
  exact rubric of the theme (`bbs_nntp.md` 10).

## 5. Remote GUI, security

Themes are data of the BBS config: read and written with the settings (`bbs.cfg_apply`), admin. No file path of
the core's computer, no secret, entries are prefixes only (no costly pattern). The import (step 2) takes the file
TEXT from the client.
