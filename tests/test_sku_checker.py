"""sku_checker 단위 테스트.

실행: python3 -m unittest discover -s tests -v
"""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sku_checker  # noqa: E402  (저장소 루트의 검수 스크립트)


def write(tmp: str, name: str, text: str, encoding: str = "utf-8") -> str:
    path = Path(tmp) / name
    path.write_text(text, encoding=encoding)
    return str(path)


CLEAN_PRODUCTS = "상품코드,상품명,판매가,할인가,재고수량\nSKU-1,정상 상품,12000,11000,10\nSKU-2,두번째 상품,8000,,3\n"
CLEAN_OPTIONS = "상품코드,옵션1,옵션가,옵션재고\nSKU-1,블랙,0,10\nSKU-1,화이트,1000,5\nSKU-2,기본,0,3\n"


class AnalyzeTests(unittest.TestCase):
    def analyze(self, products_text, options_text, products_encoding="utf-8", options_encoding="utf-8"):
        tmp = tempfile.mkdtemp()
        p = write(tmp, "p.csv", products_text, products_encoding) if products_text is not None else None
        o = write(tmp, "o.csv", options_text, options_encoding) if options_text is not None else None
        return sku_checker.analyze(p, o)

    def findings(self, result, check=None, severity=None):
        return [f for f in result["findings"]
                if (check is None or f["check"] == check) and (severity is None or f["severity"] == severity)]

    def test_clean_files_pass(self):
        result = self.analyze(CLEAN_PRODUCTS, CLEAN_OPTIONS)
        self.assertEqual(result["status"], "통과")
        self.assertEqual(self.findings(result, severity="critical"), [])
        self.assertEqual(self.findings(result, severity="warning"), [])
        self.assertEqual(result["summary"]["rows"], 5)

    def test_duplicate_sku(self):
        text = "상품코드,상품명,판매가\nSKU-1,상품,1000\nSKU-1,다른 상품,2000\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n")
        dup = self.findings(result, "SKU-02")
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0]["row"], 3)
        self.assertEqual(dup[0]["severity"], "critical")

    def test_discount_higher_than_price(self):
        text = "상품코드,상품명,판매가,할인가\nSKU-1,상품,10000,12000\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n")
        self.assertEqual(len(self.findings(result, "NUM-02", "critical")), 1)

    def test_zero_and_negative_numbers(self):
        text = "상품코드,상품명,판매가,재고수량\nSKU-1,상품,0,5\nSKU-2,상품,1000,-1\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\nSKU-2,기본\n")
        self.assertEqual(len(self.findings(result, "NUM-03", "critical")), 2)

    def test_orphan_option(self):
        result = self.analyze(CLEAN_PRODUCTS, CLEAN_OPTIONS + "SKU-9,기본,0,1\n")
        orphan = self.findings(result, "OPT-01")
        self.assertEqual(len(orphan), 1)
        self.assertEqual(orphan[0]["sku"], "SKU-9")

    def test_duplicate_option_combination(self):
        options = CLEAN_OPTIONS + "SKU-1,블랙,0,10\n"
        result = self.analyze(CLEAN_PRODUCTS, options)
        self.assertEqual(len(self.findings(result, "OPT-03", "critical")), 1)

    def test_option_combination_case_and_space_insensitive(self):
        options = CLEAN_OPTIONS + 'SKU-1," 화이트",1000,5\n'
        result = self.analyze(CLEAN_PRODUCTS, options)
        self.assertEqual(len(self.findings(result, "OPT-03", "critical")), 1)

    def test_comma_numbers_are_not_critical(self):
        text = "상품코드,상품명,판매가\nSKU-1,상품,\"12,900\"\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n")
        self.assertEqual(self.findings(result, "NUM-01", "critical"), [])
        self.assertEqual(len(self.findings(result, "TXT-01", "info")), 1)

    def test_fullwidth_digits_flagged(self):
        text = "상품코드,상품명,판매가\nSKU-1,상품,１２９００\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n")
        self.assertEqual(len(self.findings(result, "TXT-01", "warning")), 1)

    def test_missing_required_column(self):
        text = "코드,이름,가격\nSKU-1,상품,1000\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n")
        self.assertEqual(len(self.findings(result, "HDR-01", "critical")), 1)

    def test_bom_detected(self):
        text = "상품코드,상품명,판매가\nSKU-1,상품,1000\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n", products_encoding="utf-8-sig")
        enc = self.findings(result, "ENC-01")
        self.assertTrue(any("BOM" in f["message"] for f in enc))

    def test_cp949_detected(self):
        text = "상품코드,상품명,판매가\nSKU-1,한글 상품,1000\n"
        result = self.analyze(text, "상품코드,옵션1\nSKU-1,기본\n", products_encoding="cp949")
        enc = self.findings(result, "ENC-01")
        self.assertTrue(any("CP949" in f["message"] for f in enc))

    def test_row_limit_warning(self):
        rows = "".join("SKU-%d,상품,1000\n" % i for i in range(3))
        options = "".join("SKU-%d,기본,0,1\n" % i for i in range(3))
        result = sku_checker.analyze(
            write(tempfile.mkdtemp(), "p.csv", "상품코드,상품명,판매가\n" + rows),
            write(tempfile.mkdtemp(), "o.csv", "상품코드,옵션1,옵션가,옵션재고\n" + options),
            max_rows=4,
        )
        self.assertEqual(len(self.findings(result, "ROW-02", "warning")), 1)

    def test_products_only_runs(self):
        result = self.analyze(CLEAN_PRODUCTS, None)
        self.assertTrue(self.findings(result, "RUN-01"))

    def test_column_mapping_override(self):
        text = "item_code,item_name,item_price\nA-1,상품,1000\n"
        tmp = tempfile.mkdtemp()
        p = write(tmp, "p.csv", text)
        o = write(tmp, "o.csv", "item_code,opt1\nA-1,기본\n")
        result = sku_checker.analyze(
            p, o,
            maps={"products": {"sku": "item_code", "name": "item_name", "price": "item_price"},
                  "options": {"sku": "item_code", "option1": "opt1"}},
        )
        self.assertEqual(self.findings(result, "HDR-01"), [])
        self.assertEqual(result["status"], "통과")

    def test_selftest_passes(self):
        self.assertEqual(sku_checker.selftest(), 0)


class CliTests(unittest.TestCase):
    def test_cli_writes_html_and_json(self):
        tmp = Path(tempfile.mkdtemp())
        p = write(str(tmp), "p.csv", CLEAN_PRODUCTS)
        o = write(str(tmp), "o.csv", CLEAN_OPTIONS)
        html_path = tmp / "out" / "report.html"
        json_path = tmp / "out" / "report.json"
        code = sku_checker.main([
            "--products", p, "--options", o,
            "--out", str(html_path), "--json", str(json_path),
        ])
        self.assertEqual(code, 0)
        self.assertIn("SKU·옵션 CSV 검수 리포트", html_path.read_text(encoding="utf-8"))
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "통과")
        self.assertEqual(data["tool"], "sku_checker")

    def test_cli_fail_on_critical(self):
        tmp = Path(tempfile.mkdtemp())
        p = write(str(tmp), "p.csv", "상품코드,상품명,판매가\nSKU-1,상품,0\n")
        o = write(str(tmp), "o.csv", "상품코드,옵션1\nSKU-1,기본\n")
        code = sku_checker.main(["--products", p, "--options", o, "--out", ""])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
