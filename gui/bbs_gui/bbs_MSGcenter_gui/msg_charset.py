"""
The charset choice of the MSG center lives in bbs/bbs_msg_charset.py since R82 (the core's mail server uses it,
B34 T1); this module re-exports it for the GUI imports.
"""
import bbs.bbs_msg_charset as _mc

ENC_AUTO = _mc.ENC_AUTO
OUT_DEFAULT = _mc.OUT_DEFAULT
enc_choices = _mc.enc_choices
decode_body = _mc.decode_body
out_encoding = _mc.out_encoding
