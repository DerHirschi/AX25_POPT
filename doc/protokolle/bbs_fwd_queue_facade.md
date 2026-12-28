# Forward queue window in the facade: pages (TW-P147-3, R75)

| | |
|---|---|
| Status | PoPT-internal (S2 facade, local and remote admin) |
| Code | `bbs/bbs_ui_port.py` (`bbs.fwd_q_state`, `bbs.fwd_queue_page`, `bbs.fwd_q_partner`, `bbs.fwd_q_stats`), `gui/bbs_gui/bbs_pages.py`, `gui/bbs_gui/guiBBS_fwd_q.py` |
| Tests | `tests/test_bbs_fwd_queue_pages_p147.py`, `tests/test_bbs_ui_port.py`, `tests/test_bbs_fwd_partner_r71.py` |
| Owner | DEV-BBS |

## Kurzfassung (Deutsch)

Die FWD-Queue-Tabelle (1,2 MB bei 7000 Zeilen) und der Fensterzustand (alle Queue-Einträge aller Partner:
251 KB bei ×1, 2,5 MB bei ×10) passten nicht in eine Netznachricht (256 KiB), und ein Fern-admin verlor die Verbindung.
Jetzt kommen Tabelle, Partner-Queues und Statistik seitenweise, die neuesten Zeilen zuerst; das Fenster zeigt die
erste Seite sofort und lädt den Rest nach. Der Fensterzustand hat nur noch Ports und die Zuordnung Partner→Port.

## 1. Problem

The Testwache measured over the real listener (PRIO 147): `bbs.fwd_queue` 1.2 MB at the live size (7000 rows),
`bbs.fwd_q_state` 251 KB at x1 and 2.5 MB at x10 (every open entry of every partner, plus counters, statistic and
partner values). A wire message holds at most `wire.MAX_TEXT_BYTES` (256 KiB); the remote admin's connection broke.

## 2. Facade

All four names are admin and local_only, as before (a remote admin may, N172).

- **`bbs.fwd_q_state`** (snapshot, 1 s): `{ports {port_id: {block_timer, block_byte_c, block_tasks}}, partners
  {call: port_id}}`. x50 (5000 partners): about 100 KB.
- **`bbs.fwd_q_partner`** (query) `call`, `view` = `counters` | `queue` | `next_q`, `offset`, `limit` (1..500):
  - `counters`: `{call, view, partner}`. `partner` is `{port_id, byte_c, error_c, timeout, queue_n, queue_bytes,
    done, next_n, statistic, info}`; `null` for an unknown partner.
  - `queue`: a page of the open entries (flag F / S=), rows `[bid, typ, msg_size, bytes_to_send]`.
  - `next_q`: a page of the next queue, rows `[bid]`.
  - Both pages answer `{call, view, total, offset, rows, more}`.
- **`bbs.fwd_q_stats`** (query) `offset`, `limit`: the statistic of all partners sorted by call, `{total, offset,
  rows [[call, {counter: n}]], more}`.
- **`bbs.fwd_queue_page`** (query) `offset`, `limit`, `partner`, `typ`, `flag`, `text` (at most 40 characters),
  `newest_first` (default true):
  - It reads a page of the table of the last `bbs.fwd_queue_load` (memory, never the DB) and answers
    `{active_only, ts (0 = never loaded), all, total, offset, rows, more}`.
  - Filters: `partner` = the forward BBS; `typ`; `flag`; `text` (any case) in BID, from, to and subject.
  - A page also ends before its rows reach 128 KiB of JSON text, for long subjects.
- `bbs.fwd_queue` (the whole table, snapshot) stays for old clients; the window no longer reads it.
- A wrong argument raises `ValueError`; with the BBS off, `JobFailed`.

## 3. Window

`gui/bbs_gui/bbs_pages.PageReader` asks page after page over `ask_soon`, one ticket at a time; a new round or
closing the window drops the answers of the old round. In the window:

- **Queue tab:** a new round each time the table was loaded again (the version of `bbs.fwd_queue`), at once for a
  filter change or a delete. The first page shows at once; at most 20 pages of 500 rows (`QUEUE_ROWS_MAX`).
- **Partner tab:** the counters of the chosen partner are asked again every round. Its queue / next queue is read
  again when the partner, the view or its counts changed.
- **Statistic tab:** the pages of `bbs.fwd_q_stats` are read every 5 s (`FWD_Q_POLL_S`).

## 4. Tests

Inflated pseudo data in live form at x1/x10/x20/x50 (7000 queue entries, 100 partners at x1), the answers measured
with `wire.dumps`:

- **Facade:** pages, filters, wrong arguments and the byte cap.
- **Counter-check:** the old state does not fit at x10.
- **GUI:** the PageReader without Tk and with tickets; the window with 1234 rows; a partner's queue and the
  statistic.
- **Remote admin:** the real listener over loopback, the whole table in pages.
