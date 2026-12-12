"""CSV列から内部項目への対応付け(DBに触れない純粋関数)。

責務は「どのCSV列がどの内部項目か」の対応付けだけ。値の変換(桁区切り除去、
日付変換、value_map、sign_by_column、combine_columns の適用)は transformer の責務で、
ここでは行わない。ただし transform_rule が参照する他列の名前は取り出せる
(referenced_columns)。参照列の値そのものは build_row_source が作る
「ヘッダー名 -> 値」の辞書に全列が含まれるため、transformer がそのまま引ける。

前提と挙動:
- (csv_column_name, field_name) は一意。1つのCSV列が複数の内部項目に使われることは許す。
- 同じ field_name が複数列に定義されている場合、後勝ち(sort_order順の最後の定義)とする。
  フォーマット保存側で防ぐ前提であり、mapper は例外にしない。
- ヘッダー名の重複: 空でない同名ヘッダーが2つ以上ある場合、どの列を指すか決められない
  ため CsvFormatError とする(find_duplicate_headers / build_row_source)。
  空名のヘッダー列は対応付け対象外であり、重複しても無視する。
- 行がヘッダーより短い場合は不足分を空文字、長い場合は超過分を無視する。
- 将来の列番号指定(ヘッダーなしCSV)は、build_row_source を差し替えて
  「列番号の文字列 -> 値」の辞書を返す形で拡張できるよう、対応付けの入口を
  列識別子(str)に統一している。今回は実装しない。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.exceptions import CsvFormatError
from app.models.enums import CsvAmountMode, CsvFieldName
from app.schemas.csv_format import CsvFormatColumnRead, CsvFormatRead


@dataclass(frozen=True, slots=True)
class ColumnResolution:
    """ヘッダーと列マッピング定義の突き合わせ結果。"""

    missing_required: tuple[str, ...]  # 必須なのにCSVに無い列名(昇順)
    missing_optional: tuple[str, ...]  # 任意だがCSVに無い列名(昇順)
    unmapped_headers: tuple[str, ...]  # マッピングされていないCSVヘッダー(CSV内の順)
    missing_references: tuple[str, ...]  # transform_rule が参照するがCSVに無い列名(昇順)


def field_mappings(csv_format: CsvFormatRead) -> dict[CsvFieldName, CsvFormatColumnRead]:
    """内部項目名から列マッピングを引く辞書を作る。重複時は後勝ち。"""
    return {column.field_name: column for column in csv_format.columns}


def find_duplicate_headers(headers: Sequence[str]) -> tuple[str, ...]:
    """空でない重複ヘッダー名を昇順で返す。"""
    return tuple(sorted(name for name, count in Counter(headers).items() if name and count > 1))


def build_row_source(headers: Sequence[str], values: Sequence[str]) -> dict[str, str]:
    """1行を「ヘッダー名 -> 値」の辞書にする。

    ヘッダー名が重複している場合は CsvFormatError。空名の列は含めない。
    """
    duplicates = find_duplicate_headers(headers)
    if duplicates:
        raise CsvFormatError("CSVヘッダーに重複があります: " + ", ".join(duplicates))
    return {
        header: values[index] if index < len(values) else ""
        for index, header in enumerate(headers)
        if header
    }


def referenced_columns(column: CsvFormatColumnRead) -> tuple[str, ...]:
    """transform_rule が値の取得のために参照する他列名を返す(自列は含まない)。

    sign_by_column は column、combine_columns は columns を参照する。
    ルール不正は検証済みの前提であり、型が合わないものは無視する。
    """
    rule: Mapping[str, Any] | None = column.transform_rule
    if not rule:
        return ()
    rule_type = rule.get("type")
    if rule_type == "sign_by_column":
        ref = rule.get("column")
        return (ref.strip(),) if isinstance(ref, str) else ()
    if rule_type == "combine_columns":
        refs = rule.get("columns")
        if isinstance(refs, list):
            return tuple(str(name).strip() for name in refs)
    return ()


def resolve_columns(headers: Sequence[str], csv_format: CsvFormatRead) -> ColumnResolution:
    """必須列の欠落、任意列の欠落、未マップ列、参照列の欠落を検出する。"""
    present = set(headers)
    missing_required: set[str] = set()
    missing_optional: set[str] = set()
    missing_refs: set[str] = set()
    for column in csv_format.columns:
        if column.csv_column_name not in present:
            target = missing_required if column.is_required else missing_optional
            target.add(column.csv_column_name)
        missing_refs.update(name for name in referenced_columns(column) if name not in present)
    mapped = {column.csv_column_name for column in csv_format.columns}
    unmapped = tuple(header for header in headers if header and header not in mapped)
    return ColumnResolution(
        missing_required=tuple(sorted(missing_required)),
        missing_optional=tuple(sorted(missing_optional)),
        unmapped_headers=unmapped,
        missing_references=tuple(sorted(missing_refs)),
    )


def required_fields(amount_mode: CsvAmountMode) -> frozenset[CsvFieldName]:
    """金額方式ごとに、列マッピングで定義すべき内部項目を返す。

    DEBIT_CREDIT では amount を定義しない(debit_amount と credit_amount を使う)。
    """
    if amount_mode is CsvAmountMode.DEBIT_CREDIT:
        amounts = {CsvFieldName.DEBIT_AMOUNT, CsvFieldName.CREDIT_AMOUNT}
    else:
        amounts = {CsvFieldName.AMOUNT}
    return frozenset({CsvFieldName.TRANSACTION_DATE, *amounts})


def extract_raw_fields(
    source: Mapping[str, str],
    mappings: Mapping[CsvFieldName, CsvFormatColumnRead],
) -> dict[CsvFieldName, str]:
    """マッピングされた内部項目ごとに、変換前の生の値を取り出す。

    CSVに列が無い項目は空文字になる。金額方式との整合は検証側(P6-03)の責務。
    """
    return {field: source.get(column.csv_column_name, "") for field, column in mappings.items()}
