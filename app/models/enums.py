"""モデルおよび将来のServiceで共有する列挙値。"""

from __future__ import annotations

from enum import StrEnum


class CategoryType(StrEnum):
    """カテゴリの収支区分。"""

    INCOME = "INCOME"
    EXPENSE = "EXPENSE"


class TransactionType(StrEnum):
    """取引区分。"""

    INCOME = "INCOME"
    EXPENSE = "EXPENSE"
    TRANSFER = "TRANSFER"


class TransactionStatus(StrEnum):
    """取引状態。"""

    CONFIRMED = "CONFIRMED"
    PENDING = "PENDING"


class CsvFieldName(StrEnum):
    """CSV列からマッピングできる内部項目名。"""

    TRANSACTION_DATE = "transaction_date"
    AMOUNT = "amount"
    DEBIT_AMOUNT = "debit_amount"
    CREDIT_AMOUNT = "credit_amount"
    MEMO = "memo"
    TRANSACTION_TYPE = "transaction_type"
    BALANCE = "balance"
    CURRENCY = "currency"


class CsvAmountMode(StrEnum):
    """CSVの金額列方式。"""

    SIGNED_SINGLE = "SIGNED_SINGLE"
    DEBIT_CREDIT = "DEBIT_CREDIT"


class CsvQuotingMode(StrEnum):
    """CSVの囲み方法。"""

    MINIMAL = "MINIMAL"
    ALL = "ALL"
    NONE = "NONE"


class CsvNegativeFormat(StrEnum):
    """CSVの負数表現。"""

    LEADING_MINUS = "LEADING_MINUS"
    TRAILING_MINUS = "TRAILING_MINUS"
    PARENTHESES = "PARENTHESES"


class CsvTransformType(StrEnum):
    """CSV変換ルールで許可する変換種別。

    Phase 1では変換処理を実装しない。将来のCSV変換層が、
    JSON内のtypeをこの列挙値と照合して使用する。
    """

    VALUE_MAP = "value_map"
    DATE_FORMAT = "date_format"
    REMOVE_CHARS = "remove_chars"
    SIGN_BY_COLUMN = "sign_by_column"
    COMBINE_COLUMNS = "combine_columns"
