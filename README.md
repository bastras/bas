# 쇼핑몰 상품·옵션 CSV 업로드 전 검수 (SKU Checker)

상품 CSV 1개와 옵션 CSV 1개(합계 200행 기준)를 넣으면, 쇼핑몰에 업로드하기 **직전에 걸리는 오류**를 찾아
HTML 리포트로 정리해 주는 도구입니다. 파이썬 표준 라이브러리만 쓰므로 설치할 패키지가 없습니다.

> 이 저장소는 크몽에서 판매 중인 「쇼핑몰 상품 업로드 전 SKU·옵션 CSV 검수」 서비스의 **작동 예시**입니다.
> 실제 검수 의뢰와 리포트 납품은 크몽 주문으로 진행합니다. 여기 있는 샘플은 모두 가상의 상품 데이터입니다.

---

## 30초 만에 돌려 보기

```bash
git clone https://github.com/bastras/bas.git
cd bas
python3 sku_checker.py --products samples/products_sample.csv --options samples/options_sample.csv --out report.html
```

- 콘솔에 요약이 찍히고, `report.html`이 만들어집니다.
- 미리 만들어 둔 결과를 바로 보려면 **[samples/report_sample.html](samples/report_sample.html)** 을 열어 보세요.
  (GitHub 화면에서는 HTML이 소스로 보입니다. 파일을 내려받아 브라우저로 열면 리포트가 그대로 보입니다.)
- 요구 사항: Python 3.8 이상. `pip install` 없음.

실행 결과(샘플):

```
 SKU·옵션 CSV 검수 결과 — 수정 필요 (업로드 보류)
 상품: products_sample.csv (28행, UTF-8 (BOM))
 옵션: options_sample.csv (38행, UTF-8)
 합계: 심각 13 · 경고 12 · 참고 3  (총 28건 / 66행)
```

샘플 데이터에는 일부러 오류를 심어 두었습니다. 그래서 이 실행은 종료 코드 1로 끝납니다(아래 `--fail-on` 참고).

---

## 검사 항목

| ID | 항목 | 기본 심각도 | 설명 |
| --- | --- | --- | --- |
| HDR-01 | 필수 컬럼 존재 | 심각 | 상품코드·상품명·판매가 등 필수 컬럼이 없으면 검수 자체가 불가능 |
| HDR-02 | 헤더 이상 | 경고 | 헤더 이름 중복, 앞뒤 공백, 빈 헤더 |
| ENC-01 | 인코딩 | 경고 | BOM, CP949(EUC-KR) 저장, 깨진 문자, 섞인 줄바꿈 |
| ROW-01 | 빈 파일·행 수 | 심각 | 헤더만 있고 데이터 행이 없는 파일 |
| ROW-02 | 행 수 기준 초과 | 경고 | 상품+옵션 합계가 기준(기본 200행)을 넘음 |
| SKU-01 | SKU 누락 | 심각 | 상품코드가 비어 있는 행 |
| SKU-02 | SKU 중복 | 심각 | 같은 상품코드가 두 번 이상 (대소문자·공백만 다른 경우도 포함) |
| SKU-03 | SKU 형식 | 경고 | 내부 공백, URL에서 깨지는 특수문자, 40자 초과 |
| TXT-01 | 문자 정리 | 경고 | 앞뒤 공백, 전각 문자(Ａ), 제로폭 문자, NBSP, 연속 공백, 천 단위 쉼표 |
| NAME-01 | 상품명 누락·중복 | 심각/경고 | 상품명이 비었거나(심각) 같은 이름이 반복(경고) |
| NUM-01 | 숫자 형식 오류 | 심각 | `재고있음`, `2만9천원`, `１２９００`처럼 숫자로 읽히지 않는 값 |
| NUM-02 | 할인가 > 판매가 | 심각 | 할인가가 판매가보다 큰 행 |
| NUM-03 | 가격·재고 범위 | 심각 | 0원 이하 가격, 음수 재고, 빈 재고 |
| OPT-01 | 고아 옵션 | 심각 | 상품 CSV에 없는 상품코드를 참조하는 옵션 행 |
| OPT-02 | 옵션 없는 상품 | 경고 | 옵션 행이 하나도 없는 상품 |
| OPT-03 | 옵션 조합 중복 | 심각 | 같은 상품에서 옵션 조합이 겹치는 행 |
| OPT-04 | 옵션 값 공백 | 경고 | 옵션 값이 모두 비었거나, 같은 상품의 일부 행에서만 비어 있음 |
| RUN-01 | 검사 범위 | 참고 | 상품·옵션 중 지정하지 않은 파일은 검사하지 않는다는 안내 |

심각도는 **심각(업로드 차단) / 경고(확인 권장) / 참고(정보)** 세 단계입니다.
리포트 상단의 판정은 심각이 있으면 `수정 필요 (업로드 보류)`, 경고만 있으면 `확인 필요`, 둘 다 없으면 `통과`입니다.

---

## 출력물

| 출력 | 내용 |
| --- | --- |
| 콘솔 | 파일별 행 수·인코딩, 심각/경고/참고 건수, 문제 목록 한 줄씩 |
| HTML (`--out`) | 요약 카드, 파일 요약, 검사 항목별 건수, 문제 상세 표(심각도·행·SKU·컬럼·내용·조치). 인쇄·PDF 저장 가능 |
| JSON (`--json`) | 같은 내용을 기계가 읽는 형식으로. 이력 비교·자동화에 사용 |

샘플 결과: **28건**(심각 13 · 경고 12 · 참고 3) — [HTML](samples/report_sample.html) · [JSON](samples/report_sample.json)

상품 샘플 CSV에는 엑셀에서 저장할 때 붙는 BOM을 일부러 남겨 두었습니다(인코딩 검사가 잡는 것을 보여 주기 위해).

---

## 컬럼 이름 맞추기

기본값은 흔한 국내 쇼핑몰 업로드 양식입니다. 상품 CSV와 옵션 CSV를 각각 따로 맞춥니다.

| 구분 | 키 | 기본 컬럼명 | 자동으로 알아보는 별칭(예) |
| --- | --- | --- | --- |
| 상품 | sku | `상품코드` | SKU, 상품번호, 품번, product_code |
| 상품 | name | `상품명` | 상품 이름, title, goods_name |
| 상품 | price | `판매가` | 판매가격, 정가, price, sale_price |
| 상품 | discount_price | `할인가` | 할인가격, discount_price |
| 상품 | stock | `재고수량` | 재고, stock, quantity |
| 상품 | category | `카테고리` | 분류, category (선택) |
| 옵션 | sku | `상품코드` | SKU, 상품번호, product_code |
| 옵션 | option1~3 | `옵션1`~`옵션3` | 옵션명1, 옵션값1, option1 |
| 옵션 | price_add | `옵션가` | 옵션추가금액, 추가금액, option_price (선택) |
| 옵션 | stock | `옵션재고` | 재고, stock, quantity (선택) |

컬럼명이 다르면 두 가지 방법으로 지정합니다.

```bash
# 1) 명령줄에서 바로
python3 sku_checker.py --products p.csv --options o.csv \
  --map products.sku=상품번호 --map products.name=상품명칭 --map products.price=정가

# 2) 설정 파일로 (반복 작업에 편함)
python3 sku_checker.py --products p.csv --options o.csv --config my-shop.json
```

```json
{
  "columns": {
    "products": { "sku": "상품번호", "name": "상품명칭", "price": "정가", "discount_price": "할인정가", "stock": "재고" },
    "options": { "sku": "상품번호", "option1": "색상", "option2": "사이즈", "price_add": "추가금액", "stock": "재고" }
  },
  "max_rows": 200
}
```

필수는 상품의 `sku`·`name`·`price`, 옵션의 `sku`·`option1`입니다. 나머지는 없으면 해당 검사만 건너뜁니다.

---

## 명령줄 옵션

| 옵션 | 설명 |
| --- | --- |
| `--products PATH` | 상품 CSV |
| `--options PATH` | 옵션 CSV (없으면 옵션 검사 생략) |
| `--out PATH` | HTML 리포트 경로 (기본 `report.html`, `--out ""`이면 만들지 않음) |
| `--json PATH` | JSON 리포트 경로 |
| `--map SECTION.KEY=컬럼명` | 컬럼명 지정 (여러 번 사용 가능) |
| `--config PATH` | 컬럼 매핑·행 기준이 담긴 JSON 설정 파일 |
| `--max-rows N` | 행 수 기준 (기본 200) |
| `--fail-on {critical,warning,never}` | 이 심각도 이상이면 종료 코드 1 (기본 `critical`) |
| `--show-info` | 콘솔에 참고 항목까지 출력 |
| `--selftest` | 내장 검사로 도구 자체를 검증 |

`--fail-on critical` 덕분에 상품 CSV를 수정할 때마다 자동으로 검수하고, 문제가 있으면 실패로 멈추는 식으로
CI나 배치에 붙일 수 있습니다.

```bash
python3 sku_checker.py --products products.csv --options options.csv \
  --out report.html --json report.json --fail-on warning
```

---

## 자체 검증

```bash
python3 sku_checker.py --selftest          # 내장 검사 18개
python3 -m unittest discover -s tests -v   # 단위 테스트 18개
```

---

## 폴더 구조

```
bas/
├── sku_checker.py            # 검수 스크립트 (표준 라이브러리만)
├── samples/
│   ├── products_sample.csv   # 오류를 심어 둔 상품 샘플 28행
│   ├── options_sample.csv    # 오류를 심어 둔 옵션 샘플 38행
│   ├── report_sample.html    # 샘플로 실제 실행해 만든 리포트
│   └── report_sample.json    # 같은 실행의 JSON 결과
├── tests/
│   └── test_sku_checker.py   # 단위 테스트
├── LICENSE
└── README.md
```

---

## 검사하지 않는 것 (한계)

- 쇼핑몰별 정책(카테고리 코드 유효성, 이미지 규격, 배송비 템플릿 등)은 플랫폼마다 달라 다루지 않습니다.
- 옵션은 3단계까지 봅니다.
- 형식·정합성 검사이므로, 검수를 통과해도 실제 업로드 결과는 쇼핑몰 정책과 상품 정보에 따라 달라질 수 있습니다.

---

## 라이선스

MIT — [LICENSE](LICENSE)
