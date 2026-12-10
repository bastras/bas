#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sku_checker.py — 쇼핑몰 상품·옵션 CSV 업로드 전 검수기

상품 CSV 1개와 옵션 CSV 1개를 받아, 업로드 전에 걸리는 오류를 찾아
콘솔 요약 + HTML 리포트 + JSON으로 정리합니다.
파이썬 3.8 이상 표준 라이브러리만 사용합니다(외부 패키지 없음).

사용 예:
    python3 sku_checker.py --products products.csv --options options.csv --out report.html
    python3 sku_checker.py --products p.csv --options o.csv --out r.html --json r.json
    python3 sku_checker.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import tempfile
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path

TOOL = "sku_checker"
VERSION = "1.0.0"
DEFAULT_MAX_ROWS = 200

SEV_ORDER = {"critical": 0, "warning": 1, "info": 2}
SEV_KO = {"critical": "심각", "warning": "경고", "info": "참고"}
SEV_COLOR = {"critical": "#b42318", "warning": "#b54708", "info": "#175cd3"}
SEV_BG = {"critical": "#fef3f2", "warning": "#fffaeb", "info": "#eff8ff"}

# 검사 항목 정의: (ID, 항목, 기본 심각도, 설명)
CHECKS = [
    ("HDR-01", "필수 컬럼 존재", "critical", "필수 컬럼이 없으면 검수나 업로드 자체가 불가능합니다."),
    ("HDR-02", "헤더 이상", "warning", "헤더 이름 중복, 앞뒤 공백, 빈 헤더를 확인합니다."),
    ("ENC-01", "인코딩", "warning", "BOM, CP949(EUC-KR), 깨진 문자를 확인합니다."),
    ("ROW-01", "빈 파일·행 수", "critical", "데이터 행이 없는 파일을 찾습니다."),
    ("ROW-02", "행 수 기준 초과", "warning", "상품+옵션 합계가 기준 행 수를 넘는지 확인합니다."),
    ("SKU-01", "SKU 누락", "critical", "SKU(상품코드)가 비어 있는 행을 찾습니다."),
    ("SKU-02", "SKU 중복", "critical", "같은 SKU가 두 번 이상 나오면 한쪽이 덮어써집니다."),
    ("SKU-03", "SKU 형식", "warning", "내부 공백, URL에서 깨지는 특수문자, 과도한 길이를 확인합니다."),
    ("TXT-01", "문자 정리", "warning", "앞뒤 공백, 전각 문자, 보이지 않는 문자, 줄바꿈을 확인합니다."),
    ("NAME-01", "상품명 누락·중복", "warning", "상품명이 비었거나 같은 이름이 반복되는지 확인합니다."),
    ("NUM-01", "숫자 형식 오류", "critical", "판매가·할인가·재고가 숫자로 읽히지 않는 행을 찾습니다."),
    ("NUM-02", "할인가 > 판매가", "critical", "할인가가 판매가보다 큰 행을 찾습니다."),
    ("NUM-03", "가격·재고 범위", "critical", "0원 이하 가격, 음수 재고를 찾습니다."),
    ("OPT-01", "고아 옵션", "critical", "상품 CSV에 없는 SKU를 참조하는 옵션 행을 찾습니다."),
    ("OPT-02", "옵션 없는 상품", "warning", "옵션 행이 하나도 없는 상품을 찾습니다."),
    ("OPT-03", "옵션 조합 중복", "critical", "같은 SKU에서 옵션 조합이 겹치는 행을 찾습니다."),
    ("OPT-04", "옵션 값 공백", "warning", "옵션 값이 비어 있는 행을 찾습니다."),
    ("RUN-01", "검사 범위", "info", "상품·옵션 중 지정하지 않은 파일은 검사하지 않습니다."),
]
CHECK_META = {c[0]: {"name": c[1], "severity": c[2], "desc": c[3]} for c in CHECKS}

# 기본 컬럼명과 흔한 별칭. --map 또는 --config 로 바꿀 수 있습니다.
DEFAULT_MAP = {
    "products": {
        "sku": "상품코드",
        "name": "상품명",
        "price": "판매가",
        "discount_price": "할인가",
        "stock": "재고수량",
        "category": "카테고리",
    },
    "options": {
        "sku": "상품코드",
        "option1": "옵션1",
        "option2": "옵션2",
        "option3": "옵션3",
        "price_add": "옵션가",
        "stock": "옵션재고",
    },
}

ALIASES = {
    "products": {
        "sku": ["SKU", "sku", "상품SKU", "상품번호", "품번", "product_code", "product_sku", "code"],
        "name": ["상품 이름", "상품명칭", "product_name", "name", "title", "goods_name"],
        "price": ["판매가격", "정가", "price", "sale_price", "goods_price"],
        "discount_price": ["할인가격", "할인판매가", "discount_price", "discounted_price"],
        "stock": ["재고", "재고수량(개)", "stock", "stock_qty", "quantity", "qty"],
        "category": ["카테고리명", "분류", "category", "category_name"],
    },
    "options": {
        "sku": ["SKU", "sku", "상품SKU", "상품번호", "product_code", "product_sku", "code"],
        "option1": ["옵션명1", "옵션 값1", "옵션값1", "option1", "option_1", "opt1"],
        "option2": ["옵션명2", "옵션 값2", "옵션값2", "option2", "option_2", "opt2"],
        "option3": ["옵션명3", "옵션 값3", "옵션값3", "option3", "option_3", "opt3"],
        "price_add": ["옵션추가금액", "추가금액", "옵션가격", "price_add", "option_price"],
        "stock": ["옵션 재고", "재고", "재고수량", "stock", "stock_qty", "quantity", "qty"],
    },
}

REQUIRED = {
    "products": ["sku", "name", "price"],
    "options": ["sku", "option1"],
}

LABELS = {
    "products": {"sku": "상품코드", "name": "상품명", "price": "판매가", "discount_price": "할인가",
                 "stock": "재고수량", "category": "카테고리"},
    "options": {"sku": "상품코드", "option1": "옵션1", "option2": "옵션2", "option3": "옵션3",
                "price_add": "옵션가", "stock": "옵션재고"},
}

FULLWIDTH_RE = re.compile(r"[\uff01-\uff5e\u3000]")
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?$")
GROUPED_NUM_RE = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
SKU_RISKY_RE = re.compile(r"[#%&/?+=<>\"'\[\]{}|\\^`]")
SKU_SPACE_RE = re.compile(r"\s")
CURRENCY_CHARS = "원₩$"


@dataclass
class Finding:
    check: str
    severity: str
    file: str
    row: int | None
    column: str | None
    sku: str | None
    message: str
    hint: str = ""

    def to_dict(self) -> dict:
        return OrderedDict([
            ("check", self.check),
            ("check_name", CHECK_META.get(self.check, {}).get("name", "")),
            ("severity", self.severity),
            ("severity_ko", SEV_KO[self.severity]),
            ("file", self.file),
            ("row", self.row),
            ("column", self.column),
            ("sku", self.sku),
            ("message", self.message),
            ("hint", self.hint),
        ])


@dataclass
class CsvFile:
    label: str            # "products" / "options"
    filename: str
    encoding: str = ""
    bom: bool = False
    rows: list = field(default_factory=list)       # [(line_no, dict), ...]
    columns: list = field(default_factory=list)    # 실제 헤더 목록
    mapping: dict = field(default_factory=dict)    # key -> 실제 컬럼명 or None
    ok: bool = False


class Report:
    def __init__(self):
        self.findings: list[Finding] = []
        self.files: list[CsvFile] = []
        self.limits = {"max_rows": DEFAULT_MAX_ROWS}

    def add(self, check, severity, file, message, row=None, column=None, sku=None, hint=""):
        self.findings.append(Finding(check, severity, file, row, column, sku, message, hint))

    def count(self, severity):
        return sum(1 for f in self.findings if f.severity == severity)


# --------------------------------------------------------------------------
# 읽기·인코딩·헤더
# --------------------------------------------------------------------------
def decode_bytes(data: bytes):
    """(text, encoding, bom) 반환. UTF-8 우선, 실패 시 CP949."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "UTF-8 (BOM)", True
    try:
        return data.decode("utf-8"), "UTF-8", False
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp949"), "CP949(EUC-KR)", False
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace"), "알 수 없음(깨진 문자 포함)", False


def detect_delimiter(first_line: str) -> str:
    counts = {",": first_line.count(","), "\t": first_line.count("\t"), ";": first_line.count(";")}
    best = "," if counts[","] >= counts["\t"] else "\t"
    if counts[";"] > max(counts[","], counts["\t"]):
        best = ";"
    return best


def norm_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def cell(row: dict, column) -> str:
    if not column:
        return ""
    value = row.get(column)
    return "" if value is None else str(value)


def text_hygiene(raw: str) -> list:
    issues = []
    if raw != raw.strip():
        issues.append("앞뒤 공백")
    if "\n" in raw or "\r" in raw:
        issues.append("줄바꿈 포함")
    if ZERO_WIDTH_RE.search(raw):
        issues.append("보이지 않는 문자(제로폭)")
    if FULLWIDTH_RE.search(raw):
        issues.append("전각 문자")
    if "\u00a0" in raw:
        issues.append("줄바꿈 없는 공백(NBSP)")
    if "  " in raw.strip():
        issues.append("연속 공백")
    return issues


def parse_number(raw: str):
    """(Decimal 또는 None, [(severity, message, hint), ...]) 반환. 빈 값은 (None, [])."""
    issues = []
    s = raw.strip()
    if s == "":
        return None, issues
    if ZERO_WIDTH_RE.search(s):
        s = ZERO_WIDTH_RE.sub("", s)
        issues.append(("warning", "보이지 않는 문자(제로폭)가 섞여 있습니다.", "문자를 지우고 다시 입력하세요."))
    if "\u00a0" in s:
        s = s.replace("\u00a0", " ").strip()
        issues.append(("warning", "줄바꿈 없는 공백(NBSP)이 섞여 있습니다.", "일반 공백으로 바꾸세요."))
    if FULLWIDTH_RE.search(s):
        s = s.translate({c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}).replace("\u3000", " ")
        issues.append(("warning", "전각 숫자·문자가 섞여 있습니다.", "반각(일반) 문자로 바꾸세요."))
    currency = [ch for ch in s if ch in CURRENCY_CHARS]
    if currency:
        for ch in currency:
            s = s.replace(ch, "")
        s = s.strip()
        issues.append(("warning", "가격에 통화·단위 문자(%s)가 들어 있습니다." % "".join(currency),
                       "숫자만 남기세요(예: 12900)."))
    if "," in s:
        if GROUPED_NUM_RE.match(s):
            s = s.replace(",", "")
            issues.append(("info", "천 단위 쉼표가 들어 있습니다.", "대부분의 업로드 양식은 숫자만 받습니다. 쉼표를 빼세요."))
        else:
            broken = s.replace(",", "")
            if NUMERIC_RE.match(broken):
                s = broken
                issues.append(("warning", "쉼표 위치가 올바르지 않습니다(예: 1,2,3).", "쉼표를 빼고 123처럼 입력하세요."))
            else:
                return None, issues + [("critical", "숫자가 아닌 값입니다: '%s'" % raw.strip(), "숫자만 입력하세요.")]
    if not NUMERIC_RE.match(s):
        return None, issues + [("critical", "숫자가 아닌 값입니다: '%s'" % raw.strip(), "숫자만 입력하세요.")]
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None, issues + [("critical", "숫자로 읽을 수 없습니다: '%s'" % raw.strip(), "숫자만 입력하세요.")]
    return value, issues


def fmt_num(value: Decimal) -> str:
    if value is None:
        return ""
    if value == value.to_integral_value():
        return str(value.quantize(Decimal(1)))
    return format(value.normalize(), "f")


# --------------------------------------------------------------------------
# 파일 적재 + 헤더 검사
# --------------------------------------------------------------------------
def resolve_mapping(fieldnames: list, label: str, overrides: dict, report: Report, filename: str) -> dict:
    """논리 키 -> 실제 헤더 문자열(원본 그대로) 매핑을 만든다."""
    stripped = [(f or "").strip() for f in fieldnames]
    mapping = {}
    for key, default in DEFAULT_MAP[label].items():
        wanted = (overrides.get(key) or default).strip()
        candidates = [wanted] + [a for a in ALIASES[label].get(key, []) if a != wanted]
        chosen = None
        for cand in candidates:
            hits = [fieldnames[i] for i, name in enumerate(stripped) if name == cand]
            if len(hits) == 1:
                chosen = hits[0]
                break
        if chosen is not None and chosen != wanted:
            report.add("HDR-02", "info", filename,
                       "컬럼 자동 인식: '%s' → '%s'" % (chosen, LABELS[label].get(key, key)),
                       column=chosen,
                       hint="--map %s.%s=%s 로 고정할 수 있습니다." % (label, key, chosen))
        mapping[key] = chosen
    return mapping


def load_csv(path: str, label: str, overrides: dict, report: Report) -> CsvFile | None:
    display = Path(path).name
    info = CsvFile(label=label, filename=display)
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        report.add("HDR-01", "critical", display, "파일을 열 수 없습니다: %s" % exc,
                   hint="경로와 파일 이름을 확인하세요.")
        return None
    text, encoding, bom = decode_bytes(data)
    info.encoding, info.bom = encoding, bom
    if bom:
        report.add("ENC-01", "info", display, "UTF-8 BOM이 포함되어 있습니다.",
                   hint="대부분의 쇼핑몰 양식은 BOM 없는 UTF-8을 권장합니다. 엑셀에서 'CSV UTF-8(쉼표로 분리)'로 저장하면 BOM이 붙습니다.")
    if encoding.startswith("CP949"):
        report.add("ENC-01", "warning", display, "UTF-8이 아니라 CP949(EUC-KR)로 저장되어 있습니다.",
                   hint="한글 상품명이 깨질 수 있습니다. UTF-8로 다시 저장하세요.")
    if "알 수 없음" in encoding:
        report.add("ENC-01", "critical", display, "문자 인코딩을 알아낼 수 없어 글자가 깨졌습니다.",
                   hint="원본을 UTF-8로 저장한 뒤 다시 검수하세요.")
    if "\u00c3" in text and ("\u00e2\u0080" in text or "\u00ec" in text):
        report.add("ENC-01", "warning", display, "UTF-8 파일을 다른 인코딩으로 잘못 읽은 흔적(깨진 문자)이 있습니다.",
                   hint="엑셀에서 열 때 'UTF-8'을 지정하거나 UTF-8로 다시 저장하세요.")
    crlf = text.count("\r\n")
    lone_lf = text.count("\n") - crlf
    if crlf and lone_lf:
        report.add("ENC-01", "info", display, "줄바꿈 문자가 섞여 있습니다(CRLF %d, LF %d)." % (crlf, lone_lf),
                   hint="한 가지 줄바꿈으로 통일하면 diff·재업로드가 안전합니다.")

    first_line = text.split("\n", 1)[0]
    delimiter = detect_delimiter(first_line)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    raw_fields = reader.fieldnames or []
    if not raw_fields or all(not (f or "").strip() for f in raw_fields):
        report.add("ROW-01", "critical", display, "헤더(첫 줄)가 없습니다.",
                   hint="첫 줄에 컬럼명이 있어야 합니다.")
        return info

    fields = [(f or "") for f in raw_fields]
    usable = [f.strip() for f in fields]
    info.columns = usable

    dup_headers = [h for h, n in Counter(usable).items() if n > 1 and h]
    if dup_headers:
        report.add("HDR-02", "warning", display, "헤더 이름이 중복됩니다: %s" % ", ".join(dup_headers),
                   hint="뒤쪽 동일 이름 컬럼은 무시되거나 값이 겹칠 수 있습니다.")
    blank_headers = sum(1 for h in usable if h == "")
    if blank_headers:
        report.add("HDR-02", "warning", display, "이름 없는 헤더가 %d개 있습니다." % blank_headers,
                   hint="빈 컬럼은 지우고 저장하세요.")
    spaced = [f for f in fields if f != f.strip() and f.strip()]
    if spaced:
        report.add("HDR-02", "warning", display, "헤더에 앞뒤 공백이 있습니다: %s" % ", ".join(repr(f) for f in spaced),
                   hint="헤더 이름의 공백을 지우세요.")
    # DictReader는 원래 헤더를 키로 쓰므로, 공백 있는 헤더도 그대로 접근한다.
    for row in reader:
        line_no = reader.line_num
        if all((v or "").strip() == "" for v in row.values() if isinstance(v, str)):
            continue
        info.rows.append((line_no, row))

    info.mapping = resolve_mapping(fields, label, overrides, report, display)

    missing = [LABELS[label][k] for k in REQUIRED[label] if not info.mapping.get(k)]
    if missing:
        report.add("HDR-01", "critical", display, "필수 컬럼이 없습니다: %s" % ", ".join(missing),
                   hint="컬럼명을 확인하거나 --map %s.%s=실제컬럼명 으로 지정하세요." % (label, REQUIRED[label][0]))
    if not info.rows:
        report.add("ROW-01", "critical", display, "데이터 행이 없습니다.",
                   hint="헤더 아래에 상품·옵션 행이 있어야 합니다.")
    info.ok = not missing and bool(info.rows)
    return info


# --------------------------------------------------------------------------
# 상품 검사
# --------------------------------------------------------------------------
def check_products(prod: CsvFile, report: Report, sku_index: dict):
    m = prod.mapping
    f = prod.filename
    seen_sku = {}
    seen_name = {}
    seen_name_collisions = set()

    for line_no, row in prod.rows:
        raw_sku = cell(row, m.get("sku"))
        sku = raw_sku.strip()
        if m.get("sku") and not raw_sku.strip():
            report.add("SKU-01", "critical", f, "상품코드(SKU)가 비어 있습니다.", row=line_no,
                       column=m.get("sku"), hint="모든 상품에 고유 SKU를 넣어야 합니다.")
        elif m.get("sku"):
            for issue in text_hygiene(raw_sku):
                report.add("TXT-01", "warning", f, "상품코드 정리 필요 — %s: %r" % (issue, raw_sku),
                           row=line_no, column=m.get("sku"), sku=sku,
                           hint="TRIM·정규화 후 저장하세요.")
            if sku:
                fmt_issues = []
                if SKU_SPACE_RE.search(sku):
                    fmt_issues.append("내부 공백")
                if SKU_RISKY_RE.search(sku):
                    fmt_issues.append("URL에서 깨질 수 있는 특수문자(%s)" % "".join(sorted(set(SKU_RISKY_RE.findall(sku)))))
                if len(sku) > 40:
                    fmt_issues.append("40자 초과(%d자)" % len(sku))
                if fmt_issues:
                    report.add("SKU-03", "warning", f, "상품코드 형식 확인: %s — '%s'" % (", ".join(fmt_issues), sku),
                               row=line_no, column=m.get("sku"), sku=sku,
                               hint="영문·숫자·하이픈(-)·언더바(_) 조합을 권장합니다.")

        raw_name = cell(row, m.get("name"))
        if m.get("name"):
            if not raw_name.strip():
                report.add("NAME-01", "critical", f, "상품명이 비어 있습니다.", row=line_no,
                           column=m.get("name"), sku=sku, hint="업로드 시 상품명은 필수입니다.")
            else:
                for issue in text_hygiene(raw_name):
                    report.add("TXT-01", "warning", f, "상품명 정리 필요 — %s." % issue, row=line_no,
                               column=m.get("name"), sku=sku, hint="앞뒤 공백과 전각 문자를 정리하세요.")

        check_price_fields(prod, row, line_no, sku, report, f, m)

        if sku:
            key = norm_text(raw_sku)
            if key in seen_sku:
                first_line, first_raw = seen_sku[key]
                note = "" if first_raw.strip() == sku else " (대소문자·공백만 다른 중복)"
                report.add("SKU-02", "critical", f,
                           "상품코드 중복: '%s' — %d행과 같습니다%s." % (sku, first_line, note),
                           row=line_no, column=m.get("sku"), sku=sku,
                           hint="중복 SKU는 업로드 시 한 상품이 덮어써지거나 거부됩니다.")
            else:
                seen_sku[key] = (line_no, raw_sku)
                sku_index[key] = (line_no, sku)

        if raw_name.strip():
            nkey = norm_text(raw_name)
            if nkey in seen_name:
                first_line = seen_name[nkey]
                if (nkey, first_line) not in seen_name_collisions:
                    seen_name_collisions.add((nkey, first_line))
                    report.add("NAME-01", "warning", f,
                               "상품명 중복: '%s' — %d행과 같습니다." % (raw_name.strip(), first_line),
                               row=line_no, column=m.get("name"), sku=sku,
                               hint="옵션만 다른 상품이라면 상품명에 구분을 넣거나 옵션으로 합치세요.")
            else:
                seen_name[nkey] = line_no


def check_price_fields(prod, row, line_no, sku, report, f, m):
    price = None
    if m.get("price"):
        raw_price = cell(row, m.get("price"))
        if raw_price.strip() == "":
            report.add("NUM-01", "critical", f, "판매가가 비어 있습니다.", row=line_no,
                       column=m.get("price"), sku=sku, hint="판매가는 필수 값입니다.")
        else:
            price, issues = parse_number(raw_price)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "판매가: %s" % msg, row=line_no,
                           column=m.get("price"), sku=sku, hint=hint)
            if price is not None:
                if price <= 0:
                    report.add("NUM-03", "critical", f, "판매가가 %s원입니다." % fmt_num(price), row=line_no,
                               column=m.get("price"), sku=sku,
                               hint="0원·음수 판매가는 업로드 오류나 무료 상품 오인을 만듭니다.")
                elif price != price.to_integral_value():
                    report.add("NUM-01", "warning", f, "판매가에 소수점이 있습니다: %s" % fmt_num(price),
                               row=line_no, column=m.get("price"), sku=sku,
                               hint="원화는 정수로 입력하세요.")

    if m.get("discount_price"):
        raw_disc = cell(row, m.get("discount_price"))
        if raw_disc.strip() != "":
            disc, issues = parse_number(raw_disc)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "할인가: %s" % msg, row=line_no,
                           column=m.get("discount_price"), sku=sku, hint=hint)
            if disc is not None:
                if disc <= 0:
                    report.add("NUM-03", "warning", f, "할인가가 %s원입니다." % fmt_num(disc), row=line_no,
                               column=m.get("discount_price"), sku=sku,
                               hint="할인가 0원은 무료 판매로 노출될 수 있습니다. 할인 없음이면 비워 두세요.")
                if price is not None and disc > price:
                    report.add("NUM-02", "critical", f,
                               "할인가 %s원이 판매가 %s원보다 큽니다." % (fmt_num(disc), fmt_num(price)),
                               row=line_no, column=m.get("discount_price"), sku=sku,
                               hint="할인가는 판매가 이하여야 합니다. 두 값을 바꿔 넣지 않았는지 확인하세요.")

    if m.get("stock"):
        raw_stock = cell(row, m.get("stock"))
        if raw_stock.strip() == "":
            report.add("NUM-03", "warning", f, "재고수량이 비어 있습니다.", row=line_no,
                       column=m.get("stock"), sku=sku,
                       hint="무제한 재고로 처리되는 양식이면 무시해도 됩니다.")
        else:
            stock, issues = parse_number(raw_stock)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "재고수량: %s" % msg, row=line_no,
                           column=m.get("stock"), sku=sku, hint=hint)
            if stock is not None:
                if stock < 0:
                    report.add("NUM-03", "critical", f, "재고수량이 음수입니다: %s" % fmt_num(stock),
                               row=line_no, column=m.get("stock"), sku=sku,
                               hint="재고는 0 이상이어야 합니다.")
                elif stock != stock.to_integral_value():
                    report.add("NUM-01", "warning", f, "재고수량이 정수가 아닙니다: %s" % fmt_num(stock),
                               row=line_no, column=m.get("stock"), sku=sku,
                               hint="재고는 개수(정수)로 입력하세요.")


# --------------------------------------------------------------------------
# 옵션 검사
# --------------------------------------------------------------------------
def check_options(opts: CsvFile, prod: CsvFile | None, report: Report, sku_index: dict):
    m = opts.mapping
    f = opts.filename
    option_keys = [k for k in ("option1", "option2", "option3") if m.get(k)]
    option_cols = [m[k] for k in option_keys]
    combo_seen = {}
    has_option_rows = Counter()
    column_has_value = Counter()
    per_sku_combos = {}
    col_state = {}   # (정규화 SKU, 컬럼) -> {"filled": n, "empty": [행번호...], "sku": 표시용}
    sku_display = {}

    for line_no, row in opts.rows:
        raw_sku = cell(row, m.get("sku"))
        sku = raw_sku.strip()
        if m.get("sku") and not sku:
            report.add("SKU-01", "critical", f, "옵션 행에 상품코드(SKU)가 없습니다.", row=line_no,
                       column=m.get("sku"), hint="어느 상품의 옵션인지 지정해야 합니다.")
        elif m.get("sku"):
            for issue in text_hygiene(raw_sku):
                report.add("TXT-01", "warning", f, "옵션 행 상품코드 정리 필요 — %s: %r" % (issue, raw_sku),
                           row=line_no, column=m.get("sku"), sku=sku, hint="TRIM 후 저장하세요.")
        if sku:
            has_option_rows[norm_text(sku)] += 1
            if prod is not None and norm_text(sku) not in sku_index:
                report.add("OPT-01", "critical", f,
                           "상품 CSV에 없는 상품코드를 참조합니다: '%s'" % sku, row=line_no,
                           column=m.get("sku"), sku=sku,
                           hint="상품코드 오타이거나, 상품 행이 빠졌습니다. 업로드 시 옵션이 버려집니다.")

        values = []
        for key, col in zip(option_keys, option_cols):
            raw_val = cell(row, col)
            if raw_val.strip():
                column_has_value[col] += 1
                for issue in text_hygiene(raw_val):
                    report.add("TXT-01", "warning", f, "%s 값 정리 필요 — %s: %r" % (LABELS["options"][key], issue, raw_val),
                               row=line_no, column=col, sku=sku, hint="옵션 값 앞뒤 공백을 정리하세요.")
            values.append(raw_val)

        filled = [v.strip() for v in values if v.strip()]
        if not filled:
            report.add("OPT-04", "warning", f, "옵션 값이 모두 비어 있습니다.", row=line_no,
                       column=m.get("sku"), sku=sku,
                       hint="옵션명·옵션 값을 하나 이상 채우세요.")
        if sku:
            sku_display[norm_text(sku)] = sku
            for key, col, val in zip(option_keys, option_cols, values):
                state = col_state.setdefault((norm_text(sku), col), {"filled": 0, "empty": []})
                if val.strip():
                    state["filled"] += 1
                else:
                    state["empty"].append(line_no)

        if sku and filled:
            combo = tuple(norm_text(v) for v in values)
            key = (norm_text(sku), combo)
            if key in combo_seen:
                first_line = combo_seen[key]
                label = " / ".join(v.strip() for v in values if v.strip())
                report.add("OPT-03", "critical", f,
                           "옵션 조합 중복: '%s' — %d행과 같습니다." % (label, first_line),
                           row=line_no, column=", ".join(option_cols), sku=sku,
                           hint="같은 조합이 두 번 있으면 한쪽이 덮어써지거나 재고가 어긋납니다.")
            else:
                combo_seen[key] = line_no
                per_sku_combos.setdefault(norm_text(sku), []).append((line_no, " / ".join(v.strip() for v in filled)))

        check_option_numbers(opts, row, line_no, sku, report, f, m)

    for col, count in column_has_value.items():
        if count == 0 and col in option_cols:
            report.add("OPT-04", "info", f, "컬럼 '%s'의 값이 전부 비어 있습니다." % col, column=col,
                       hint="사용하지 않는 옵션 컬럼은 지우고 저장하세요.")

    # 같은 상품 안에서 어떤 행은 값이 있고 어떤 행은 비어 있는 경우만 짚는다.
    # (모든 행이 비어 있으면 1단계 옵션 상품일 수 있어 참고로 남긴다.)
    for (sku_key, col), state in col_state.items():
        if state["filled"] and state["empty"] and col != m.get("option1"):
            sample_rows = state["empty"][:5]
            more = " 외 %d행" % (len(state["empty"]) - 5) if len(state["empty"]) > 5 else ""
            report.add("OPT-04", "warning", f,
                       "상품 '%s'의 '%s' 값이 일부 행에서 비어 있습니다 (%s%s)." % (
                           sku_display.get(sku_key, sku_key), col,
                           ", ".join("%d행" % r for r in sample_rows), more),
                       row=sample_rows[0], column=col, sku=sku_display.get(sku_key),
                       hint="같은 상품은 옵션 단계 수를 맞춰야 조합이 어긋나지 않습니다.")

    if prod is not None:
        if not opts.rows:
            report.add("OPT-02", "warning", f, "옵션 CSV에 데이터가 없습니다.", hint="옵션이 있는 상품의 옵션 행을 넣으세요.")
        else:
            missing = [(sku_index[k][0], sku_index[k][1]) for k in sku_index if k not in has_option_rows]
            for _, sku in missing[:10]:
                report.add("OPT-02", "warning", f, "상품 '%s'의 옵션 행이 없습니다." % sku,
                           sku=sku, hint="옵션이 없는 단일 상품이면 무시해도 됩니다.")
            if len(missing) > 10:
                report.add("OPT-02", "warning", f, "옵션 행이 없는 상품이 %d개 더 있습니다." % (len(missing) - 10),
                           hint="옵션 없이 판매하는 상품이 아니라면 옵션 행을 추가하세요.")
    else:
        report.add("RUN-01", "warning", f,
                   "상품 CSV를 함께 검사하지 못해 고아 옵션·옵션 없는 상품 검사를 건너뛰었습니다.",
                   hint="--products 로 상품 CSV를 함께 지정하세요.")


def check_option_numbers(opts, row, line_no, sku, report, f, m):
    if m.get("price_add"):
        raw = cell(row, m.get("price_add"))
        if raw.strip():
            value, issues = parse_number(raw)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "옵션가: %s" % msg, row=line_no,
                           column=m.get("price_add"), sku=sku, hint=hint)
            if value is not None and value != value.to_integral_value():
                report.add("NUM-01", "warning", f, "옵션가에 소수점이 있습니다: %s" % fmt_num(value),
                           row=line_no, column=m.get("price_add"), sku=sku, hint="원화는 정수로 입력하세요.")
    if m.get("stock"):
        raw = cell(row, m.get("stock"))
        if raw.strip():
            value, issues = parse_number(raw)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "옵션재고: %s" % msg, row=line_no,
                           column=m.get("stock"), sku=sku, hint=hint)
            if value is not None and value < 0:
                report.add("NUM-03", "critical", f, "옵션재고가 음수입니다: %s" % fmt_num(value),
                           row=line_no, column=m.get("stock"), sku=sku, hint="옵션 재고는 0 이상이어야 합니다.")


# --------------------------------------------------------------------------
# 전체 실행
# --------------------------------------------------------------------------
def analyze(products_path, options_path, maps=None, max_rows=DEFAULT_MAX_ROWS) -> dict:
    maps = maps or {}
    report = Report()
    report.limits["max_rows"] = max_rows

    prod = load_csv(products_path, "products", maps.get("products", {}), report) if products_path else None
    if prod:
        report.files.append(prod)
        if prod.ok:
            sku_index = {}
            check_products(prod, report, sku_index)
        else:
            sku_index = {norm_text(cell(r, prod.mapping.get("sku"))): (ln, cell(r, prod.mapping.get("sku")).strip())
                         for ln, r in prod.rows if prod.mapping.get("sku") and cell(r, prod.mapping.get("sku")).strip()}
    else:
        sku_index = {}

    opts = load_csv(options_path, "options", maps.get("options", {}), report) if options_path else None
    if opts:
        report.files.append(opts)

    if prod and opts and opts.ok:
        check_options(opts, prod if prod.ok else None, report, sku_index)
    elif opts and not prod and opts.ok:
        check_options(opts, None, report, {})
    if prod and not opts:
        report.add("RUN-01", "info", prod.filename,
                   "옵션 CSV를 지정하지 않아 옵션 관련 검사(고아 옵션·옵션 조합 중복·옵션 없는 상품)를 건너뛰었습니다.",
                   hint="--options 로 옵션 CSV를 함께 지정하면 전체 검수가 됩니다.")

    total_rows = sum(len(f.rows) for f in report.files)
    if total_rows > max_rows:
        report.add("ROW-02", "warning", ", ".join(f.filename for f in report.files),
                   "상품+옵션 합계 %d행으로 기준 %d행을 넘습니다." % (total_rows, max_rows),
                   hint="작업 범위(200행)를 넘으면 별도 견적이 필요합니다. 나눠서 검수하세요.")

    report.findings.sort(key=lambda x: (
        SEV_ORDER[x.severity],
        0 if x.file == (prod.filename if prod else "") else 1,
        x.row if x.row is not None else 10 ** 9,
        x.check,
    ))

    counts = Counter(f.severity for f in report.findings)
    check_counts = Counter(f.check for f in report.findings)
    if counts["critical"]:
        status = "수정 필요 (업로드 보류)"
    elif counts["warning"]:
        status = "확인 필요"
    else:
        status = "통과"

    generated = datetime.now().astimezone()
    return {
        "tool": TOOL,
        "version": VERSION,
        "generated_at": generated.isoformat(timespec="seconds"),
        "generated_at_display": generated.strftime("%Y-%m-%d %H:%M"),
        "status": status,
        "summary": {
            "critical": counts["critical"],
            "warning": counts["warning"],
            "info": counts["info"],
            "total_findings": len(report.findings),
            "rows": total_rows,
            "files": len(report.files),
        },
        "limits": {"max_rows": max_rows},
        "files": [
            OrderedDict([
                ("label", f.label),
                ("label_ko", "상품" if f.label == "products" else "옵션"),
                ("file", f.filename),
                ("encoding", f.encoding),
                ("bom", f.bom),
                ("rows", len(f.rows)),
                ("columns", len(f.columns)),
                ("mapping", {LABELS[f.label][k]: v for k, v in f.mapping.items() if v}),
            ]) for f in report.files
        ],
        "checks": [
            OrderedDict([
                ("id", cid), ("name", CHECK_META[cid]["name"]),
                ("severity", CHECK_META[cid]["severity"]),
                ("description", CHECK_META[cid]["desc"]),
                ("count", check_counts.get(cid, 0)),
            ]) for cid, *_ in CHECKS
        ],
        "findings": [f.to_dict() for f in report.findings],
    }


# --------------------------------------------------------------------------
# 콘솔 요약
# --------------------------------------------------------------------------
def print_console(result: dict, show_info: bool = False):
    s = result["summary"]
    print("")
    print("=" * 68)
    print(" SKU·옵션 CSV 검수 결과 — %s" % result["status"])
    print("=" * 68)
    for f in result["files"]:
        print(" %s: %s (%d행, %s)" % (f["label_ko"], f["file"], f["rows"], f["encoding"]))
    print(" 합계: 심각 %d · 경고 %d · 참고 %d  (총 %d건 / %d행)" % (
        s["critical"], s["warning"], s["info"], s["total_findings"], s["rows"]))
    print("-" * 68)
    for item in result["findings"]:
        if item["severity"] == "info" and not show_info:
            continue
        loc = item["file"]
        if item["row"]:
            loc += " %d행" % item["row"]
        sku = (" [%s]" % item["sku"]) if item["sku"] else ""
        print("[%s] %s%s · %s — %s" % (SEV_KO[item["severity"]], loc, sku, item["check"], item["message"]))
    if not show_info and s["info"]:
        print("(참고 %d건은 HTML/JSON 리포트에 있습니다. 콘솔에 보려면 --show-info)" % s["info"])
    print("-" * 68)


# --------------------------------------------------------------------------
# HTML 리포트
# --------------------------------------------------------------------------
CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; padding: 32px 20px 56px; background: #f5f6f8; color: #101828;
  font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", "Segoe UI", sans-serif;
  font-size: 14px; line-height: 1.55; }
.wrap { max-width: 1080px; margin: 0 auto; }
h1 { font-size: 22px; margin: 0 0 4px; letter-spacing: -0.02em; }
h2 { font-size: 16px; margin: 32px 0 10px; letter-spacing: -0.01em; }
.sub { color: #667085; margin: 0 0 20px; }
.meta { color: #667085; font-size: 12.5px; margin-top: 18px; }
.status { display: inline-block; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 13px; }
.cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.card { background: #fff; border: 1px solid #e4e7ec; border-radius: 12px; padding: 14px 16px; }
.card .k { color: #667085; font-size: 12.5px; }
.card .v { font-size: 26px; font-weight: 700; margin-top: 2px; letter-spacing: -0.02em; }
.card.critical .v { color: #b42318; } .card.warning .v { color: #b54708; } .card.info .v { color: #175cd3; }
table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e4e7ec; border-radius: 12px; overflow: hidden; }
th, td { text-align: left; padding: 9px 12px; border-bottom: 1px solid #eaecf0; vertical-align: top; }
th { background: #f9fafb; color: #475467; font-size: 12.5px; font-weight: 600; white-space: nowrap; }
tr:last-child td { border-bottom: 0; }
tbody tr:hover td { background: #fcfcfd; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; white-space: nowrap; }
td.id, td.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; }
td.row { white-space: nowrap; color: #344054; font-variant-numeric: tabular-nums; }
.hint { color: #667085; font-size: 12.5px; }
.ok { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; padding: 16px; border-radius: 12px; font-weight: 600; }
.muted { color: #98a2b3; }
.filecap { color: #475467; font-size: 12.5px; }
footer { margin-top: 36px; color: #98a2b3; font-size: 12px; }
@media print { body { background: #fff; padding: 0; } table, .card { break-inside: avoid; } }
@media (max-width: 720px) { .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); } .hide-sm { display: none; } }
"""


def render_html(result: dict) -> str:
    s = result["summary"]
    status_color = {"수정 필요 (업로드 보류)": "#b42318", "확인 필요": "#b54708", "통과": "#067647"}.get(result["status"], "#344054")
    status_bg = {"수정 필요 (업로드 보류)": "#fef3f2", "확인 필요": "#fffaeb", "통과": "#ecfdf3"}.get(result["status"], "#f2f4f7")

    files_rows = "".join(
        "<tr><td>%s</td><td class='mono'>%s</td><td>%d행</td><td>%d</td><td>%s%s</td></tr>" % (
            escape(f["label_ko"]), escape(f["file"]), f["rows"], f["columns"], escape(f["encoding"]),
            " · BOM 포함" if f["bom"] else "")
        for f in result["files"]
    ) or "<tr><td colspan='5' class='muted'>검사한 파일이 없습니다.</td></tr>"

    checks_rows = "".join(
        "<tr><td class='id'>%s</td><td>%s</td><td><span class='badge' style='color:%s;background:%s'>%s</span></td>"
        "<td class='row'>%s</td><td class='hint'>%s</td></tr>" % (
            c["id"], escape(c["name"]), SEV_COLOR[c["severity"]], SEV_BG[c["severity"]], SEV_KO[c["severity"]],
            c["count"] if c["count"] else "<span class='muted'>0</span>", escape(c["description"]))
        for c in result["checks"]
    )

    if result["findings"]:
        findings_rows = "".join(
            "<tr><td><span class='badge' style='color:%s;background:%s'>%s</span></td>"
            "<td class='id'>%s</td><td class='mono'>%s</td><td class='row'>%s</td><td class='mono'>%s</td>"
            "<td>%s</td><td class='hint'>%s</td></tr>" % (
                SEV_COLOR[f["severity"]], SEV_BG[f["severity"]], SEV_KO[f["severity"]],
                escape(f["check"]), escape(f["file"]),
                f["row"] if f["row"] else "", escape(f["sku"] or ""),
                escape(f["message"]),
                escape(f["hint"]) + (("<br><span class='mono'>%s</span>" % escape(f["column"])) if f["column"] else ""))
            for f in result["findings"]
        )
        findings_block = ("<table><thead><tr><th>심각도</th><th>검사</th><th>파일</th><th>행</th>"
                          "<th>SKU</th><th>내용</th><th>조치 / 컬럼</th></tr></thead><tbody>%s</tbody></table>"
                          % findings_rows)
    else:
        findings_block = "<div class='ok'>업로드 전에 고칠 문제를 찾지 못했습니다.</div>"

    return """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SKU·옵션 CSV 검수 리포트 · %(status)s</title>
<style>%(css)s</style>
</head>
<body>
<div class="wrap">
  <h1>SKU·옵션 CSV 검수 리포트</h1>
  <p class="sub">상품 CSV와 옵션 CSV를 쇼핑몰에 업로드하기 전에 확인한 결과입니다.</p>

  <span class="status" style="color:%(scolor)s;background:%(sbg)s">%(status)s</span>
  <span class="filecap">&nbsp; %(generated)s 생성 · %(tool)s v%(version)s · 검수 기준: 상품 1개 + 옵션 1개, 합계 %(limit)d행</span>

  <div class="cards" style="margin-top:16px">
    <div class="card critical"><div class="k">심각 (업로드 차단)</div><div class="v">%(critical)d</div></div>
    <div class="card warning"><div class="k">경고 (확인 권장)</div><div class="v">%(warning)d</div></div>
    <div class="card info"><div class="k">참고</div><div class="v">%(info)d</div></div>
    <div class="card"><div class="k">검사한 데이터 행</div><div class="v">%(rows)d</div></div>
  </div>

  <h2>검사한 파일</h2>
  <table>
    <thead><tr><th>구분</th><th>파일</th><th>데이터 행</th><th>컬럼</th><th>인코딩</th></tr></thead>
    <tbody>%(files)s</tbody>
  </table>

  <h2>검사 항목</h2>
  <table>
    <thead><tr><th>ID</th><th>항목</th><th>기본 심각도</th><th>건수</th><th>설명</th></tr></thead>
    <tbody>%(checks)s</tbody>
  </table>

  <h2>문제 상세 (%(total)d건)</h2>
  <p class="hint">행 번호는 CSV 파일의 줄 번호입니다(헤더 = 1행). 엑셀에서는 헤더가 1행일 때 같은 번호로 보입니다.</p>
  %(findings)s

  <p class="meta">이 리포트는 sku_checker v%(version)s 로 자동 생성했습니다. 재검수는 같은 명령을 다시 실행하면 됩니다.</p>
  <footer>sku_checker — 쇼핑몰 상품·옵션 CSV 업로드 전 검수 도구 · MIT License</footer>
</div>
</body>
</html>
""" % {
        "css": CSS,
        "status": escape(result["status"]),
        "scolor": status_color,
        "sbg": status_bg,
        "generated": escape(result["generated_at_display"]),
        "tool": TOOL,
        "version": VERSION,
        "critical": s["critical"],
        "warning": s["warning"],
        "info": s["info"],
        "rows": s["rows"],
        "files": files_rows,
        "checks": checks_rows,
        "total": s["total_findings"],
        "limit": result["limits"]["max_rows"],
        "findings": findings_block,
    }


# --------------------------------------------------------------------------
# 자체 검증
# --------------------------------------------------------------------------
SELFTEST_PRODUCTS = """상품코드,상품명,판매가,할인가,재고수량,카테고리
A-1,정상 상품,10000,9000,5,키보드
A-2,중복 SKU,10000,,3,키보드
A-2,할인가 역전,10000,12000,3,키보드
A-3,가격 오류,만원,,0,마우스
A-4,,29000,,10,마우스
,이름 없음 SKU,1000,,1,기타
A-5, 음수 재고,1000,,-2,기타
"""

SELFTEST_OPTIONS = """상품코드,옵션1,옵션2,옵션가,옵션재고
A-1,블랙,M,0,3
A-1,블랙,M,0,2
A-1,화이트,L,1000,3
Z-9,블랙,M,0,1
A-2,,,0,1
A-3,블랙,,무료,1
"""


def selftest() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "p.csv"
        o = Path(tmp) / "o.csv"
        p.write_text(SELFTEST_PRODUCTS, encoding="utf-8")
        o.write_text(SELFTEST_OPTIONS, encoding="utf-8")
        result = analyze(str(p), str(o))
        found = {(f["check"], f["severity"]) for f in result["findings"]}
        expected = [
            ("SKU-02", "critical"),   # A-2 중복
            ("NUM-01", "critical"),   # '만원'
            ("NAME-01", "critical"),  # 상품명 누락
            ("SKU-01", "critical"),   # SKU 누락
            ("NUM-02", "critical"),   # 할인가 > 판매가
            ("NUM-03", "critical"),   # 음수 재고
            ("OPT-03", "critical"),   # 옵션 조합 중복
            ("OPT-01", "critical"),   # 고아 옵션
            ("OPT-04", "warning"),    # 옵션 값 없음
            ("NUM-01", "critical"),   # 옵션가 '무료'
        ]
        missing = [e for e in expected if e not in found]
        if missing:
            print("selftest 실패: 다음 검사가 나오지 않았습니다 → %s" % missing)
            return 1

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "ok.csv"
        o = Path(tmp) / "ok_o.csv"
        p.write_text("상품코드,상품명,판매가,할인가,재고수량\nSKU-1,정상 상품,12000,11000,10\n", encoding="utf-8")
        o.write_text("상품코드,옵션1,옵션가,옵션재고\nSKU-1,블랙,0,10\nSKU-1,화이트,1000,5\n", encoding="utf-8")
        result = analyze(str(p), str(o))
        bad = [f for f in result["findings"] if f["severity"] in ("critical", "warning")]
        if bad:
            print("selftest 실패: 정상 CSV에서 문제가 보고되었습니다 → %s" % bad)
            return 1
        if result["status"] != "통과":
            print("selftest 실패: 정상 CSV의 판정이 '%s'입니다." % result["status"])
            return 1

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "yes.csv"
        p.write_text("상품코드,상품명,판매가\nSKU-1,상품,1000\n", encoding="utf-8")
        result = analyze(str(p), None)
        if not result["findings"] or not any(f["check"] == "RUN-01" for f in result["findings"]):
            print("selftest 실패: 옵션 파일 없이 실행했을 때 검사 범위 안내가 없습니다.")
            return 1

    print("selftest OK — 검사 %d개 동작 확인" % len(CHECKS))
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def parse_maps(pairs: list) -> dict:
    maps = {"products": {}, "options": {}}
    for item in pairs:
        if "=" not in item or "." not in item.split("=", 1)[0]:
            raise SystemExit("--map 형식이 올바르지 않습니다: %s (예: --map products.sku=상품코드)" % item)
        left, value = item.split("=", 1)
        section, key = left.split(".", 1)
        if section not in maps:
            raise SystemExit("--map 섹션은 products 또는 options 여야 합니다: %s" % item)
        maps[section][key] = value.strip()
    return maps


def load_config(path: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise SystemExit("설정 파일을 열 수 없습니다: %s" % exc)
    except json.JSONDecodeError as exc:
        raise SystemExit("설정 파일이 올바른 JSON이 아닙니다: %s" % exc)
    if not isinstance(data, dict):
        raise SystemExit("설정 파일은 JSON 객체여야 합니다.")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="sku_checker.py",
        description="쇼핑몰 상품·옵션 CSV를 업로드 전에 검수해 HTML/JSON 리포트를 만듭니다.",
    )
    parser.add_argument("--products", help="상품 CSV 경로")
    parser.add_argument("--options", help="옵션 CSV 경로")
    parser.add_argument("--out", default="report.html", help="HTML 리포트 경로 (기본: report.html, 빈 값이면 생략)")
    parser.add_argument("--json", dest="json_out", help="JSON 리포트 경로")
    parser.add_argument("--map", action="append", default=[], metavar="SECTION.KEY=컬럼명",
                        help="컬럼명 지정 (예: --map products.sku=상품코드)")
    parser.add_argument("--config", help="컬럼 매핑이 담긴 JSON 설정 파일")
    parser.add_argument("--max-rows", type=int, default=None, help="행 수 기준 (기본 200)")
    parser.add_argument("--fail-on", choices=["critical", "warning", "never"], default="critical",
                        help="이 심각도 이상이면 종료 코드 1 (기본 critical)")
    parser.add_argument("--show-info", action="store_true", help="콘솔에 참고 항목도 출력")
    parser.add_argument("--selftest", action="store_true", help="내장 검사로 도구 자체를 검증")
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.products and not args.options:
        parser.error("--products 또는 --options 중 하나는 필요합니다. (도구 확인은 --selftest)")

    maps = {"products": {}, "options": {}}
    max_rows = DEFAULT_MAX_ROWS
    fail_on = args.fail_on
    if args.config:
        config = load_config(args.config)
        columns = config.get("columns", config)
        for section in ("products", "options"):
            if isinstance(columns.get(section), dict):
                maps[section].update({k: str(v) for k, v in columns[section].items()})
        if args.max_rows is None and isinstance(config.get("max_rows"), int):
            max_rows = config["max_rows"]
    for section, values in parse_maps(args.map).items():
        maps[section].update(values)
    if args.max_rows is not None:
        max_rows = args.max_rows

    result = analyze(args.products, args.options, maps, max_rows)
    print_console(result, show_info=args.show_info)

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_html(result), encoding="utf-8")
        print("HTML 리포트: %s" % out)
    if args.json_out:
        jp = Path(args.json_out)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("JSON 리포트: %s" % jp)

    counts = result["summary"]
    if fail_on == "never":
        return 0
    if fail_on == "warning" and (counts["critical"] or counts["warning"]):
        return 1
    if fail_on == "critical" and counts["critical"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
