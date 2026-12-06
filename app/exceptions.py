"""アプリケーション層で使用する業務例外。"""

from __future__ import annotations


class ApplicationError(Exception):
    """利用者向けに処理できる業務例外の基底クラス。"""


class ValidationError(ApplicationError):
    """入力値が業務上の検証条件を満たさない場合の例外。"""


class EntityNotFoundError(ApplicationError):
    """指定されたエンティティが存在しない場合の例外。"""


class DuplicateMasterError(ApplicationError):
    """一意であるべきマスタ値が重複した場合の例外。"""


class CsvFormatError(ApplicationError):
    """CSVフォーマットまたは列マッピングが不正な場合の例外。"""
