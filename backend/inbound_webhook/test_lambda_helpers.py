"""
lambda_function.py의 메일 정보 구성 함수 단위 테스트 (AWS 없이 로컬에서 실행)
실행: backend/inbound_webhook 폴더에서  python -m unittest -v test_lambda_helpers
"""
import json
import os
import unittest
from unittest import mock

import lambda_function as lf

GMAIL_ARC = ("i=1; mx.google.com; dkim=pass header.i=@gmail.com header.s=20230601; "
             "spf=pass (google.com: domain of a@gmail.com designates 1.2.3.4 as "
             "permitted sender) smtp.mailfrom=a@gmail.com; "
             "dmarc=pass (p=NONE sp=QUARANTINE dis=NONE) header.from=gmail.com")


def fields(from_="김교수 <Prof@Univ.ac.kr>", headers=None, **extra):
    data = {"from": from_, "subject": "제목",
            "message-headers": json.dumps(headers or [])}
    data.update(extra)
    return data


class SenderAuthTest(unittest.TestCase):
    def test_dmarc_pass_same_domain(self):
        pairs = [("ARC-Authentication-Results", GMAIL_ARC)]
        self.assertEqual(lf._check_sender_auth(pairs, "gmail.com"), (True, "dmarc"))

    def test_dmarc_pass_other_domain_is_not_trusted(self):
        pairs = [("ARC-Authentication-Results", GMAIL_ARC)]
        self.assertEqual(lf._check_sender_auth(pairs, "univ.ac.kr"), (False, "fail"))

    def test_result_from_other_server_is_ignored(self):
        fake = "evil.example; dmarc=pass header.from=univ.ac.kr"
        ok, by = lf._check_sender_auth([("Authentication-Results", fake)], "univ.ac.kr")
        self.assertFalse(ok)

    def test_forged_pass_below_gmail_fail_is_ignored(self):
        # Gmail이 위에 붙인 결과는 fail, 그 아래에 보낸 사람이 써 넣은 위조 pass
        real = "mx.google.com; dkim=none; spf=fail smtp.mailfrom=evil.com; dmarc=fail header.from=univ.ac.kr"
        forged = "mx.google.com; dmarc=pass header.from=univ.ac.kr"
        pairs = [("Authentication-Results", real), ("Authentication-Results", forged)]
        self.assertEqual(lf._check_sender_auth(pairs, "univ.ac.kr"), (False, "fail"))

    def test_no_auth_header(self):
        self.assertEqual(lf._check_sender_auth([], "univ.ac.kr"), (False, "no-header"))

    def test_dkim_pass_subdomain_sender(self):
        arc = "i=1; mx.google.com; dkim=pass header.i=@univ.ac.kr; dmarc=none"
        self.assertEqual(lf._check_sender_auth([("ARC-Authentication-Results", arc)],
                                               "cs.univ.ac.kr"), (True, "dkim"))


class RulesTest(unittest.TestCase):
    def test_vip_list_from_env(self):
        with mock.patch.dict(os.environ, {"VIP_SENDERS": " A@Gmail.com, b@x.kr "}):
            rules = lf._load_rules()
        self.assertEqual(rules["vip_senders"], {"a@gmail.com", "b@x.kr"})

    def test_config_used_when_env_empty(self):
        with mock.patch.dict(os.environ, {"VIP_SENDERS": ""}):
            rules = lf._load_rules()
        self.assertEqual(rules["vip_senders"], lf.CONFIG["vip_senders"])


class BuildMailTest(unittest.TestCase):
    def test_from_header_is_used_and_lowercased(self):
        mail, _, _ = lf._build_mail(fields(sender="fwd+caf_=x@gmail.com"))
        self.assertEqual(mail.sender, "prof@univ.ac.kr")

    def test_headers_lowercase_and_spam_score(self):
        mail, _, headers = lf._build_mail(fields(headers=[
            ["List-Unsubscribe", "<mailto:x@y.com>"], ["X-Mailgun-Sscore", "6.2"]]))
        self.assertIn("list-unsubscribe", mail.headers)
        self.assertEqual(mail.spam_score, 6.2)

    def test_html_only_body(self):
        mail, _, _ = lf._build_mail(fields(**{"body-plain": "",
                                              "body-html": "<p>과제 <b>마감</b></p>"}))
        self.assertEqual(mail.body, "과제 마감")

    def test_message_key_is_stable(self):
        h = {"message-id": "<abc@mail.gmail.com>"}
        k1 = lf._message_key(h, "a@b.com", "x")
        self.assertEqual(k1, lf._message_key(h, "c@d.com", "y"))
        self.assertEqual(len(k1), 16)


if __name__ == "__main__":
    unittest.main(verbosity=2)
