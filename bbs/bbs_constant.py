"""
+ or Y : Yes, message accepted
- or N : No, message already received
= or L : Later, already receiving this message
H : Message is accepted but will be held
R : Message is rejected
E : There is an error in the line
!offset or Aoffset : Yes, message accepted from (Offset)
"""

###########################################
# FWD Protocol
FWD_RESP_LATER          = '='
FWD_RESP_OK             = '+'
FWD_RESP_N_OK           = '-'
FWD_RESP_REJ            = 'R'
FWD_RESP_HLD            = 'H'
FWD_RESP_ERR            = 'E'
FWD_RESP_ERR_OFFSET     = '!offset'   # TODO

FWD_RESP_TAB = {
    True:  FWD_RESP_N_OK,
    False: FWD_RESP_OK,
}

FWD_LATER               = [FWD_RESP_LATER,      'L']
FWD_OK                  = [FWD_RESP_OK,         'Y']
FWD_N_OK                = [FWD_RESP_N_OK,       'N']
FWD_REJ                 = FWD_RESP_REJ
FWD_HLD                 = FWD_RESP_HLD
FWD_ERR                 = FWD_RESP_ERR
FWD_ERR_OFFSET          = [FWD_RESP_ERR_OFFSET, 'Aoffset', '']

###########################################
# MSG
CR              = b'\x0D'       # b'\r'
LF              = b'\x0A'       # b'\n'
CNTRL_Z         = b'\x1a'
SP              = b'\x20'       # b' '
TAB             = b'\x09'       # b'\t'
SOH             = 0x01  # Start of Header
STX             = 0x02  # Start of Text
EOT             = 0x04  # End of Transmission
NUL             = 0x00  # Null
EOL             = (CR + LF, CR, LF)
EOMA            = (CNTRL_Z + CR, CNTRL_Z + CR + LF)
EOMB            = (
    b'/EX' + CR,
    b'/ex' + CR,
    b'/EX' + CR + LF,
    b'/ex' + CR + LF
)
EOM             = tuple([x for x in EOMA + EOMB])
#------------------------
STAMP           = b'R:'
STAMP_BID       = b'$:'
STAMP_MSG_NUM   = b'#:'
MSG_ID          = lambda msg_num, bbs_call: f"{msg_num}_{bbs_call}"

###########################################
# Import/Export RFC-822 Header
MSG_H_TO        = (b'To:', b'To  :' )
MSG_H_FROM      = (b'From:',        )
MSG_H_SUBJ      = b'Subject:'
MSG_H_MSG_ID    = b'Message-ID:'
MSG_H_CC        = b'cc:'
MSG_H_REPLY     = b'Reply-To:'
#------------------------------------------
# Extension Keys produced by W0RLI Systems
MSG_XH_W_MSG_TYP  = b'X-msgtype:'
MSG_XH_W_BID      = b'X-BID:'
#------------------------------------------
# Extension Keys produced by JNOS Systems
MSG_XH_J_MSG_TYP  = b'X-BBS-Msg-Type:'
MSG_XH_J_HOLD     = b'X-BBS-Hold:'
MSG_XH_J_FWD_TO   = b'X-Forwarded-To:'
# ???
MSG_XH_INFO       = b'X-Info:'
#------------------------------------------


MSG_HEADER_ALL    = MSG_H_TO + MSG_H_FROM + (
    MSG_H_SUBJ,
    MSG_H_MSG_ID,
    MSG_H_CC,
    MSG_H_REPLY,
    MSG_XH_W_MSG_TYP,
    MSG_XH_W_BID,
    MSG_XH_J_MSG_TYP,
    MSG_XH_J_HOLD,
    MSG_XH_J_FWD_TO,
    MSG_XH_INFO
)
##############################################

def GET_MSG_STRUC():
    return dict(
        message_type=   'P',
        sender=         '',
        sender_bbs=     '',
        receiver=       '',
        recipient_bbs=  '',
        cc_add=         '',
        mid=            '',
        bid_mid=        '',
        message_size=   0,
        #
        msg=            b'',
        header=         b'',
        x_info=         '',
        path=           [],
        fwd_path=       [],
        msg_time=       '',
        subject=        '',
        bid=            '',
        flag=           '',
    )

#############################################################
# Auto-mail tasks (bbs_main.auto_mail_tasks) as plain config data. KOORDINATION (live log 2.127.88): a task held
# msg_conf.header = b'' from GET_MSG_STRUC(); the facade takes only plain data (core/ui_port/commands.plain), so
# bbs.cfg_apply refused EVERY save of the BBS settings once one auto-mail task existed. A stored task needs no header
# (the mail is built when it is sent: BBS.send_scheduled_mail starts from GET_MSG_STRUC()); bytes of older versions
# become text, nothing lost (errors='replace'). Here, next to GET_MSG_STRUC: a constant module, pure for the GUI.
AUTOMAIL_NOT_STORED = ('header',)        # built when the mail is sent, never kept in the task


def _plain(value):
    """ value with every bytes turned into text, else unchanged (dicts and lists copied) """
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('utf-8', 'replace')
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_plain(item) for item in value)
    return value


# R74 (KOORDINATION, log: a rubric 'TEST ' the NNTP group list could not offer): the address fields of a mail
# never keep a blank (a call, a rubric, a BBS address have none)
ADDRESS_KEYS = ('sender', 'sender_bbs', 'receiver', 'recipient_bbs', 'recipient_bbs_call')


def clean_address_fields(msg: dict) -> dict:
    """ the address fields of a mail without blanks (in place, also returned); other values unchanged """
    for key in ADDRESS_KEYS:
        if isinstance(msg.get(key), str) and ' ' in msg[key]:
            msg[key] = msg[key].replace(' ', '')
    return msg


def automail_msg_conf(msg_conf=None) -> dict:
    """ the msg_conf of a task: a copy without bytes and without the header; a missing one -> a new one """
    if not isinstance(msg_conf, dict):
        msg_conf = GET_MSG_STRUC()
        msg_conf['msg'] = ''
    out = _plain(msg_conf)
    for key in AUTOMAIL_NOT_STORED:
        out.pop(key, None)
    for key in ADDRESS_KEYS:            # R74: 'TEST @ DEU' was saved as 'TEST ' / ' DEU' (an old task too)
        if isinstance(out.get(key), str):
            out[key] = out[key].replace(' ', '').upper()
    return out


def automail_task(task):
    """ a task as plain data (a copy); anything but a dict stays as it is (the config check reports it) """
    if not isinstance(task, dict):
        return task
    out = _plain(task)
    if 'msg_conf' in task:
        out['msg_conf'] = automail_msg_conf(task.get('msg_conf'))
    return out


def automail_tasks(tasks) -> tuple:
    """ (list of plain tasks, changed) - changed: a task held bytes or a header """
    if not isinstance(tasks, (list, tuple)):
        return tasks, False
    out = [automail_task(task) for task in tasks]
    return out, out != list(tasks)          # b'' != '': a bytes value or a dropped header counts


#############################################################
# TODO Internal Message Flags (in DB)
"""
flags MSG OUT TAB & FWD Q TAB:
F  = Forward (Set to FWD but not FWD Yet)
E  = Entwurf/Draft (Default)
S= = Send (BBS is already receiving MSG fm other BBS) Try again on next connect.
S+ = Send (delivered to BBS)
S- = Send (BBS already has msg)
H  = Send (Message is accepted but will be held)
R  = Reject (Message is rejected)
EE = There is an error in the line
EO = OFFSET Error not implemented yet TODO
EL = Given up: '=' / no answer too long (R83), 'Offer again' by hand
DL = Deleted MSG

flags MSG IN TAB :
IN  = Default (New Incoming)
$   = New Incoming - Markt for Forward Check
H  = New Incoming - Set Hold
DL  = Deleted MSG

flags in FWD Q Tab
SW  = (BBS is already receiving MSG fm other BBS) Try again on next connect. Still connected
S=  = Send (BBS is already receiving MSG fm other BBS) Try again on next connect.
"""


# R62 BBS-146: forward modes and SF password types for bbs_cfg_check and the settings GUI (S2: constants only);
# bbs_fwd_w0rli and bbs_fwd_pw keep the old names (the same objects)
MODE_AUTO = 'AUTO'
MODE_FBB = 'FBB'
MODE_W0RLI = 'W0RLI'
FWD_MODES = (MODE_AUTO, MODE_FBB, MODE_W0RLI)
SF_PW_TYPES = ('OFF', 'BAYCOM', 'MD5')      # cli/cli_main/login_pw PW_TYPE_OFF, PW_TYPE_BAYCOM, PW_TYPE_MD5
