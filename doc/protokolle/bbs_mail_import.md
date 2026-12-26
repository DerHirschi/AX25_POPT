# BBS mail import file

| | |
|---|---|
| Status | **built** (old format, L28 R42); format and error cases fixed in the R65 BBS hunt (KOORDINATION, 2026-12-26). The BID part (5.) is planned for R66, decision (a) of KOORDINATION |
| Owner | DEV-BBS |
| Code | `bbs/bbs_mail_import.py` (file, parser; no Tk, no DB), `BBS._mail_import_task` in `bbs/bbs_main.py` (store, queue, sysop PN) |
| Layer | a local file the sysop (or a program of the sysop) writes; never from the network |
| Tests | `tests/test_bbs_mail_import_keep.py`, `tests/test_bbs_mail_import_r65.py`; independent tests by DEV-Testwache against this document |

Placeholders: calls `MD1BBS`, `MD5USR`, `MD6USR`.

## Kurzfassung (Deutsch)

Eine Textdatei `data/bbs/import/import.poxt` mit Mails im Format "Zeile SP/SB, Betreff, Text, /EX". Die Box
liest sie jede Minute. Jede Mail wird als eigene Mail der Station gespeichert (mit Fußzeile) und zum Forward
eingereiht. Die Datei verschwindet erst, wenn **alle** Mails gespeichert sind:
- Formatfehler irgendwo: nichts wird importiert, die Datei bleibt ganz als `.bad-<Zeit>`, der Sysop bekommt eine
  PN mit Zeile und Grund.
- Eine Mail lässt sich nicht speichern: die anderen sind drin, die abgelehnten bleiben als `.failed-<Zeit>`
  (nur sie, im selben Format), PN an den Sysop. Die Datei kann so wie sie ist zurückgelegt werden.
- Eine gespeicherte Mail lässt sich nicht einreihen: sie liegt bei den Entwürfen, die PN nennt ihre MID.

## 1. File and run

- Path: `CFG_bbs_import_path + CFG_bbs_import_file` (`data/bbs/import/import.poxt`).
- The BBS looks at it every 60 s (BBS task `mail_import`, run in the BBS tasker, not in the GUI).
- An empty or missing file: nothing happens.
- The file is first renamed to `import.poxt.work` (atomic): a program that writes on starts a new
  `import.poxt`, which the next round takes. A `.work` that is left (crash) is taken before a new file.
- A `.work` that can be neither removed nor renamed (read-only directory) is marked and not taken again until it
  changes (no import twice, one log line).

## 2. Format

Bytes; the line end is the first of CR LF, CR, LF found in the file, the same for the whole file. Text is read as
UTF-8 for the head and subject (bad bytes dropped), the mail text is kept as bytes.

```
SP MD6USR @ MD2BBS.#HH.DEU.EU < MD5USR $BID
Subject line
text line 1
text line 2
/EX
SB ALL @ WW < MD5USR
Rundspruch
Text
/EX
```

Each mail is:

1. **Head line**, starts with `SP ` (personal mail) or `SB ` (bulletin), any case:
   `SP|SB <to> [@ <to_bbs>] < <from>[@<from_bbs>] [$<bid>]`
   - ` < ` (blank, `<`, blank) separates recipient and sender; it is required.
   - `SB` needs ` @ <distribution>`.
   - Blanks around each part are dropped, each part is upper case.
   - `<to>` and `<from>`: a call as at the box prompt (`bbs_submit.is_call`: 2–6 ASCII letters or digits, SSID
     0–15). For `SB`, `<to>` is the topic (`ALL`, `WX`), the same rule.
   - `<to_bbs>`, `<from_bbs>`: a hierarchical address (`bbs_submit.ADDRESS_RE`: `A–Z 0–9 . # -`, at most 40),
     its first part a call.
   - `$<bid>`: read, see 5.
2. **Subject**: the next line, whatever it is (an empty line becomes one blank).
3. **Text**: the lines up to the end mark, at least one (an empty line counts).
4. **End mark**: a line `/EX`, any case, blanks around allowed.

Blank lines (only blanks) between mails are allowed. Nothing else may stand outside a mail.

The box then sets, for every imported mail:
- sender BBS: this box (`<user>.<regio>` of the BBS config); a `@<from_bbs>` of the head is checked but not used;
- the mail footer (`bbs_mail_fusszeile.md`, kind `user`); a footer block of another PoPT already in the text is
  replaced;
- a new own BID (until 5.);
- the normal forward choice (local, PN route, bulletin partners).

## 3. Format errors

Any of these is a format error of the whole file:

| Case | Reason in the PN (`Error:`) |
|---|---|
| no mail in the file (only blanks) | `no mail in the file` |
| fewer than 4 lines | `N line(s), a mail needs 4` |
| a line outside a mail that is not blank and not `SP`/`SB` | `line N: text outside a mail (a mail starts with SP or SB)` |
| head without ` < ` | `line N: no ' < ' (sender)` |
| `SB` without ` @ ` | `line N: SB without ' @ ' (distribution)` |
| bad recipient / recipient BBS / sender / sender BBS | `line N: invalid recipient` (… `recipient BBS`, `sender`, `sender BBS`) |
| `/EX` right after the subject | `line N: mail without text` (N: its head line) |
| the file ends inside a mail | `line N: mail without '/EX'` (N: its head line) |

Then:
- nothing of the file is stored, also not the good mails before the error;
- the file is kept whole, byte for byte, as `import.poxt.bad-<YYYYmmdd-HHMMSS>`;
- the sysop gets a PN, topic `IMPORT ERROR`, with the reason and the file name. The sysop fixes the file and puts it back
  as `import.poxt`.

## 4. Store and queue

Without a format error, each mail in order:

1. stored as an own mail (`new_own_msg`, kind `user`). A refused store (MID 0, or an exception of the DB) does
   not stop the others.
2. All mails tried: if every one was stored, the `.work` is removed (or, if that fails, renamed to `.done-<time>`).
3. If some were refused: their lines (head to `/EX`, the file's line end) are written to
   `import.poxt.failed-<time>`, the `.work` is removed. The stored mails are **not** in it: putting it back as
   `import.poxt` imports only the rest, nothing twice. If `.failed` cannot be written, the whole `.work` is
   renamed to it (the PN says how many were stored already).
4. Each stored mail is queued for forward (`add_local_msg_to_fwd_by_id`). A mail with MID 0 is never queued. A
   stored mail that cannot be queued stays in the outbox as draft.
5. A refused store or a mail not queued: one PN to the sysop, topic `IMPORT ERROR`, with the number of refused
   mails, the `.failed` file, the number stored, and the MIDs not queued.

Nothing went wrong: no PN.

## 5. BID (planned R66)

Decision (a) of KOORDINATION (2026-12-26), not built in R65 (today the `$<bid>` is read and dropped; every mail
gets a new own BID):

- A valid `$<bid>` that this box does not know is kept: the mail goes out with it (no duplicate when the same
  bulletin is imported at two boxes or twice).
- A known or invalid BID: that mail is dropped with its reason in the sysop PN (in the `.failed` file, like a
  refused store).
- Sender BBS stays this box, unless an `R:` line in the text shows another one.

## 6. Not in the format

- No `SR` (reply), no `CC`, no binary or 7PLUS parts (a 7PLUS text is a normal text).
- No size limit of its own (the store's limits apply).
- The file is local only; no network path writes it.
