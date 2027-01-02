from cfg.constant import LANG_IND, STATION_ID_ENCODING
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase
from fnc.ansi_strip import ANSI_SESSION_KEY, conn_shows_ansi
from fnc.str_fnc import find_decoding

# command ANSI (R83-2 D5): argument -> user DB 'ansi' (UserDB/userdb_fields.ANSI_MODES)
ANSI_PROBE_ON, ANSI_PROBE_OFF = '\x1b[1;32m', '\x1b[0m'      # the probe after ANSI ON: green, bold
ANSI_ARGS = {'ON': 'yes', 'OFF': 'no', 'AUTO': 'auto'}
_ANSI_WORDS = {'yes': 'cli_ansi_on', 'no': 'cli_ansi_off', 'auto': 'cli_ansi_auto'}


class CliCmdCliCFG(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py)
    CLI_CMDS = (
        CliCmd('OP',      2, 'cmd_op',     short_key='cmd_op', area='cli'),
        CliCmd('LANG',    4, 'cmd_lang',   short_key='cli_change_language', area='cli'),
        CliCmd('UMLAUT',  2, 'cmd_umlaut', short_key='auto_text_encoding', area='cli'),
        CliCmd('ENCODER', 3, 'cmd_enc',    short_key='cli_text_encoding_cmd_help', area='cli'),
        CliCmd('ANSI',    4, 'cmd_ansi',   short_key='cli_ansi_cmd', area='cli'),     # R83-2 D5, like LANG
    )

    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)


    # ==== Paging (OP)
    def cmd_op(self):
        if not self._parameter:
            self._cliMain.set_cli_sidestop(0)
            return self._getTabStr_CLI('box_cmd_op1')
        try:
            self._cliMain.set_cli_sidestop(int(self._parameter[0]))
        except ValueError:
            return self._getTabStr_CLI('box_cmd_op2')
        return self._getTabStr_CLI('box_cmd_op3').format(self._cliMain.cli_sidestop)

    # ==== CLI Language (LANG)
    def cmd_lang(self):
        if not self._parameter:
            return (f'\r # {self._getTabStr_CLI("cli_no_lang_param")}'
                    f'\r # {" ".join(list(LANG_IND.keys()))}\r\r')
        self._decode_param()
        if self._parameter[0].upper() in LANG_IND.keys():
            self._cliMain.set_cli_lang(int(LANG_IND.get(self._parameter[0].upper(), 1)))
            return f'\r # {self._getTabStr_CLI("cli_lang_set")}\r'
        return (f'\r # {self._getTabStr_CLI("cli_no_lang_param")}'
                f'\r # {" ".join(list(LANG_IND.keys()))}\r\r')

    # ==== ANSI colours to the user (ANSI), R83-2 D5: ON / OFF / AUTO (= the own station's switch 'send ANSI')
    def cmd_ansi(self):
        self._decode_param()
        if self._parameter:
            mode = ANSI_ARGS.get(str(self._parameter[0]).strip().upper())
            if mode is None:
                return f'\r # {self._getTabStr_CLI("cli_ansi_cmd")}\r'
            if mode == 'yes':
                # R83-2 D5 (user 02.01., KOORDINATION>CORE-379/380): only for a try - the probe in colour, the hint
                # and the question without ANSI; the next input decides (cliMain.ansi_probe_line)
                self._cliMain.start_ansi_probe()
                return (f'\r # {ANSI_PROBE_ON}{self._getTabStr_CLI("cli_ansi_probe")}{ANSI_PROBE_OFF}'
                        f'\r # {self._getTabStr_CLI("cli_ansi_hint")}'
                        f'\r # {self._getTabStr_CLI("cli_ansi_question")}\r')
            self._cliMain.set_cli_ansi(mode)
        mode = self._cliMain.cli_ansi
        now = 'yes' if conn_shows_ansi(self._connection) else 'no'
        line = self._getTabStr_CLI('cli_ansi_state').format(
            self._getTabStr_CLI(_ANSI_WORDS.get(mode, 'cli_ansi_auto')), self._getTabStr_CLI(_ANSI_WORDS[now]))
        if self._connection.__dict__.get(ANSI_SESSION_KEY) is not None:     # a guest / no entry: not stored
            line += f' ({self._getTabStr_CLI("cli_ansi_session")})'
        return f'\r # {line}\r # {self._getTabStr_CLI("cli_ansi_cmd")}\r'

    # ==== Umlaute / Encoder Erkennung (UM)
    def cmd_umlaut(self):
        # print(self.parameter)
        if not self._parameter:
            return f"\r{self._getTabStr_CLI('cli_text_encoding_no_param')}: {self._cliMain.cli_encoding[0]}\r"
        res = find_decoding(self._parameter[0].replace(b'\r', b''))
        if not res:
            return f"\r{self._getTabStr_CLI('cli_text_encoding_error_not_found')}\r"
        self._cliMain.set_cli_encoding((res, self._cliMain.cli_encoding[1]))
        if self._user_db_ent and not self._cliMain.call_unproven():   # U3: guest: session only
            self._user_db_ent.Encoding = str(res)
            self._user_db_ent.encoding_src = 'manual'      # GCV-55: a hand value stays
        return f"\r{self._getTabStr_CLI('cli_text_encoding_set')} {res}\r"

    # ==== Encoder Erkennung (ENCODER)
    def cmd_enc(self):
        self._decode_param()
        if not self._parameter:
            ret_str = ("\r"
                       f" # {self._getTabStr_CLI('cli_text_encoding_cmd_help')}\r"
                       f" # {self._getTabStr_CLI('cli_text_encoding_current')}: {self._cliMain.cli_encoding[0]}\r"
                        " #\r")

            for k, enc_val in STATION_ID_ENCODING.items():
                if enc_val == self._cliMain.cli_encoding[0]:
                    fill_char = '=>'
                else:
                    fill_char = '= '
                ret_str += f" # {str(k).ljust(2)} {fill_char} {enc_val}\r"
            return ret_str
        try:
            enc_id = int(str(self._parameter[0]).strip())
        except ValueError:
            return self._getTabStr_CLI('box_parameter_error') + '\r'

        encoder_val = STATION_ID_ENCODING.get(enc_id, "")
        if not encoder_val:
            return self._getTabStr_CLI('box_parameter_error') + '\r'

        self._cliMain.set_cli_encoding((encoder_val, self._cliMain.cli_encoding[1]))
        if self._user_db_ent and not self._cliMain.call_unproven():   # U3: guest: session only
            self._user_db_ent.Encoding = str(encoder_val)
            self._user_db_ent.encoding_src = 'manual'      # GCV-55: a hand value stays
        return f"\r{self._getTabStr_CLI('cli_text_encoding_set')} {encoder_val}\r"

