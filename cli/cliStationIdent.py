from cfg.constant import STATION_ID_SYSOP, STATION_ID_NODE, STATION_ID_BBS, STATION_ID_ENCODING, BBS_FEATURE_FLAGS, \
    BBS_REVERS_FWD_CMD, STATION_ID_MCAST, STATION_ID_CONV, BBS_SID_NO_FLAGS, COMP_OFFER_SW_IDS
from cfg.logger_config import logger

def split_ident(inner: str):
    """ '{...}' without the braces -> (sw-id, version, flags): flags are the last field, the version the one before,
        the name is the rest (it may hold a '-': PoPT-Conv). Fewer than three fields -> None """
    parts = inner.rsplit('-', 2)
    if len(parts) < 3 or not parts[0]:
        return None
    return parts[0], parts[1], parts[2]


def get_station_id_obj(inp_line):

    if not inp_line:
        return None
    # TODO MCast
    if inp_line.startswith('{') and inp_line.endswith('}'):
        """ ? NODE ? ?? and SYSOP Stations ??"""
        res = validate_id_str(inp_line)
        if res:
            if res[0] in STATION_ID_CONV:
                return CONVid(inp_line)
            if res[0] in STATION_ID_NODE or \
                    'NODE' in res[0].upper():
                return NODEid(inp_line)
            else:
                return SYSOPid(inp_line)
        return None
    if inp_line.startswith('[') and inp_line.endswith(']'):
        """ ? BBS ?"""
        if validate_id_str(inp_line):
            sid = BBSid(inp_line)
            if sid.e:
                return None
            return sid
        return None
    return None


def validate_id_str(inp: str):
    if inp.startswith('{'):         # station ident: the name may hold a '-' (PoPT-Conv); never fixed indices
        parts = split_ident(inp[1:-1])
        tmp = list(parts) if parts else []
    else:
        tmp = inp[1:-1].split('-')
    if len(tmp) >= 3:
        if tmp[0] in STATION_ID_SYSOP + STATION_ID_NODE + STATION_ID_BBS + STATION_ID_MCAST + STATION_ID_CONV:
            return tmp
        """
        for el in ['NODE', 'BOX', 'BBS']:
            if el in tmp[0].upper():
                print(f"Unbekannte SW-ID !! Bitte den Entwickler melden. : {inp}")
                logger.warning(f"Unbekannte SW-ID !! Bitte den Entwickler melden. : {inp}")
                return tmp
        """
        logger.warning(f"Unbekannte SW-ID !! Bitte den Entwickler melden. : {inp}")
        return tmp
    return []


class DefaultID:
    typ = ''

    def __init__(self, inp: str):
        setattr(self, 'typ', getattr(self, 'typ'))
        temp            = split_ident(inp[1:-1]) or ('', '', '')
        self.software   = temp[0]
        self.version    = temp[1]
        flags           = temp[2]
        self.id_str     = str(inp)
        # NODE & SYSOP Parameter
        self.didadit        = None
        self.comp_offer     = False     # 'C': the station takes //COMP from us (only PoPT names, comp.md 7)
        self.ansi           = False     # 'A': the station shows ANSI (only PoPT names, R82, 2.1/2.5)
        self.knows_me       = None
        self.txt_encoding   = None
        self.e              = False
        if flags:
            self.knows_me   = True
            self.didadit    = False
            if 'D' in flags:
                self.didadit = True
            if 'C' in flags and self.software in COMP_OFFER_SW_IDS:
                self.comp_offer = True
            if 'A' in flags and self.software in COMP_OFFER_SW_IDS:
                self.ansi = True
            if '?' in flags:
                self.knows_me = False
            if flags[0].isdigit():
                enc_id = int(flags[0])
                if enc_id in STATION_ID_ENCODING.keys():
                    self.txt_encoding = STATION_ID_ENCODING[enc_id]
        else:
            self.e = True
            logger.error(f"SW-ID Flag Error: {flags} > inp: {inp} > temp: {temp}")


class NODEid(DefaultID):
    typ = 'NODE'


class BBSid:
    def __init__(self, inp: str):
        # print(f"SW-ID inp:  {inp} ")
        """"""
        """[OpenBCM-1.08-6-g5b69-AB1D1FHMRW$]"""
        """[FBB    -7.0.11      -AB  1FHMRX$]"""
        self.typ = 'BBS'
        temp = inp[1:-1].split('-')
        self.software = temp[0]
        self.version  = temp[1]
        flags         = temp[-1]
        self.id_str = str(inp)
        # NODE & SYSOP Parameter
        self.didadit = None
        self.knows_me = None
        self.txt_encoding = None
        ########################
        self.e = False
        self.bbs_rev_fwd_cmd = BBS_REVERS_FWD_CMD.get(self.software, None)
        #  AB1FH  MR   X   $
        # $ABCFHILMRSTUX
        self.feat_flag = []
        if not flags and self.software in BBS_SID_NO_FLAGS:
            # e.g. [WinSTOPBox-1.05-]: a BBS without feature flags (no forward), not an error
            pass
        elif flags:
            for el in BBS_FEATURE_FLAGS:
                if el in flags:
                    self.feat_flag.append(str(el))
            if '$' not in self.feat_flag:
                self.e = True
                logger.error(f"SW-ID Flag $ Error: {flags} > inp: {inp} > temp: {temp}")
        else:
            self.e = True
            logger.error(f"SW-ID Flag Error: {flags} > inp: {inp} > temp: {temp}")

        # print(f"IF flags: {flags}")
        # print(f"IF knows_me: {self.knows_me}")


class SYSOPid(DefaultID):
    typ = 'SYSOP'


class CONVid(DefaultID):
    """ Converse server ({WinSTOPConv-..}): User-DB type CONVERS. knows_me stays None, so nothing is
        sent automatically into a converse (no //N, //QTH, //LOC, //SI). """
    typ = 'CONVERS'

    def __init__(self, inp: str):
        super().__init__(inp)
        self.knows_me = None
        self.e = False
