# BBS mail import file

| | |
|---|---|
| Status | **built** (old format, L28 R42); format and error cases fixed in the R65 BBS hunt (KOORDINATION, 2026-12-26); the BID (5.) in R66, decision (a) of KOORDINATION; sender BBS from an R: line (A) R66 |
| Owner | DEV-BBS |
| Code | `bbs/bbs_mail_import.py` (file, parser; no Tk, no DB), `BBS._mail_import_task` in `bbs/bbs_main.py` (store, queue, sysop PN) |
| Layer | a local file the sysop (or a program of the sysop) writes; never from the network |
| Tests | `tests/test_bbs_mail_import_keep.py`, `tests/test_bbs_mail_import_r65.py`, `tests/test_bbs_mail_import_bid_r66.py`, `tests/test_bbs_mail_import_gaps_r66.py` (B12, B13), `tests/test_bbs_import_subject_r72.py` (subject charset, R72), `tests/test_bbs_import_file_ends_r73.py` (BOM, ^Z, R73); independent tests by DEV-Testwache against this document |

Placeholders: calls `MD1BBS`, `MD5USR`, `MD6USR`.

## Kurzfassung (Deutsch)

Eine Textdatei `data/bbs/import/import.poxt` mit Mails im Format "Zeile SP/SB, Betreff, Text, /EX". Die Box
liest sie jede Minute. Jede Mail wird als eigene Mail der Station gespeichert (mit Fußzeile) und zum Forward
eingereiht. Die Datei verschwindet erst, wenn **alle** Mails gespeichert sind:
- Formatfehler irgendwo: nichts wird importiert, die Datei bleibt ganz als `.bad-<Zeit>`, der Sysop bekommt eine
  PN mit Zeile und Grund.
- Eine Mail lässt sich nicht speichern: die anderen sind drin, die abgelehnten bleiben als `.failed-<Zeit>`
  (nur sie, im selben Format), PN an den Sysop. Die Datei kann so wie sie ist zurückgelegt werden.
  Lässt sich `.failed` nicht schreiben, bleibt die ganze Datei dort; die PN sagt das und nennt die schon
  gespeicherten Mails. Solange PoPT läuft, werden diese beim Zurücklegen ausgelassen; nach einem Neustart
  entfernt der Sysop sie vorher von Hand.
- Rechte: Der Ordner wird auf 0700 gesetzt, `.failed` und `.bad` auf 0600, egal welche umask. Ein Programm unter
  einem anderen Benutzer kann dann nicht mehr hineinschreiben. Unter Windows ändert sich nichts.
- Eine gespeicherte Mail lässt sich nicht einreihen: sie liegt bei den Entwürfen, die PN nennt ihre MID.
- Eine `$BID` im Kopf bleibt erhalten, wenn sie gültig und hier unbekannt ist (danach gilt sie als bekannt).
  Eine bekannte oder ungültige BID: diese Mail kommt nach `.failed`, mit Grund in der PN.
- Eine R:-Zeile ganz am Textanfang bestimmt die Absender-Box (die unterste). Seit BBS-151 kommen diese Zeilen in den
  Forward-Kopf unter unsere R:-Zeile (wie FBB); steht die eigene Box darin, geht die Mail nach `.failed`.

## 1. File and run

- Path: `CFG_bbs_import_path + CFG_bbs_import_file` (`data/bbs/import/import.poxt`).
- The BBS looks at it every 60 s (BBS task `mail_import`, run in the BBS tasker, not in the GUI).
- An empty or missing file: nothing happens.
- The file is first renamed to `import.poxt.work` (atomic): a program that writes on starts a new
  `import.poxt`, which the next round takes. A `.work` that is left (crash) is taken before a new file.
- A `.work` that can be neither removed nor renamed (read-only directory) is marked and not taken again until it
  changes (no import twice, one log line).
- Rights (R67 hunt): the folder is set to owner only (0700) once per run, `.failed-<time>` and `.bad-<time>` are
  0600 (they may hold PN texts), whatever the umask; as the logs and exports. A program of another user can no
  longer write into the folder: run it as the PoPT user. On Windows nothing changes. The raw texts of received
  mails that could not be stored (`data/bbs/rx_error/`) are kept the same way.

## 2. Format

Bytes; the line end is the first of CR LF, CR, LF found in the file, the same for the whole file. The head is read
as UTF-8 (bad bytes dropped), the mail text is kept as bytes. The subject (R72, KOORDINATION F4): UTF-8 when the
line is valid UTF-8, else kept lossless like a received subject (`bbs_charset.subject_from_bytes`: one character
per byte) - old box files are latin-1 or CP437. It is shown through `display_text` (guesses UTF-8 / CP437 /
Windows-1252 / latin-1) and forwarded with the bytes of the file. A subject line over 200 bytes is cut to 200
(a UTF-8 character kept whole), with a log line (R72, F5); the text is not touched.
Around the file (R73, KOORDINATION F8/F9): a UTF-8 BOM (`EF BB BF`) at the very start and a `^Z` (`1A`, the DOS
end of file) after the last line - with blanks and line ends around it - are dropped before the file is read, with
one log line. A `^Z` anywhere else is read as before: in the text of a mail it is text, outside a mail the line is
an error (the whole file is kept as `.bad`).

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
   - `SB` needs `@ <distribution>`.
   - Blanks around `@` are optional (`ALL@WW` is taken); ` < ` keeps its blanks.
   - Blanks around each part are dropped, each part is upper case.
   - `<to>` and `<from>`: a call as at the box prompt (`bbs_submit.is_call`: 2–6 ASCII letters or digits, SSID
     0–15). For `SB`, `<to>` is the topic (`ALL`, `WX`), the same rule.
   - `<to_bbs>`, `<from_bbs>`: a hierarchical address (`bbs_submit.ADDRESS_RE`: `A–Z 0–9 . # -`, at most 40),
     its first part a call.
   - `$<bid>`: see 5.
2. **Subject**: the next line, whatever it is (an empty line becomes one blank).
3. **Text**: the lines up to the end mark, at least one (an empty line counts).
4. **End mark**: a line `/EX`, any case, blanks around allowed.

Blank lines (only blanks) between mails are allowed. Nothing else may stand outside a mail.

The box then sets, for every imported mail:
- sender BBS: from an R: line at the start of the text (5.), else this box (`<user>.<regio>` of the BBS config);
  a `@<from_bbs>` of the head is checked but not used;
- the mail footer (`bbs_mail_fusszeile.md`, kind `user`); a footer block of another PoPT already in the text is
  replaced;
- the BID of the head when valid and unknown, else a new own BID (5.);
- the normal forward choice (local, PN route, bulletin partners).

## 3. Format errors

Any of these is a format error of the whole file:

| Case | Reason in the PN (`Error:`) |
|---|---|
| no mail in the file (only blanks) | `no mail in the file` |
| fewer than 4 lines (a line end at the very end counts as one more, empty line) | `N line(s), a mail needs 4`; with a line end at the end the file usually fails one step later (`line 1: mail without text`) |
| a line outside a mail that is not blank and not `SP`/`SB` | `line N: text outside a mail (a mail starts with SP or SB)` |
| head without ` < ` | `line N: no ' < ' (sender)` |
| `SB` without `@ <distribution>` (blanks around `@` optional, 2.) | `line N: SB without ' @ ' (distribution)` |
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
   renamed to it: the stored mails are in it too. The PN says the WHOLE file is kept and lists each stored mail
   (MID, recipient, subject). Put back as it is, the mails stored from it are left out while PoPT runs (their raw
   lines are remembered, sha256, at most 5000, in memory only); a mail with a BID is refused by its BID anyway (5.).
   After a restart, remove the stored mails by hand as the PN lists them.
4. Each stored mail is queued for forward (`add_local_msg_to_fwd_by_id`). A mail with MID 0 is never queued. A
   stored mail that cannot be queued stays in the outbox as draft.
5. A refused store, a mail not queued or a mail left out as stored already: one PN to the sysop, topic `IMPORT ERROR`, with the number of refused
   mails, the `.failed` file, the number stored, and the MIDs not queued; for a whole file: that it is whole and
   the stored mails; mails left out as stored already: how many.

Nothing went wrong: no PN.

## 5. BID

Decision (a) of KOORDINATION (2026-12-26), built in R66:

- `$<bid>` of the head: blanks around dropped, upper case.
- Valid: 1–12 printable ASCII characters without blank (`bbs_charset.prop_bid_ok`, ASCII only).
- A valid BID that this box does not know (`is_bid_in_db`: no mail with it, not in the BID table): the mail goes
  out with it (`add_local_msg_to_fwd_by_id(bid=…)`, in FA/FB and the R: line like every BID). After the store it
  is noted in the BID table (`note_rx_bid`): a second copy (in the same file, later import, or from a partner)
  is refused.
- A known or invalid BID: that mail is refused like a refused store (4.): its lines go into `.failed-<time>`, the
  PN has one line `Refused: <to> '<subject>': BID <bid> known` (or `invalid BID <bid>`). The other mails are
  imported.
- Without `$<bid>`: a new own BID, as before.
- A mail stored but not queued (4.) keeps its BID noted; sent again from the drafts it gets a new own BID.

Sender BBS and `R:` lines (decision (A) of KOORDINATION, 2026-12-26):

- R: lines at the very start of the text (the first text line, no blank line before; `bbs_net_data.parse_r_line`)
  name the sender BBS: the address of the lowest of them (the box the mail came from), if it is a valid address
  (2.). Else, and without such a line, the sender BBS is this box.
- Until BBS-151 the R: lines stayed in the text, unchanged, not moved into the forward header: the forward put our
  R: line, a blank line and the From:/To:/X-Info block before the text, so the partners see only this box as
  path and the old R: lines as text (`From:` shows the sender BBS).
- Since BBS-151 they are moved into the forward header (as FBB does): `bbs_forward.md` 3.15.

## 6. Not in the format

- No `SR` (reply), no `CC`, no binary or 7PLUS parts (a 7PLUS text is a normal text).
- No size limit of its own (the store's limits apply).
- The file is local only; no network path writes it.
