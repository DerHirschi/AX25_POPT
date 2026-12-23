import random
import string

from cli.cli_main import login_pw as lp
from cli.cli_main.login_profile import login_values


def get_baycom_pw(password: str, req_pattern: str):
    # print(f"BC pw: {password}\n patt: {req_pattern}")
    req_pattern = req_pattern.replace('\r', '')
    tmp = req_pattern.split(' ')
    tmp.reverse()
    tmp_patt = []
    for el in tmp:
        if el.isdigit():
            tmp_patt.append(el)
        elif tmp_patt:
            tmp_patt = []
        if len(tmp_patt) == 5:
            break

    tmp_patt.reverse()
    res = ''
    # print(f"patt: {tmp_patt}")
    for index in tmp_patt:
        if len(password) < int(index):
            return ''
        res += password[int(index) - 1]
    # print(f"Patt: {req_pattern}")
    return res


def get_random_string(length: int):
    chars = string.ascii_lowercase + string.ascii_uppercase + string.digits
    return ''.join(random.choice(chars) for i in range(length))


class BaycomLogin(object):
    """ Login at a remote station. pw_type BAYCOM (positions, fill and fake answers as set in
        sys_pw_parm) or MD5 (answer MD5(digits + password) to '[dddddddddd]', one answer only).
        A BPQ challenge ('ALIAS:CALL} n n n n n') gets one answer '<command> <5 characters>'. """
    # Auto login: input blocks after the connect in which the prompt may come (review R17b M3)
    MAX_WAIT_BLOCKS = 3

    def __init__(self, sys_pw: str, sys_pw_parm: str, login_cmd='', pw_type=lp.PW_TYPE_BAYCOM,
                 expected_call=None, legacy_prompt=False, login_vals=None):
        # login_vals: login forms of the remote station's system profile (cli/cli_main/login_profile.login_values,
        # B6/Z2: sysop choice, else detection, else bpq): a dict, or a function giving one when the prompt
        # comes (the detection needs the first text of the station); None = profile 'bpq' as before
        self._login_vals = login_vals
        # legacy_prompt: also answer the old PoPT prompt 'Enter password chars>' (has no call); only for
        # the manual SYS login, never for the auto login (review R18 S-b).
        self._legacy_prompt = bool(legacy_prompt)
        # expected_call: the station we connected to. Then only its own prompt line with nothing but
        # the challenge is answered (no answers to other text: MD5 oracle / BayCom position leak).
        # None: old behaviour, BayCom only (MD5 is never answered without the expected call).
        self._expected_call = expected_call
        self.pw_type = lp.norm_pw_type(pw_type, lp.PW_TYPE_BAYCOM)
        if self.pw_type == lp.PW_TYPE_OFF:
            self.pw_type = lp.PW_TYPE_BAYCOM
        if login_cmd:
            login_cmd = login_cmd.replace('\r', '').replace('\n', '')
            self._sys_cmd = login_cmd + '\r'
        else:
            self._sys_cmd = ''
        # else:
        #     self._sys_cmd = 'SYS\r'
        self._sys_pw = sys_pw
        self.attempts = int(sys_pw_parm[0])
        self._length = int(sys_pw_parm[1])
        self.attempt_count = 0
        self.fail_counter = 0
        # BPQ answers a right login with 'Ok' and a wrong one with silence: after the answer the
        # caller waits for 'Ok' instead of assuming success (wait_ok)
        self.wait_ok = False
        self._hot_attempt = 1
        if not self.attempts:
            self.attempts = 1
        self._hot_attempt = random.randint(1, self.attempts)

    def start(self):
        return self._sys_cmd

    def step(self, inp: str):
        # TODO FBB can handle random fill just after real response
        # TODO Maybe own gui_classes for each SW
        if self.attempt_count == self.attempts:
            if self.wait_ok:
                self.fail_counter += 1      # BPQ: a line that is not 'Ok'
            return ''       # all attempts sent; stays silent (Baycom rule, log guide)

        if self.pw_type == lp.PW_TYPE_MD5:
            return self._step_md5(inp)

        if self._expected_call is not None and lp.is_bpq_prompt(inp, self._expected_call):
            return self._step_bpq(inp)
        if self._expected_call is not None:
            positions = lp.parse_login_prompt(inp, self._expected_call, self._legacy_prompt)['baycom']
            res = lp.baycom_expected(self._sys_pw, positions) if positions else ''
        else:
            res = get_baycom_pw(self._sys_pw, inp)
        if not res:
            # print('not res')
            self.fail_counter += 1
            return ''
        self.attempt_count += 1
        self.fail_counter = 0
        if self.attempt_count == self._hot_attempt:
            fill = ''
            end_fill = ''
            if self._length:
                fill = get_random_string(random.randint(0, self._length - 5))

            ret = fill + res
            if self._length:
                end_fill = get_random_string(self._length - len(ret))
            ret += end_fill + '\r'
        else:
            length = 5
            if self._length:
                length = self._length
            ret = get_random_string(length) + '\r'

        if self.attempt_count < self.attempts:
            return ret + self._sys_cmd
        return ret

    def _step_bpq(self, inp: str):
        """ BPQ node: one answer '<command> <5 characters>', no fill, no fake answers (BPQ takes the
            line exactly; a fake answer would only cost the one try). """
        positions = lp.parse_login_prompt(inp, self._expected_call, False)['baycom']
        res = lp.baycom_expected(self._sys_pw, positions) if positions else ''
        if not res:
            self.fail_counter += 1
            return ''
        self.fail_counter = 0
        self.attempts = 1
        self.attempt_count = 1
        self.wait_ok = True
        # command and answer form from the system profile 'bpq' (PRIO 62 SP2 b); the station's own
        # login command wins
        values = self.login_vals
        if values['answer_form'] == 'chars':
            return res + '\r'
        cmd = self._sys_cmd.strip() or values['cmd']
        return cmd + ' ' + res + '\r'

    @property
    def login_vals(self) -> dict:
        """ the login forms now; anything wrong -> profile 'bpq' (the behaviour before the profiles) """
        values = self._login_vals
        try:
            values = values() if callable(values) else values
        except Exception:
            values = None
        return dict(values) if isinstance(values, dict) else login_values()

    def _step_md5(self, inp: str):
        challenge = None
        if self._expected_call is not None:
            challenge = lp.parse_login_prompt(inp, self._expected_call, self._legacy_prompt)['md5']
        if not challenge or not self._sys_pw:
            self.fail_counter += 1
            return ''
        # One real answer, no fake answers: a wrong MD5 answer gives a mitreader nothing anyway.
        self.fail_counter = 0
        self.attempts = 1
        self.attempt_count = 1
        return lp.md5_response(challenge, self._sys_pw) + '\r'
