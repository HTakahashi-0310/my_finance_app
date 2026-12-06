"""保存済みCSV構文設定に従うサンプルCSV reader。"""

from __future__ import annotations

import csv
from io import StringIO
from typing import Literal

from app.exceptions import CsvFormatError
from app.models.enums import CsvQuotingMode
from app.schemas.csv_format import CsvFormatRead

_QUOTING: dict[CsvQuotingMode, Literal[0, 1, 3]] = {
    CsvQuotingMode.MINIMAL: 0,
    CsvQuotingMode.ALL: 1,
    CsvQuotingMode.NONE: 3,
}


def decode_csv(content: bytes, encoding: str) -> str:
    """指定文字コードでCSV内容を復号する。"""
    normalized = encoding.upper().replace("_", "-")
    codec = "utf-8-sig" if normalized == "UTF-8-SIG" else encoding
    try:
        return content.decode(codec)
    except (LookupError, UnicodeDecodeError) as error:
        raise CsvFormatError(f"CSVを文字コード「{encoding}」で読み込めませんでした。") from error


def read_csv_rows(
    content: bytes,
    csv_format: CsvFormatRead,
) -> list[list[str]]:
    """CSV内容を構文設定に従って行列へ分割する。"""
    text = decode_csv(content, csv_format.encoding)
    try:
        return list(
            csv.reader(
                StringIO(text, newline=""),
                delimiter=csv_format.delimiter,
                quotechar=csv_format.quote_char,
                quoting=_QUOTING[csv_format.quoting_mode],
                escapechar=csv_format.escape_char,
                skipinitialspace=csv_format.skip_initial_space,
            )
        )
    except (TypeError, ValueError, csv.Error) as error:
        raise CsvFormatError("CSV構文設定に従ってファイルを解析できませんでした。") from error
