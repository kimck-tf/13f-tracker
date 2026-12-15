from datetime import date
from pathlib import Path

from thirteen_f.collect.parser import normalize_value, parse_amendment_type, parse_information_table

FIXTURES = Path(__file__).parent.parent.parent / "fixtures" / "edgar"

# 13F 표지(primary_doc.xml) 중 정정 정보 부분 — Berkshire 2025Q1 13F-HR/A와 같은 구조
PRIMARY_DOC_NEW_HOLDINGS = b"""<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler">
  <formData>
    <coverPage>
      <reportCalendarOrQuarter>03-31-2025</reportCalendarOrQuarter>
      <isAmendment>true</isAmendment>
      <amendmentNo>1</amendmentNo>
      <amendmentInfo>
        <amendmentType>NEW HOLDINGS</amendmentType>
        <confDeniedExpired>true</confDeniedExpired>
      </amendmentInfo>
    </coverPage>
  </formData>
</edgarSubmission>"""


def test_parse_amendment_type_new_holdings():
    assert parse_amendment_type(PRIMARY_DOC_NEW_HOLDINGS) == "NEW HOLDINGS"


def test_parse_amendment_type_missing_returns_empty():
    start = PRIMARY_DOC_NEW_HOLDINGS.index(b"<amendmentInfo>")
    end = PRIMARY_DOC_NEW_HOLDINGS.index(b"</amendmentInfo>") + len(b"</amendmentInfo>")
    doc = PRIMARY_DOC_NEW_HOLDINGS[:start] + PRIMARY_DOC_NEW_HOLDINGS[end:]
    assert parse_amendment_type(doc) == ""


def test_normalize_value_old_unit():
    # filed_at < 2023-01-03 → ×1000
    assert normalize_value("1000", date(2022, 11, 15)) == 1_000_000


def test_normalize_value_new_unit():
    # filed_at >= 2023-01-03 → 그대로
    assert normalize_value("1000000", date(2023, 2, 14)) == 1_000_000


def test_normalize_value_boundary():
    # 2023-01-03 정확히 = 신규 단위 (>= 적용)
    assert normalize_value("1000000", date(2023, 1, 3)) == 1_000_000
    assert normalize_value("1000", date(2023, 1, 2)) == 1_000_000


def test_parse_information_table_old_unit():
    xml_bytes = (FIXTURES / "info_table_old_unit.xml").read_bytes()
    rows = parse_information_table(xml_bytes, filed_at=date(2022, 11, 15))
    assert len(rows) == 2
    apple = rows[0]
    assert apple["cusip"] == "037833100"
    assert apple["name_of_issuer"] == "APPLE INC"
    assert apple["title_of_class"] == "COM"
    assert apple["value_usd"] == 1_000_000_000  # 1,000,000 × 1000
    assert apple["shares"] == 10000
    assert apple["share_type"] == "SH"
    assert apple["put_call"] == ""  # NULL 회피, 빈 문자열


def test_parse_information_table_put_call():
    xml_bytes = (FIXTURES / "info_table_old_unit.xml").read_bytes()
    rows = parse_information_table(xml_bytes, filed_at=date(2022, 11, 15))
    coke = rows[1]
    assert coke["put_call"] == "Put"


def test_parse_information_table_uppercases_cusip():
    # Akre는 KKR을 소문자 '48251w104'로 보고했다 — 그대로 두면 OpenFIGI 매핑이 실패하고
    # 같은 종목이 대문자 CUSIP과 별개 종목으로 집계된다
    xml_bytes = (FIXTURES / "info_table_new_unit.xml").read_bytes().replace(
        b"<cusip>037833100</cusip>", b"<cusip>48251w104</cusip>"
    )
    rows = parse_information_table(xml_bytes, filed_at=date(2024, 5, 15))
    assert rows[0]["cusip"] == "48251W104"


def test_parse_information_table_new_unit():
    xml_bytes = (FIXTURES / "info_table_new_unit.xml").read_bytes()
    rows = parse_information_table(xml_bytes, filed_at=date(2023, 2, 14))
    apple = rows[0]
    # 신규 단위 → 그대로 1,000,000,000
    assert apple["value_usd"] == 1_000_000_000
