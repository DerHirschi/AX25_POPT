"""
PRIO 120 cut 2: the data of the forward queue tabs (gui/bbs_gui/guiBBS_fwd_q.FwdQPanel) without a core, for the
tests of the BBS window: the state {call: port}, the partner counters and the page reads (queue, partner, statistic)
answered at once from a blown-up state (P131: 5000 queue mails, 50 partners on 3 ports). Invented calls only.
"""
from unittest import mock

from tests.test_gui_bbs_fwd_window_r66 import state as fwd_state

QUEUE_N = 5000
LONG_SUB = 'Wochenbericht der Relaisgruppe mit allen Werten und Anhängen ' * 2


def queue_rows(n=QUEUE_N):
    """ the 12 fields of a bbs.fwd_queue_page row: fwdid, bid, from, from@, to, to@, partner, type, subject, size,
        flag, tx time """
    return [[f'{i}_MD{i % 9 + 1}B{i % 50:02d}', f'{i:06d}_MD2BBS', f'MD{i % 9 + 1}USR', 'MD2BBS', 'ALLE',
             '#AB.DEU.EU', f'MD{i % 9 + 1}B{i % 50:02d}', 'B', LONG_SUB[:70], 123456, 'F', '2027-01-01 00:00']
            for i in range(n)]


class FwdQFake:
    def __init__(self, n_partners=50, ports=(1, 2, 3), n_queue=QUEUE_N):
        self.state = fwd_state(n_partners, ports)
        self.queue = queue_rows(n_queue)
        self.started = []

    def slim(self):
        return {'ports': self.state['ports'],
                'partners': {c: v['port_id'] for c, v in self.state['partners'].items()}}

    def counters(self, call):
        var = self.state['partners'].get(call)
        if not var:
            return {}
        return dict({k: v for k, v in var.items() if k not in ('queue', 'next_q')},
                    queue_n=len(var['queue']), next_n=len(var['next_q']), queue_bytes=0)

    def pages(self, reader, args, on_page=None, done=None):
        self.started.append(reader._name)
        parts = self.state['partners']
        if reader._name == 'bbs.fwd_q_stats':
            rows = [[c, v['statistic']] for c, v in sorted(parts.items())]
        elif reader._name == 'bbs.fwd_q_partner':
            var = parts.get(args.get('call'), {})
            rows = [list(r) for r in var.get('queue', ())] if args.get('view') == 'queue' else \
                [[b] for b in var.get('next_q', ())]
        elif reader._name == 'bbs.fwd_queue_page':
            rows = [list(r) for r in self.queue]
        else:
            rows = []
        page = {'rows': rows, 'more': False, 'active_only': True, 'ts': 1}
        if on_page is not None and on_page(rows, page) is False:
            return
        if done is not None:
            done(rows, page)

    def patches(self):
        from gui.bbs_gui.guiBBS_fwd_q import FwdQPanel
        return (mock.patch.object(FwdQPanel, '_state', lambda _self: self.slim()),
                mock.patch.object(FwdQPanel, '_counters_of', lambda _self, call: self.counters(call)),
                mock.patch.object(FwdQPanel, '_read_conn_his', lambda _self: None),
                mock.patch('gui.bbs_gui.guiBBS_fwd_q.PageReader.start',
                           lambda reader, args, on_page=None, done=None: self.pages(reader, args, on_page, done)),
                mock.patch('gui.bbs_gui.guiBBS_fwd_q.call_soon', lambda *_a, **_k: 1),
                mock.patch('gui.guiMain.ui_access.snapshot_version', lambda *_a: 0))

    def start(self, test):
        for p in self.patches():
            p.start()
            test.addCleanup(p.stop)
        return self


def icons():
    """ the guiIcon of a root window stand-in (no images in the tests) """
    from types import SimpleNamespace
    return SimpleNamespace(get_conn_typ_icon_16=dict, get_fwd_q_icon_16=dict)
