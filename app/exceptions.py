"""アプリケーション層で使用する業務例外。"""

from __future__ import annotations


class ApplicationError(Exception):
    """利用者向けに処理できる業務例外の基底クラス。"""


class ValidationError(ApplicationError):
    """入力値が業務上の検証条件を満たさない場合の例外。"""


class ImportBalanceConflictError(ValidationError):
    """CSV取込の残高が解析時から変わっている場合の例外(再取込が必要)。"""


class EntityNotFoundError(ApplicationError):
    """指定されたエンティティが存在しない場合の例外。"""


class DuplicateMasterError(ApplicationError):
    """一意であるべきマスタ値が重複した場合の例外。"""


class CsvFormatError(ApplicationError):
    """CSVフォーマットまたは列マッピングが不正な場合の例外。"""


class DuplicateTransactionError(ApplicationError):
    """重複キーに一致する明細が既に存在する場合の例外。"""


class ReferencedMasterError(ApplicationError):
    """参照中のマスタ・口座など、外部キーに反する操作の例外。"""


class TransferConsistencyError(ApplicationError):
    """振替ペアの整合性が取れない場合の例外。"""


class CsvRowError(ApplicationError):
    """CSVの行単位の変換・検証に失敗した場合の例外。"""


class BackupRestoreError(ApplicationError):
    """バックアップまたは復元に失敗した場合の例外。

    復元の途中で失敗した場合、退避済みファイル名を safety_backup_filename に持つ。
    """

    def __init__(self, message: str = "", *, safety_backup_filename: str | None = None) -> None:
        super().__init__(message)
        self.safety_backup_filename = safety_backup_filename
