"""app.csv.reader の単体テスト(構文解析のみ。値変換はしない)。"""

from __future__ import annotations

import pytest

from app.csv.reader import decode_csv, read_csv_rows
from app.exceptions import CsvFormatError
from app.models.enums import CsvQuotingMode
from tests.csv._builders import fmt


@pytest.mark.parametrize("delimiter", [",", "\t", ";", "|"])
def test_delimiters(delimiter: str) -> None:
    content = delimiter.join(["a", "b", "c"]).encode() + b"\n"
    assert read_csv_rows(content, fmt(delimiter=delimiter)) == [["a", "b", "c"]]


def test_wrong_delimiter_keeps_single_field() -> None:
    assert read_csv_rows(b"a;b;c\n", fmt(delimiter=",")) == [["a;b;c"]]


def test_quoted_field_with_delimiter_and_doubled_quote() -> None:
    content = b'a,"x,y","he said ""hi"""\n'
    assert read_csv_rows(content, fmt()) == [["a", "x,y", 'he said "hi"']]


def test_custom_quote_char() -> None:
    assert read_csv_rows(b"a,'x,y',c\n", fmt(quote_char="'")) == [["a", "x,y", "c"]]


def test_quoting_all_reads_quoted_fields() -> None:
    content = b'"a","b,c"\n'
    assert read_csv_rows(content, fmt(quoting_mode=CsvQuotingMode.ALL)) == [["a", "b,c"]]


def test_quoting_none_treats_quotes_as_literal() -> None:
    content = b'"a",b\n'
    rows = read_csv_rows(content, fmt(quoting_mode=CsvQuotingMode.NONE))
    assert rows == [['"a"', "b"]]


def test_escape_char_with_quoting_none() -> None:
    content = b"a\\,b,c\n"
    rows = read_csv_rows(content, fmt(quoting_mode=CsvQuotingMode.NONE, escape_char="\\"))
    assert rows == [["a,b", "c"]]


def test_escape_char_inside_quotes() -> None:
    content = b'"a\\"b",c\n'
    assert read_csv_rows(content, fmt(escape_char="\\")) == [['a"b', "c"]]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_newline_inside_quoted_field_is_preserved(newline: str) -> None:
    content = f'a,"line1{newline}line2",c{newline}d,e,f{newline}'.encode()
    rows = read_csv_rows(content, fmt())
    assert rows == [["a", f"line1{newline}line2", "c"], ["d", "e", "f"]]


def test_crlf_and_lf_row_endings() -> None:
    assert read_csv_rows(b"a,b\r\nc,d\n", fmt()) == [["a", "b"], ["c", "d"]]


def test_skip_initial_space() -> None:
    assert read_csv_rows(b'a,   "b,c"\n', fmt(skip_initial_space=True)) == [["a", "b,c"]]
    assert read_csv_rows(b"a,  b\n", fmt()) == [["a", "  b"]]


def test_reader_does_not_normalize_values() -> None:
    rows = read_csv_rows('"\u00a51,234",\u25b3100, 5 \n'.encode(), fmt())
    assert rows == [["\u00a51,234", "\u25b3100", " 5 "]]


def test_empty_content_returns_no_rows() -> None:
    assert read_csv_rows(b"", fmt()) == []


_TEXT = "\u65e5\u4ed8,\u91d1\u984d,\u6458\u8981\n2026-12-01,100,\u663c\u98df\n"


@pytest.mark.parametrize(
    ("encoding", "content"),
    [
        ("UTF-8", _TEXT.encode("utf-8")),
        ("UTF-8-SIG", b"\xef\xbb\xbf" + _TEXT.encode("utf-8")),
        ("utf_8_sig", b"\xef\xbb\xbf" + _TEXT.encode("utf-8")),
        ("UTF-8-SIG", _TEXT.encode("utf-8")),
        ("CP932", _TEXT.encode("cp932")),
        ("Shift_JIS", _TEXT.encode("shift_jis")),
    ],
)
def test_encodings(encoding: str, content: bytes) -> None:
    rows = read_csv_rows(content, fmt(encoding=encoding))
    assert rows[0] == ["\u65e5\u4ed8", "\u91d1\u984d", "\u6458\u8981"]
    assert rows[1][2] == "\u663c\u98df"


def test_utf8_bom_is_kept_without_sig_codec() -> None:
    # UTF-8(BOMなし指定)でBOM付きファイルを読むと先頭列名にBOMが残る。UTF-8-SIG を使うこと。
    rows = read_csv_rows(b"\xef\xbb\xbfdate,amt\n", fmt(encoding="UTF-8"))
    assert rows[0][0] == "\ufeffdate"


def test_undecodable_bytes_raise_format_error() -> None:
    with pytest.raises(CsvFormatError, match="UTF-8"):
        decode_csv("\u65e5\u672c".encode("cp932"), "UTF-8")


def test_unknown_encoding_raises_format_error() -> None:
    with pytest.raises(CsvFormatError):
        decode_csv(b"a", "no-such-codec")


def test_invalid_syntax_setting_raises_format_error() -> None:
    with pytest.raises(CsvFormatError):
        read_csv_rows(b"a,b\n", fmt(delimiter=",,"))
