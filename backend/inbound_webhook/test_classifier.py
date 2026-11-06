"""
classifier.py 단위 테스트 (AWS 없이 로컬에서 실행)
실행: backend/inbound_webhook 폴더에서  python -m unittest -v test_classifier
"""
import unittest

from classifier import IGNORE, IMPORTANT, NORMAL, URGENT, Mail, classify

PROF = "prof@univ.ac.kr"


def mail(sender="someone@example.com", subject="", body="", headers=None,
         spam_score=0.0, auth_ok=True):
    return Mail(sender=sender, subject=subject, body=body,
                headers=headers or {}, spam_score=spam_score, auth_ok=auth_ok)


class ClassifierTest(unittest.TestCase):
    # ---- 보고서의 10개 케이스 (기대값은 2단계 등급 체계로 갱신) ----
    def test_01_ad_subject(self):
        self.assertEqual(classify(mail(subject="(광고) 할인 행사")).level, IGNORE)

    def test_02_unsubscribe_header(self):
        r = classify(mail(headers={"list-unsubscribe": "<mailto:x@example.com>"}))
        self.assertEqual(r.level, IGNORE)

    def test_03_noreply_sender(self):
        self.assertEqual(classify(mail(sender="noreply@shop.com")).level, IGNORE)

    def test_04_spam_score(self):
        self.assertEqual(classify(mail(spam_score=7.5)).level, IGNORE)

    def test_05_vip_with_subject_keyword(self):
        r = classify(mail(sender=PROF, subject="과제 마감 안내"))
        self.assertEqual((r.level, r.reason), (URGENT, ["VIP 발신자", "제목:마감"]))

    def test_06_vip_skips_ad_filter(self):
        r = classify(mail(sender=PROF, headers={"list-unsubscribe": "<x>"}))
        self.assertEqual(r.level, URGENT)

    def test_07_vip_domain_body_keyword_without_ai(self):
        r = classify(mail(sender="ta@univ.ac.kr", body="필수 제출입니다"))
        self.assertEqual((r.level, r.score), (IMPORTANT, 4))

    def test_08_spoofed_vip(self):
        r = classify(mail(sender=PROF, subject="안녕하세요", auth_ok=False))
        self.assertEqual(r.level, NORMAL)

    def test_09_no_rule(self):
        self.assertEqual(classify(mail(subject="점심 메뉴")).level, NORMAL)

    def test_10_subject_keyword_only_without_ai(self):
        r = classify(mail(subject="회의 마감 시간 안내"))
        self.assertEqual((r.level, r.score), (IMPORTANT, 3))

    # ---- 2단계에서 추가한 케이스 ----
    def test_11_ai_decides_in_middle_band(self):
        r = classify(mail(subject="마감 안내"), ask_ai=lambda m: URGENT)
        self.assertEqual(r.level, URGENT)
        self.assertIn("AI 판정", r.reason)

    def test_12_ai_exception_falls_back_to_important(self):
        def broken(m):
            raise TimeoutError
        r = classify(mail(subject="마감 안내"), ask_ai=broken)
        self.assertEqual(r.level, IMPORTANT)
        self.assertIn("AI 실패, 규칙 기본값", r.reason)

    def test_13_ai_unknown_label_falls_back(self):
        r = classify(mail(subject="마감 안내"), ask_ai=lambda m: "very urgent!!")
        self.assertEqual(r.level, IMPORTANT)

    def test_14_ai_not_called_outside_middle_band(self):
        calls = []
        classify(mail(subject="점심 메뉴"), ask_ai=lambda m: calls.append(1))
        classify(mail(sender=PROF, subject="마감"), ask_ai=lambda m: calls.append(1))
        self.assertEqual(calls, [])

    def test_15_negative_phrase(self):
        r = classify(mail(subject="자료 공유 (회신 불필요)"))
        self.assertEqual(r.level, NORMAL)

    def test_16_body_keyword_cap(self):
        r = classify(mail(body="긴급 마감 필수 회신 deadline"))
        self.assertEqual((r.level, r.score), (IMPORTANT, 2))

    def test_17_vip_subdomain(self):
        r = classify(mail(sender="office@cs.univ.ac.kr", subject="안내"))
        self.assertEqual(r.reason[0], "VIP 도메인")

    def test_18_english_keyword_case(self):
        r = classify(mail(subject="URGENT: server down"))
        self.assertIn("제목:urgent", r.reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
