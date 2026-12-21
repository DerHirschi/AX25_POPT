import cli  # noqa: F401  (import order of the PoPT modules, as in the other tests)
""" Config import of the MCast channel members (decision DEV-Koordination R28, MULTICAST>CONFIG-8 b):
MERGE combines local and imported members, REPLACE takes the file. A member is in one channel only (B17).
Invented calls MD<n>xxx, addresses from RFC 5737, ports 10093+n.
"""
import unittest

from cfg import cfg_transfer as T
from cfg.default_config import getNew_mcast_channel_cfg
from cfg.popt_config import Main_CFG

from cfg_tmpdir import TmpDataDirMixin

WAIT = 30


def channels(**members):
    """ channels(ch0=['MD1AAA'], ch1=[...]) -> mcast_ch_conf """
    conf = {}
    for name, calls in members.items():
        ch_id = int(name[2:])
        conf[ch_id] = dict(getNew_mcast_channel_cfg(ch_id), ch_members=list(calls))
    return conf


class MergeMembersTest(unittest.TestCase):

    def test_union_and_one_channel(self):
        old = {'mcast_ch_conf': channels(ch0=['MD1AAA', 'MD2BBB'], ch1=['MD3CCC'])}
        new = {'mcast_ch_conf': channels(ch0=['MD4DDD', 'MD3CCC'], ch1=['MD2BBB', 'MD5EEE'], ch2=['MD6FFF'])}
        T._merge_mcast_members(old, new)
        got = {ch_id: conf['ch_members'] for ch_id, conf in new['mcast_ch_conf'].items()}
        # local members stay in their local channel; new calls of the file join their channel of the file
        self.assertEqual(got, {0: ['MD1AAA', 'MD2BBB', 'MD4DDD'], 1: ['MD3CCC', 'MD5EEE'], 2: ['MD6FFF']})
        every = [call for calls in got.values() for call in calls]
        self.assertEqual(len(every), len(set(every)))                  # one channel per member (B17)

    def test_call_in_two_file_channels(self):
        # MULTICAST>CONFIG-14: a file against B17 (one call in two channels) gives it only its first channel
        old = {'mcast_ch_conf': channels(ch0=[])}
        new = {'mcast_ch_conf': channels(ch0=['MD1AAA'], ch1=['MD1AAA', 'MD2BBB'])}
        T._merge_mcast_members(old, new)
        self.assertEqual({ch: c['ch_members'] for ch, c in new['mcast_ch_conf'].items()},
                         {0: ['MD1AAA'], 1: ['MD2BBB']})

    def test_file_without_members(self):
        old = {'mcast_ch_conf': channels(ch0=['MD1AAA'])}
        new = {'mcast_ch_conf': {0: {'ch_name': 'x'}}}
        T._merge_mcast_members(old, new)
        self.assertEqual(new['mcast_ch_conf'][0]['ch_members'], ['MD1AAA'])
        for old, new in (({}, {}), ({'mcast_ch_conf': []}, {'mcast_ch_conf': {}})):
            T._merge_mcast_members(old, new)                           # no crash on odd data


class ImportMembersTest(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        src = Main_CFG()
        self.addCleanup(src.close_saves, WAIT)
        mcast = src.get_MCast_CFG()
        mcast['mcast_ch_conf'] = channels(ch0=['MD4DDD'], ch1=['MD1AAA'])
        mcast['mcast_axip_list'] = {'MD4DDD': ('198.51.100.4', 10094)}
        src.set_MCast_CFG(mcast)
        self.doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['mcast'])))
        self.dst = Main_CFG()
        self.addCleanup(self.dst.close_saves, WAIT)

    def local(self):
        mcast = self.dst.get_MCast_CFG()
        mcast['mcast_ch_conf'] = channels(ch0=['MD1AAA', 'MD2BBB'])
        mcast['mcast_axip_list'] = {'MD1AAA': ('192.0.2.1', 10093), 'MD2BBB': ('192.0.2.2', 10093)}
        self.dst.set_MCast_CFG(mcast)

    def members(self):
        return {ch_id: conf['ch_members'] for ch_id, conf in self.dst.get_MCast_CFG()['mcast_ch_conf'].items()}

    def test_merge_keeps_local_members(self):
        self.local()
        T.apply_import(self.dst, self.doc, modes={'mcast': T.MODE_MERGE}, sections=['mcast'], backup=False)
        # MD1AAA stays in its local channel 0 (not moved to 1 by the file), MD2BBB is not dropped
        self.assertEqual(self.members(), {0: ['MD1AAA', 'MD2BBB', 'MD4DDD'], 1: []})

    def test_replace_takes_the_file(self):
        self.local()
        T.apply_import(self.dst, self.doc, modes={'mcast': T.MODE_REPLACE}, sections=['mcast'], backup=False)
        self.assertEqual(self.members(), {0: ['MD4DDD'], 1: ['MD1AAA']})
        # the addresses are a local field in both modes
        self.assertEqual(set(self.dst.get_MCast_CFG()['mcast_axip_list']), {'MD1AAA', 'MD2BBB'})


if __name__ == '__main__':
    unittest.main()
