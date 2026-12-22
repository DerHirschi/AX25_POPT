"""
Character sets of the station ID flags 1 and 2 (WinSTOP), as real Python codecs.

    'ASCII-AE'  flag 1: ASCII, umlauts written out (ä -> ae, ß -> ss ...)
    'C64'       flag 2: for now the same as ASCII-AE. The exact C64 replacement table of WinSTOP
                is not known well enough (incomplete in its help, PETSCII also swaps the case);
                it follows after a recording with a real station (coordinator decision).

Registered when this module is imported (cfg/constant.py does it), so every place that encodes
or decodes with the User-DB field 'Encoding' (CLI, terminal, link holder, QSO window) works
without changes. Receiving is plain ASCII. Must not import cfg.constant (it imports this).
"""
import codecs

ASCII_AE = 'ASCII-AE'
C64 = 'C64'

TRANSLIT = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss',
            'é': 'e', 'è': 'e', 'ê': 'e', 'á': 'a', 'à': 'a', 'â': 'a', 'ó': 'o', 'ò': 'o',
            'ô': 'o', 'ú': 'u', 'ù': 'u', 'û': 'u', 'í': 'i', 'ì': 'i', 'ñ': 'n', 'ç': 'c',
            'É': 'E', 'È': 'E', 'Á': 'A', 'À': 'A', 'Ó': 'O', 'Ú': 'U', 'Ñ': 'N', 'Ç': 'C',
            '–': '-', '—': '-', '„': '"', '“': '"', '”': '"', '‚': "'", '‘': "'", '’': "'",
            '…': '...', '°': 'o', '§': 'S', '€': 'EUR', ' ': ' '}

_TABLE = str.maketrans(TRANSLIT)


def ae_encode(text: str, errors: str = 'strict'):
    """ Umlauts written out, then ASCII ('ignore' drops what is still left, like before) """
    data = str(text).translate(_TABLE).encode('ascii', errors)
    return data, len(text)


def ascii_decode(data, errors: str = 'strict'):
    return bytes(data).decode('ascii', errors), len(data)


class _IncEncoder(codecs.IncrementalEncoder):
    def encode(self, text, final=False):
        return ae_encode(text, self.errors)[0]


class _IncDecoder(codecs.IncrementalDecoder):
    def decode(self, data, final=False):
        return ascii_decode(data, self.errors)[0]


class _StreamWriter(codecs.StreamWriter):
    def encode(self, text, errors='strict'):
        return ae_encode(text, errors)


class _StreamReader(codecs.StreamReader):
    def decode(self, data, errors='strict'):
        return ascii_decode(data, errors)


def _codec_info(name: str):
    return codecs.CodecInfo(name=name, encode=ae_encode, decode=ascii_decode,
                            incrementalencoder=_IncEncoder, incrementaldecoder=_IncDecoder,
                            streamwriter=_StreamWriter, streamreader=_StreamReader)


def _norm(name: str) -> str:
    return str(name).lower().replace('-', '_').replace(' ', '_')


_CODECS = {_norm(ASCII_AE): ASCII_AE, _norm(C64): C64}


def _search(name):
    real = _CODECS.get(_norm(name))
    return _codec_info(real) if real else None


def register():
    """ Once per process; a second import (module reload in tests) registers nothing new """
    try:
        codecs.lookup(ASCII_AE)
        return                          # known already (also after a reload of this module)
    except LookupError:
        codecs.register(_search)


register()
