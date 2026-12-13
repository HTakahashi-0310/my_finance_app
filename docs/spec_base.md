# 口座管理アプリ 開発者向け最終設計書

- 文書種別: 開発者向け基本設計・詳細設計
- 対象: 初期リリース
- 実装支援モデル: Think Deeper
- 技術構成: Python / NiceGUI / SQLAlchemy / SQLite
- v3変更範囲: CSV構文設定、金額正規化、列マッピング、支出・収入2列方式、設定ガイドおよびプレビュー検証

---

## 1. 文書の目的

本書は、個人および2名程度の小規模利用を想定した、Windows上でローカル完結する口座管理アプリの実装基準を定める。

設計、データモデル、画面遷移、コンポーネント構成、CRUD、CSVインポート、実装フェーズを一つの文書にまとめ、実装時の判断のばらつきを抑えることを目的とする。

### 1.1 基本方針

- Windows上で完全ローカル動作する。
- データは単一のSQLiteファイルで管理する。
- UIはNiceGUI、ORMはSQLAlchemyを使用する。
- 口座番号、パスワード、認証情報は保持しない。
- CSVフォーマットはユーザーが追加・編集できるようにする。
- 金融機関ごとのCSV差異はコード分岐ではなく、CSV構文設定、金額正規化設定、列マッピングで吸収する。
- CSV構文設定と列値の変換ルールを分離し、通常利用ではJSON直接入力を必須にしない。
- 金額列は単一符号付き列方式と、支出金額・収入金額の2列方式に対応する。
- 収入、支出、登録口座間の振替を管理する。
- クレジットカード利用明細は初期リリースの管理対象外とし、銀行引落時点で支出計上する。
- 証券取引は利益・損失が確定した時点の金額のみ登録し、含み益・含み損は管理しない。
- 過剰設計を避けつつ、論理削除、階層カテゴリ、将来の口座種追加に対応可能な構成とする。

### 1.2 対象外

- クラウド同期
- マルチデバイス同時編集
- 外部金融APIとの自動連携
- クレジットカードの利用単位での債務管理
- 証券の保有銘柄、数量、取得単価、時価評価、含み損益の管理
- 外貨換算損益の自動計算
- ユーザー認証および権限管理

---

## 2. 技術スタック

|区分|採用技術|用途|
|---|---|---|
|言語|Python 3.x|アプリケーション全体|
|UI|NiceGUI|ローカルWeb UI|
|ORM|SQLAlchemy 2.x系を想定|モデル、クエリ、トランザクション管理|
|DB|SQLite|ローカル永続化|
|マイグレーション|Alembic導入を推奨|スキーマ変更管理|
|グラフ|Plotlyを想定|ダッシュボード表示|
|ログ|Python logging|アプリログ、例外、SQLログ|
|テスト|pytestを推奨|サービス、リポジトリ、CSV変換の検証|
|バージョン管理|Git|ソースおよび設計変更履歴|

> SQLAlchemy、NiceGUI等の具体的なバージョンは実装開始時に固定し、`requirements.txt` または `pyproject.toml` に記録する。

---

## 3. アーキテクチャ

### 3.1 レイヤー構成

```text
NiceGUI View / Component
        ↓
Application Service
        ↓
Repository
        ↓
SQLAlchemy Session / Model
        ↓
SQLite
```

### 3.2 各層の責務

|層|責務|禁止事項|
|---|---|---|
|View|入力受付、表示、UI状態管理、サービス呼出し|直接SQLを発行しない|
|Service|ユースケース、検証、複数Repositoryの協調、トランザクション境界|NiceGUIコンポーネントを操作しない|
|Repository|単一集約を中心とした永続化、検索|業務ルールを持ち込まない|
|Model|テーブル構造、リレーション、制約|画面固有ロジックを持ち込まない|
|Schema/DTO|画面とService間の値受渡し|DB Sessionを保持しない|

### 3.3 推奨ディレクトリ構成

```text
my_finance_app/
├── app/
│   ├── main.py
│   ├── layout.py
│   ├── database.py
│   ├── logger.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── master.py
│   │   ├── account.py
│   │   ├── transaction.py
│   │   └── csv_format.py
│   ├── schemas/
│   │   ├── account.py
│   │   ├── transaction.py
│   │   └── csv_import.py
│   ├── repositories/
│   │   ├── account_repository.py
│   │   ├── transaction_repository.py
│   │   ├── master_repository.py
│   │   └── csv_format_repository.py
│   ├── services/
│   │   ├── account_service.py
│   │   ├── transaction_service.py
│   │   ├── transfer_service.py
│   │   ├── csv_import_service.py
│   │   ├── dashboard_service.py
│   │   └── backup_service.py
│   ├── views/
│   │   ├── dashboard.py
│   │   ├── transactions.py
│   │   ├── bulk_edit.py
│   │   ├── accounts.py
│   │   ├── csv_import.py
│   │   └── settings/
│   │       ├── index.py
│   │       ├── categories.py
│   │       ├── owners.py
│   │       ├── account_types.py
│   │       ├── csv_formats.py
│   │       └── backup.py
│   ├── components/
│   │   ├── page_header.py
│   │   ├── data_table.py
│   │   ├── confirm_dialog.py
│   │   ├── transaction_form.py
│   │   └── notification.py
│   ├── csv/
│   │   ├── reader.py
│   │   ├── mapper.py
│   │   ├── transformer.py
│   │   └── validator.py
│   └── seed.py
├── tests/
│   ├── repositories/
│   ├── services/
│   └── csv/
├── data/
│   └── finance.db
├── logs/
│   └── app.log
├── alembic/
├── alembic.ini
├── requirements.txt
├── run.bat
└── README.md
```

---

## 4. データ設計

### 4.1 共通ルール

- 主キーはSQLiteの整数主キーとする。
- 金額は浮動小数点型を使用せず、`NUMERIC(15, 2)` とPythonの `Decimal` を使用する。
- 日時は初期リリースではローカル時刻で保存する。外部連携を追加する場合はUTC管理への移行を検討する。
- `created_at` と `updated_at` はアプリ側またはSQLAlchemyイベントで設定する。
- マスタは参照済みデータを壊さないため、原則として物理削除ではなく `is_active = false` による無効化を使用する。
- SQLiteの外部キー制約を接続時に有効化する。
- Enum相当値はPython EnumとDBのCHECK制約を併用する。

### 4.2 ER図

```mermaid
erDiagram
    ACCOUNT_TYPES ||--o{ ACCOUNTS : classifies
    OWNERS ||--o{ ACCOUNTS : owns
    CATEGORIES ||--o{ CATEGORIES : parent_of
    ACCOUNTS ||--o{ TRANSACTIONS : has
    CATEGORIES ||--o{ TRANSACTIONS : categorizes
    TRANSACTIONS o|--o| TRANSACTIONS : linked_transfer
    CSV_FORMATS ||--o{ CSV_FORMAT_COLUMNS : defines
    CSV_FORMATS ||--o{ CSV_IMPORT_HISTORIES : used_by
    ACCOUNTS ||--o{ CSV_IMPORT_HISTORIES : imports_into

    ACCOUNT_TYPES {
        int id PK
        string name UK
        int display_order
        bool is_active
        datetime created_at
        datetime updated_at
    }

    OWNERS {
        int id PK
        string name UK
        int display_order
        bool is_active
        datetime created_at
        datetime updated_at
    }

    CATEGORIES {
        int id PK
        string name
        string type
        int parent_id FK
        int display_order
        bool is_active
        datetime created_at
        datetime updated_at
    }

    ACCOUNTS {
        int id PK
        string name
        int account_type_id FK
        int owner_id FK
        decimal current_balance
        int display_order
        bool is_active
        datetime created_at
        datetime updated_at
    }

    TRANSACTIONS {
        int id PK
        int account_id FK
        int linked_transaction_id FK
        date transaction_date
        string type
        decimal amount
        int category_id FK
        string memo
        string status
        datetime created_at
        datetime updated_at
    }

    CSV_FORMATS {
        int id PK
        string name UK
        string description
        int header_row_no
        string delimiter
        string encoding
        string quote_char
        string quoting_mode
        string escape_char
        bool skip_initial_space
        string amount_mode
        string thousands_separator
        string decimal_separator
        text currency_symbols
        string negative_format
        bool is_active
        datetime created_at
        datetime updated_at
    }

    CSV_FORMAT_COLUMNS {
        int id PK
        int csv_format_id FK
        string csv_column_name
        string field_name
        text transform_rule
        bool is_required
        int sort_order
    }

    CSV_IMPORT_HISTORIES {
        int id PK
        int account_id FK
        int csv_format_id FK
        string file_name
        int import_count
        int skip_count
        int error_count
        datetime imported_at
    }
```

### 4.3 テーブル定義

#### 4.3.1 `account_types`

|列|型|Null|制約・既定値|説明|
|---|---|---|---|---|
|id|INTEGER|No|PK|口座種ID|
|name|VARCHAR(100)|No|UNIQUE|口座種名|
|display_order|INTEGER|No|default 0|表示順|
|is_active|BOOLEAN|No|default true|有効フラグ|
|created_at|DATETIME|No||作成日時|
|updated_at|DATETIME|No||更新日時|

初期値は「銀行口座」「証券口座」「現金・財布」「クレジットカード」「電子マネー」とする。クレジットカードと電子マネーは将来拡張用であり、初期リリースでは積極的な利用を想定しない。

#### 4.3.2 `owners`

|列|型|Null|制約・既定値|説明|
|---|---|---|---|---|
|id|INTEGER|No|PK|名義ID|
|name|VARCHAR(100)|No|UNIQUE|名義名|
|display_order|INTEGER|No|default 0|表示順|
|is_active|BOOLEAN|No|default true|有効フラグ|
|created_at|DATETIME|No||作成日時|
|updated_at|DATETIME|No||更新日時|

#### 4.3.3 `categories`

|列|型|Null|制約・既定値|説明|
|---|---|---|---|---|
|id|INTEGER|No|PK|カテゴリID|
|name|VARCHAR(100)|No||カテゴリ名|
|type|VARCHAR(20)|No|INCOME / EXPENSE|収支区分|
|parent_id|INTEGER|Yes|FK categories.id|親カテゴリ|
|display_order|INTEGER|No|default 0|表示順|
|is_active|BOOLEAN|No|default true|有効フラグ|
|created_at|DATETIME|No||作成日時|
|updated_at|DATETIME|No||更新日時|

制約:

- 同一階層・同一区分内の重複名称を防ぐため、`type, parent_id, name` の一意性をアプリ側で検証する。
- 親子で `type` が異なる登録は禁止する。
- 自身を親に設定すること、および循環参照を禁止する。
- 初期リリースでは任意階層を許容するが、UIは視認性のため2階層を基本表示とする。

#### 4.3.4 `accounts`

|列|型|Null|制約・既定値|説明|
|---|---|---|---|---|
|id|INTEGER|No|PK|口座ID|
|name|VARCHAR(200)|No||表示名|
|account_type_id|INTEGER|No|FK account_types.id|口座種|
|owner_id|INTEGER|No|FK owners.id|名義|
|current_balance|NUMERIC(15,2)|No|default 0|現在残高|
|display_order|INTEGER|No|default 0|表示順|
|is_active|BOOLEAN|No|default true|有効フラグ|
|created_at|DATETIME|No||作成日時|
|updated_at|DATETIME|No||更新日時|

総資産額は有効口座の `current_balance` 合計で算出する。残高は手動更新とCSV取込時更新の両方を許可する。

> `current_balance` は現時点の正値を保持するスナップショットである。取引履歴との不整合が起こり得るため、残高更新操作はログに記録し、CSV取込時は確認画面に更新前後の値を表示する。

#### 4.3.5 `transactions`

|列|型|Null|制約・既定値|説明|
|---|---|---|---|---|
|id|INTEGER|No|PK|明細ID|
|account_id|INTEGER|No|FK accounts.id|対象口座|
|linked_transaction_id|INTEGER|Yes|FK transactions.id, UNIQUE|振替相手明細|
|transaction_date|DATE|No||取引日|
|type|VARCHAR(20)|No|INCOME / EXPENSE / TRANSFER|取引区分|
|amount|NUMERIC(15,2)|No|0禁止|符号付き金額|
|category_id|INTEGER|Yes|FK categories.id|カテゴリ|
|memo|TEXT|No|default ''|摘要|
|status|VARCHAR(20)|No|default CONFIRMED|状態|
|created_at|DATETIME|No||作成日時|
|updated_at|DATETIME|No||更新日時|

金額の符号:

- `INCOME`: 正数
- `EXPENSE`: 負数
- `TRANSFER`: 出金側は負数、入金側は正数

業務制約:

- `TRANSFER` は必ず2明細を同一DBトランザクション内で生成する。
- 振替ペアは相互に `linked_transaction_id` を設定する。
- 振替元と振替先に同一口座を指定できない。
- 振替の2明細は絶対額、取引日、状態を一致させ、符号を反対にする。
- `TRANSFER` では原則 `category_id = NULL` とする。
- 収入にはINCOMEカテゴリ、支出にはEXPENSEカテゴリのみ指定可能とする。
- 振替の編集、削除は必ずペア単位で実行する。

重複判定:

```text
(account_id, transaction_date, amount, memo)
```

DB制約にも同じ複合一意制約を設定する。ただし、同一口座で同日・同額・同摘要の正当な複数取引を許可する必要が判明した場合は、将来 `source_fingerprint` または取込元取引IDへ移行する。初期実装では確認済み方針を優先する。

#### 4.3.6 `csv_formats`

CSVファイル全体の読取方法と金額正規化方式を保持する。CSV構文設定は列単位の変換ルールと分離する。

| 列 | 型 | Null | 制約・既定値 | 説明 |
|---|---|---:|---|---|
| id | INTEGER | No | PK | フォーマットID |
| name | VARCHAR(150) | No | UNIQUE | フォーマット名 |
| description | TEXT | Yes |  | 説明 |
| header_row_no | INTEGER | No | 0以上 | ヘッダー行番号 |
| delimiter | VARCHAR(10) | No | default `,` | 区切り文字。カンマ、タブ、セミコロン等 |
| encoding | VARCHAR(50) | No | 例 `UTF-8` / `CP932` | 文字コード |
| quote_char | VARCHAR(1) | Yes | default `"` | 囲み文字。囲みなしの場合はNULL |
| quoting_mode | VARCHAR(20) | No | `MINIMAL` / `ALL` / `NONE` | 囲み方法 |
| escape_char | VARCHAR(1) | Yes |  | エスケープ文字 |
| skip_initial_space | BOOLEAN | No | default false | 区切り文字直後の空白を無視するか |
| amount_mode | VARCHAR(20) | No | `SIGNED_SINGLE` / `DEBIT_CREDIT` | 金額列方式 |
| thousands_separator | VARCHAR(1) | Yes | 例 `,` / `.` / NULL | 桁区切り文字 |
| decimal_separator | VARCHAR(1) | No | default `.` | 小数点記号 |
| currency_symbols | TEXT | No | JSON配列。default `'[]'` | 除去対象の通貨記号。例 `["¥", "￥"]`。通貨記号がない場合は空配列 `[]` |
| negative_format | VARCHAR(20) | No | default `LEADING_MINUS` | 負数表現。先頭マイナス、末尾マイナス、括弧等 |
| is_active | BOOLEAN | No | default true | 有効フラグ |
| created_at | DATETIME | No |  | 作成日時 |
| updated_at | DATETIME | No |  | 更新日時 |

制約:
- `quote_char` と `escape_char` は設定する場合1文字とする。
- `quoting_mode = NONE` の場合は `quote_char = NULL` を許可する。
- `delimiter`、`quote_char`、`escape_char` の組合せはCSV readerが解釈可能であることをServiceで検証する。
- `amount_mode = SIGNED_SINGLE` の場合は内部項目 `amount` を1列だけ定義する。
- `amount_mode = DEBIT_CREDIT` の場合は内部項目 `debit_amount` と `credit_amount` を各1列定義し、`amount` は定義しない。
- 桁区切り、小数点、通貨記号、負数表現はフォーマット単位の金額正規化設定とし、列ごとの自由記述JSONへ重複登録しない。
- `currency_symbols` は任意コードではなく文字列配列だけを許可する。

#### 4.3.7 `csv_format_columns`

| 列 | 型 | Null | 制約・既定値 | 説明 |
|---|---|---:|---|---|
| id | INTEGER | No | PK | 列マッピングID |
| csv_format_id | INTEGER | No | FK csv_formats.id | 親フォーマット |
| csv_column_name | VARCHAR(200) | No |  | CSV列名 |
| field_name | VARCHAR(50) | No | CHECK制約 | 内部項目名 |
| transform_rule | TEXT | Yes | 許可済みJSON | 列固有の変換ルール |
| is_required | BOOLEAN | No | default false | CSV上の必須列 |
| sort_order | INTEGER | No | default 0 | 表示順 |

許可する `field_name`:
- `transaction_date`
- `amount`: 単一金額列方式の符号付き金額
- `debit_amount`: 支払金額、出金額、引出額等の支出側金額
- `credit_amount`: 預り金額、入金額等の収入側金額
- `memo`
- `transaction_type`
- `balance`
- `currency`

必須内部項目:
- 全方式共通で `transaction_date` を必須とする。
- `amount_mode = SIGNED_SINGLE` では `amount` を必須とする。
- `amount_mode = DEBIT_CREDIT` では `debit_amount` と `credit_amount` を必須とする。
- `memo` がない場合は空文字に正規化する。
- `DEBIT_CREDIT` 方式では値が入っている金額列から取引区分を決定できるため、`transaction_type` の列マッピングは必須としない。

`transform_rule`:
- 任意コードを実行する式ではなく、許可された変換種別とパラメータだけを持つJSONとする。
- 通常画面では変換種別ごとのフォームから生成し、JSON直接入力を必須にしない。
- JSON表示・編集は詳細設定とし、Serviceでスキーマ検証してから保存する。

初期変換種別:
- `value_map`: CSV値と登録値の対応。取引区分では `INCOME` / `EXPENSE` / `TRANSFER` だけを出力値として許可する。
- `date_format`: 入力日付書式を指定する。
- `remove_chars`: 列固有の固定文字を除去する。金額共通の桁区切り・通貨記号は `csv_formats` の設定を優先する。
- `sign_by_column`: 別列の値から単一金額列の符号または取引区分を決定する。
- `combine_columns`: 複数列を摘要等へ結合する。

`value_map` の例:

```json
{
  "type": "value_map",
  "mapping": {
    "入金": "INCOME",
    "支払": "EXPENSE",
    "振替": "TRANSFER"
  },
  "unknown_value": "error"
}
```

同一フォーマット内で `(csv_column_name, field_name)` を一意とする。

#### 4.3.8 `csv_import_histories`

|列|型|Null|制約・既定値|説明|
|---|---|---|---|---|
|id|INTEGER|No|PK|取込履歴ID|
|account_id|INTEGER|No|FK accounts.id|取込先口座|
|csv_format_id|INTEGER|No|FK csv_formats.id|使用フォーマット|
|file_name|VARCHAR(255)|No||元ファイル名|
|import_count|INTEGER|No|default 0|登録件数|
|skip_count|INTEGER|No|default 0|重複等の除外件数|
|error_count|INTEGER|No|default 0|エラー件数|
|imported_at|DATETIME|No||取込日時|

CSV本体はDBに保存しない。取込に失敗して全体をロールバックした場合は、アプリログに失敗内容を記録し、成功履歴としては登録しない。

### 4.4 証券口座の設計メモ

- 証券口座は口座種として登録可能にする。
- 初期リリースでは保有銘柄、数量、取得単価、評価額、含み益、含み損、時価推移を管理しない。
- 売却益、配当金等の確定利益は `INCOME` として登録する。
- 売却損等の確定損失は `EXPENSE` として登録する。
- 評価額の変化だけでは取引を生成しない。
- 現方針では `account_balance_histories` または `account_snapshots` は作成しない。
- 将来、時価評価を管理する場合は証券専用テーブルを追加し、既存 `transactions` の意味を変更しない。

---

## 5. SQLAlchemyモデル定義案

以下は実装方針を示す骨格であり、ファイル分割後も同等の定義を維持する。

```python
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class TransactionType(StrEnum):
    INCOME = "INCOME"
    EXPENSE = "EXPENSE"
    TRANSFER = "TRANSFER"


class TransactionStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    PENDING = "PENDING"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now, nullable=False
    )


class AccountType(TimestampMixin, Base):
    __tablename__ = "account_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    accounts: Mapped[list[Account]] = relationship(back_populates="account_type")


class Owner(TimestampMixin, Base):
    __tablename__ = "owners"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    accounts: Mapped[list[Account]] = relationship(back_populates="owner")


class Category(TimestampMixin, Base):
    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint("type IN ('INCOME', 'EXPENSE')", name="ck_category_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), nullable=True
    )
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    parent: Mapped[Category | None] = relationship(
        remote_side=lambda: Category.id, back_populates="children"
    )
    children: Mapped[list[Category]] = relationship(back_populates="parent")
    transactions: Mapped[list[Transaction]] = relationship(back_populates="category")


class Account(TimestampMixin, Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    account_type_id: Mapped[int] = mapped_column(
        ForeignKey("account_types.id", ondelete="RESTRICT"), nullable=False
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owners.id", ondelete="RESTRICT"), nullable=False
    )
    current_balance: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    account_type: Mapped[AccountType] = relationship(back_populates="accounts")
    owner: Mapped[Owner] = relationship(back_populates="accounts")
    transactions: Mapped[list[Transaction]] = relationship(back_populates="account")
    import_histories: Mapped[list[CsvImportHistory]] = relationship(
        back_populates="account"
    )


class Transaction(TimestampMixin, Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "transaction_date",
            "amount",
            "memo",
            name="uq_transaction_duplicate",
        ),
        UniqueConstraint(
            "linked_transaction_id", name="uq_transaction_linked_transaction"
        ),
        CheckConstraint("amount <> 0", name="ck_transaction_amount_nonzero"),
        CheckConstraint(
            "type IN ('INCOME', 'EXPENSE', 'TRANSFER')",
            name="ck_transaction_type",
        ),
        CheckConstraint(
            "status IN ('CONFIRMED', 'PENDING')",
            name="ck_transaction_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False
    )
    linked_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=True
    )
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), nullable=True
    )
    memo: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=TransactionStatus.CONFIRMED.value, nullable=False
    )

    account: Mapped[Account] = relationship(back_populates="transactions")
    category: Mapped[Category | None] = relationship(back_populates="transactions")
    linked_transaction: Mapped[Transaction | None] = relationship(
        remote_side=lambda: Transaction.id,
        uselist=False,
        post_update=True,
    )


class CsvFormat(TimestampMixin, Base):
    __tablename__ = "csv_formats"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    header_row_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    delimiter: Mapped[str] = mapped_column(String(10), default=",", nullable=False)
    encoding: Mapped[str] = mapped_column(String(50), nullable=False)
    quote_char: Mapped[str | None] = mapped_column(String(1), default='"')
    quoting_mode: Mapped[str] = mapped_column(String(20), default="MINIMAL", nullable=False)
    escape_char: Mapped[str | None] = mapped_column(String(1))
    skip_initial_space: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    amount_mode: Mapped[str] = mapped_column(
        String(20), default="SIGNED_SINGLE", nullable=False
    )
    thousands_separator: Mapped[str | None] = mapped_column(String(1), default=",")
    decimal_separator: Mapped[str] = mapped_column(String(1), default=".", nullable=False)
    currency_symbols: Mapped[str] = mapped_column(
        Text, default="[]", server_default=text("'[]'"), nullable=False
    )
    negative_format: Mapped[str] = mapped_column(
        String(20), default="LEADING_MINUS", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    columns: Mapped[list[CsvFormatColumn]] = relationship(
        back_populates="csv_format",
        cascade="all, delete-orphan",
        order_by="CsvFormatColumn.sort_order",
    )
    import_histories: Mapped[list[CsvImportHistory]] = relationship(
        back_populates="csv_format"
    )
class CsvFormatColumn(Base):
    __tablename__ = "csv_format_columns"
    __table_args__ = (
        UniqueConstraint(
            "csv_format_id",
            "csv_column_name",
            "field_name",
            name="uq_csv_mapping",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    csv_format_id: Mapped[int] = mapped_column(
        ForeignKey("csv_formats.id", ondelete="CASCADE"), nullable=False
    )
    csv_column_name: Mapped[str] = mapped_column(String(200), nullable=False)
    field_name: Mapped[str] = mapped_column(String(50), nullable=False)
    transform_rule: Mapped[str | None] = mapped_column(Text)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    csv_format: Mapped[CsvFormat] = relationship(back_populates="columns")


class CsvImportHistory(Base):
    __tablename__ = "csv_import_histories"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False
    )
    csv_format_id: Mapped[int] = mapped_column(
        ForeignKey("csv_formats.id", ondelete="RESTRICT"), nullable=False
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    import_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skip_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False
    )

    account: Mapped[Account] = relationship(back_populates="import_histories")
    csv_format: Mapped[CsvFormat] = relationship(back_populates="import_histories")
```

### 5.1 モデル実装上の注意

- 自己参照する振替ペアは2件をflushした後、相互IDを設定して再flushする。
- `linked_transaction_id` の整合性はDB制約だけでは十分でないため、Service層で検証する。
- SQLiteで外部キーを有効化するため、接続イベントで `PRAGMA foreign_keys=ON` を実行する。
- SQLiteの型特性を踏まえ、金額は必ず `Decimal` に正規化してServiceへ渡す。
- モデルを1ファイルに置く場合も、責務ごとにセクションを分け、循環importを避ける。
- `CsvFormat` のCSV構文設定はPythonのCSV readerへ渡す値へ変換し、列変換ロジックと混在させない。
- `CsvFormatColumn.field_name` のCHECK制約へ `debit_amount` と `credit_amount` を追加する。
- v2からv3への移行はAlembicで既存フォーマットへ安全な既定値を補完する。

---

## 6. 画面設計と画面遷移

### 6.1 画面一覧

|画面|パス|主な責務|
|---|---|---|
|ダッシュボード|`/`|総資産、月次収支、カテゴリ別集計、推移|
|明細一覧|`/transactions`|検索、絞込み、個別編集、削除|
|明細一括編集|`/bulk-edit`|複数明細の入力、編集、一括保存|
|口座管理|`/accounts`|口座CRUD、残高手動更新|
|CSVインポート|`/import`|フォーマット選択、アップロード、プレビュー|
|設定トップ|`/settings`|設定メニュー|
|カテゴリ管理|`/settings/categories`|カテゴリ階層CRUD|
|名義管理|`/settings/owners`|名義CRUD|
|口座種管理|`/settings/account-types`|口座種CRUD|
|CSVフォーマット管理|`/settings/csv-formats`|フォーマットおよび列マッピングCRUD|
|バックアップ|`/settings/backup`|SQLiteバックアップ、復元|

### 6.2 画面遷移図

```mermaid
flowchart TD
    D[ダッシュボード] --> T[明細一覧]
    D --> B[明細一括編集]
    D --> A[口座管理]
    D --> I[CSVインポート]
    D --> S[設定トップ]

    T --> TE[明細編集ダイアログ]
    T --> TD[明細削除確認]
    T --> B

    B --> BS[入力検証・一括保存]

    A --> AE[口座登録・編集ダイアログ]
    A --> AB[残高手動更新ダイアログ]

    I --> IF[フォーマット・口座選択]
    IF --> IU[CSVアップロード]
    IU --> IP[解析・プレビュー]
    IP --> B

    S --> SC[カテゴリ管理]
    S --> SO[名義管理]
    S --> ST[口座種管理]
    S --> SF[CSVフォーマット管理]
    S --> SB[バックアップ]
```

### 6.3 CSVインポートから一括編集への受渡し

- CSV解析結果はDB保存前のDTOリストとして保持する。
- 一括編集画面へは、サーバー側の一時状態または画面状態として渡す。
- アプリ再起動をまたぐ一時保存は初期リリースでは行わない。
- 画面離脱時には未保存データが破棄される旨を警告する。
- 保存完了後、一時状態を破棄する。

---

## 7. NiceGUIコンポーネント構成

### 7.1 共通レイアウト

`layout.py` が以下を提供する。

- ヘッダー
- 左サイドバー
- 現在画面の選択状態
- メインコンテンツ領域
- ページタイトル
- 共通通知領域

### 7.2 共通コンポーネント

|コンポーネント|責務|
|---|---|
|`page_header`|タイトル、説明、主要アクション|
|`data_table`|一覧、空状態、ローディング、行操作|
|`confirm_dialog`|削除、復元等の確認|
|`transaction_form`|取引区分に応じた項目切替|
|`money_input`|Decimal変換、桁区切り、負数制御|
|`category_selector`|収入・支出に応じたカテゴリ絞込み|
|`account_selector`|有効な口座の選択|
|`notification`|成功、警告、エラー表示|

### 7.3 画面別構成

#### ダッシュボード

- KPIカード: 総資産、当月収入、当月支出、当月収支
- 口座別残高カードまたは一覧
- 月次収支推移グラフ
- カテゴリ別支出グラフ
- 期間フィルター

#### 明細一覧

- 口座、期間、区分、カテゴリ、キーワードのフィルター
- ページングまたは表示件数制限
- 明細テーブル
- 編集ダイアログ
- 削除確認ダイアログ
- 振替明細にはペアであることを示す表示

#### 明細一括編集

- 対象口座表示
- 行追加、先頭追加、途中挿入、削除
- セル単位の入力エラー表示
- 新規行、変更行、削除予定行の状態表示
- 保存前サマリー
- 一括保存ボタン

#### 口座管理

- 口座一覧
- 新規登録、編集、無効化
- 残高手動更新
- 登録明細数表示
- 明細が存在する口座は物理削除しない

#### CSVインポート
- CSVフォーマット選択
- 取込先口座選択
- ファイルアップロード
- ヘッダー、必須列、CSV構文設定の検証結果
- サンプル行による構文解析・金額正規化プレビュー
- 正常、重複、エラーの行別状態
- CSV残高が存在する場合の残高更新選択
- 一括編集画面への遷移

#### CSVフォーマット管理
- 基本設定として文字コード、区切り文字、ヘッダー行、囲み文字、囲み方法、エスケープ文字、区切り後空白の扱いを設定する。
- 金額設定として単一金額列方式または支出・収入2列方式を選択する。
- 桁区切り、小数点記号、通貨記号、負数表現をフォームで設定する。
- 列マッピングは内部項目ごとの専用フォームで登録する。
- 取引区分の値マッピングはCSV値と登録値の対応表として編集する。
- 変換ルールJSONは詳細設定に表示し、通常操作では直接記入を必須にしない。
- 保存前またはサンプルCSV選択時に、ヘッダー認識、列分割、日付、金額、取引区分のプレビューを表示する。

#### 設定

3カラム集約画面を廃止し、管理対象ごとの独立画面に分割する。設定トップはカードまたはリスト形式で各管理画面へ遷移させる。

### 7.4 UI状態と例外表示

- Service例外をViewで捕捉し、利用者向け文言へ変換する。
- DB例外やスタックトレースをそのまま画面表示しない。
- 保存ボタンは処理中に無効化し、二重送信を防ぐ。
- 削除や復元など不可逆性のある操作には確認ダイアログを使用する。
- 空一覧、読込中、エラー、正常表示を明確に分ける。

---

## 8. CRUD実装方針

### 8.1 共通方針

- ViewはServiceのみを呼び出す。
- Serviceの公開メソッドをユースケース単位にする。
- Sessionのcommit/rollbackはService層のトランザクション境界で制御する。
- Repositoryは原則としてcommitしない。必要に応じてflushする。
- 入力値はDTOまたは明示的な引数で受け渡す。
- 一意制約違反など予測可能なDB例外は業務例外へ変換する。

### 8.2 マスタCRUD

- 一覧は `is_active` を選択的に含められるようにする。
- 参照済みマスタの削除要求は無効化として扱う。
- 名称変更は既存明細の参照を維持する。
- カテゴリ無効化時、子カテゴリが有効なら警告または一括無効化選択を表示する。
- カテゴリの区分変更は、参照明細が存在する場合は原則禁止する。

### 8.3 口座CRUD

- 登録時に有効な口座種と名義のみ選択できる。
- 口座名の重複は許容するが、一覧で名義と口座種を併記する。
- 明細がある口座は物理削除せず無効化する。
- 残高手動更新は確認ダイアログで更新前後を表示する。
- 残高更新操作は少なくともアプリログへ記録する。

### 8.4 明細CRUD

- `INCOME`、`EXPENSE` は単一明細で登録する。
- `TRANSFER` は `TransferService` でペア作成する。
- 振替ペアの片側だけの編集、削除は禁止する。
- 区分変更で通常明細と振替を相互変換する場合は、単純更新ではなく既存削除と新規作成に相当する専用処理とする。
- 削除後の口座残高自動補正は初期リリースでは行わない。`current_balance` は現在値として独立して管理する。

### 8.5 一括保存

1. 全行をDTOへ変換する。
2. 行単位の必須、型、区分、カテゴリ、金額符号を検証する。
3. 全行が妥当な場合のみDBトランザクションを開始する。
4. 追加、更新、削除を適用する。
5. 振替はペア単位で検証・保存する。
6. 1件でも失敗した場合は全体をrollbackする。
7. 成功後に画面状態を再読込する。

### 8.6 バックアップ・復元

- バックアップはSQLiteファイルのコピーとして提供する。
- 書込み中のコピーを避けるため、DB接続状態とトランザクションを考慮する。
- 復元前に現在DBを自動バックアップする。
- 復元ファイルがSQLite DBとして開けることと、必要テーブルが存在することを検証する。
- 復元完了後はアプリ再起動を要求する方針とする。

---

## 9. CSVインポート設計

### 9.1 処理責務

| モジュール | 責務 |
|---|---|
| reader | 文字コード、区切り、ヘッダー行、囲み文字、囲み方法、エスケープ、空白設定に従いCSVを読み込む |
| mapper | CSV列を `amount`、`debit_amount`、`credit_amount` 等の内部項目へ対応付ける |
| transformer | 日付、金額、区分、摘要を正規化し、単一金額列方式または支出・収入2列方式を統一DTOへ変換する |
| validator | CSV構文、必須列、型、値域、金額列の排他条件、重複を検証する |
| service | 設定プレビュー、画面用DTO生成、一括保存、履歴登録、残高更新を統括する |

CSV readerはCSV構文設定だけを担当し、桁区切り除去や取引区分変換を行わない。数値・業務値の変換はtransformerが担当する。

### 9.2 CSVインポート処理シーケンス図

```mermaid
sequenceDiagram
    actor User as ユーザー
    participant View as CSVインポート画面
    participant Service as CsvImportService
    participant FormatRepo as CsvFormatRepository
    participant Reader as CsvReader
    participant Transformer as CsvMapper/Transformer
    participant TxRepo as TransactionRepository
    participant DB as SQLite
    participant Bulk as 一括編集画面
    User->>View: フォーマット・口座・CSVを指定
    View->>Service: preview(format_id, account_id, file)
    Service->>FormatRepo: CSV構文・金額設定・列定義を取得
    FormatRepo->>DB: SELECT
    DB-->>FormatRepo: 定義
    FormatRepo-->>Service: 定義
    Service->>Reader: CSV構文設定で読込
    Reader-->>Service: ヘッダー・CSV行
    Service->>Transformer: 列マッピング・型変換・金額正規化
    Transformer-->>Service: 取込候補DTO / 行エラー
    Service->>TxRepo: 重複候補を照会
    TxRepo->>DB: SELECT
    DB-->>TxRepo: 既存明細
    TxRepo-->>Service: 重複判定結果
    Service-->>View: 構文・正規化・正常・重複・エラーのプレビュー
    User->>View: 一括編集へ進む
    View->>Bulk: 取込候補DTOを受渡し
    User->>Bulk: 修正して保存
    Bulk->>Service: import_transactions(dto_list, balance_option)
    Service->>DB: BEGIN
    Service->>TxRepo: 明細を一括登録
    TxRepo->>DB: INSERT
    opt CSVに残高があり更新を選択
        Service->>DB: accounts.current_balanceを更新
    end
    Service->>DB: csv_import_historiesを登録
    Service->>DB: COMMIT
    Service-->>Bulk: 登録・除外件数
    Bulk-->>User: 完了通知
```

### 9.3 CSV構文設定
- `delimiter`、`quote_char`、`quoting_mode`、`escape_char`、`skip_initial_space` はreaderへ渡す。
- 囲み文字は列値から削除する変換ルールではなく、CSVの列境界を解釈する構文設定とする。
- カンマを含む金額や摘要が囲まれている場合も、readerの解析後は1列の文字列としてtransformerへ渡す。
- ファイルは `newline=''` 相当で読み込み、改行処理をCSV readerへ委ねる。
- 構文設定が矛盾する場合はフォーマット保存時またはプレビュー開始前に `CsvFormatError` とする。

### 9.4 金額正規化

#### 9.4.1 単一金額列方式
- `amount_mode = SIGNED_SINGLE` を使用する。
- 内部項目 `amount` を1列マッピングする。
- 桁区切り、通貨記号、小数点記号、負数表現をフォーマット設定に従って `Decimal` へ変換する。
- CSVの符号または `sign_by_column` の結果から `INCOME` / `EXPENSE` を決める。
- `transaction_type` がマッピングされている場合は、金額符号との矛盾を行エラーとする。

#### 9.4.2 支出・収入2列方式
- `amount_mode = DEBIT_CREDIT` を使用する。
- `debit_amount` と `credit_amount` を各1列マッピングする。
- 支払金額、出金額、引出額等を `debit_amount`、預り金額、入金額等を `credit_amount` として扱う。
- `debit_amount` だけに非空値がある場合は `EXPENSE`、登録金額は負数とする。
- `credit_amount` だけに非空値がある場合は `INCOME`、登録金額は正数とする。
- 両列に非空値がある行は自動差引せず行エラーとする。
- 両列が空の行は金額不明として行エラーとする。
- 空欄と数値0を区別し、0は値ありとして解析した後、取引金額0禁止の検証で行エラーとする。
- `transaction_type` 列は不要とする。定義されている場合は、自動判定結果との不一致を行エラーとする。

### 9.5 値マッピングと変換ルール
- 取引区分の値マッピングは表形式UIでCSV値と `INCOME` / `EXPENSE` / `TRANSFER` を対応付ける。
- 未登録値の扱いは初期値を `error` とし、勝手な既定区分へ変換しない。
- 金額共通設定はフォーマット単位で管理し、列変換JSONには重複登録しない。
- JSON直接編集は詳細設定に限定し、許可されたキー・型・変換種別をServiceで検証する。
- `eval`、`exec`、動的import、任意関数呼出しは使用しない。

### 9.6 プレビューとガイド
- フォーマット設定画面に各項目の説明、代表例、入力例を表示する。
- サンプルCSVからヘッダーと数行を読み込み、列分割結果を表示する。
- 元値、正規化後の日付、金額、区分、摘要、行エラーを並べて表示する。
- 金額の符号と取引区分が期待と一致することを保存・取込前に確認できるようにする。
- サンプルデータは設定確認にのみ使用し、明細テーブルへ保存しない。

### 9.7 検証ルール
- ファイルサイズ上限を設定し、過大ファイルを拒否する。
- ヘッダー行が存在することを確認する。
- 必須として定義したCSV列が存在することを確認する。
- 日付、金額を内部型へ変換できない行はエラーとする。
- 金額0はエラーとする。
- 金額方式と列マッピングの組合せが9.4の規則を満たすことを確認する。
- 口座はアップロード前またはプレビュー前に必須選択とする。
- 重複行は初期状態で取込対象外とし、理由を表示する。
- CSV由来の振替自動判定は初期リリースでは行わない。必要な場合は一括編集画面で振替に変更する。ただし明示的な取引区分値マッピングで `TRANSFER` が指定された場合はプレビュー上で区分候補として表示し、保存前に振替先を要求する。
- CSV内の残高列を利用する場合は、採用する行と更新後残高をプレビューに明示する。

### 9.8 原子性
- 明細登録、口座残高更新、取込履歴登録を1つのDBトランザクションで実行する。
- 途中失敗時はすべてrollbackする。
- CSV構文、変換、金額列排他、画面上の行エラーはDBトランザクション開始前に可能な限り検出する。

### 10.1 総資産

```sql
SELECT COALESCE(SUM(current_balance), 0)
FROM accounts
WHERE is_active = 1;
```

### 10.2 月次収支

- `INCOME` の合計
- `EXPENSE` の絶対値合計
- 収支差額は `INCOME + EXPENSE` として算出する。EXPENSEは負数で保持する。
- `TRANSFER` は収支集計から除外する。

### 10.3 資産推移

初期リリースでは、現在残高と登録済み明細を用いて過去方向へ逆算する方式を採用できる。ただし、手動残高更新や欠落取引があると過去残高は実残高と一致しない可能性があるため、画面上では「登録明細からの推計」であることを明示する。

履歴スナップショットテーブルは初期リリースでは追加しない。

---

## 11. ログ、エラー処理、バックアップ

### 11.1 ログ

- アプリ起動、終了
- DB初期化、マイグレーション
- CRUDの成功・失敗
- 振替ペアの作成・更新・削除
- CSV取込開始、完了、件数、失敗理由
- 残高手動更新の口座ID、更新前後
- バックアップ、復元
- 未処理例外

機密情報やCSV全行はログへ出力しない。

### 11.2 エラー分類

- `ValidationError`: 入力不備
- `DuplicateTransactionError`: 重複明細
- `ReferencedMasterError`: 参照中マスタの削除
- `TransferConsistencyError`: 振替ペア不整合
- `CsvFormatError`: フォーマット・列定義不備
- `CsvRowError`: 行単位の変換不備
- `BackupRestoreError`: バックアップ・復元失敗

### 11.3 DBバックアップ

- バックアップ先とファイル名を明示する。
- 復元前の自動退避を必須とする。
- GitにはDBファイルおよびバックアップを含めない。
- バックアップ先は `data/backups/`。環境変数 `FINANCE_BACKUP_DIR` で変更できる。
- ファイル名は、手動バックアップが `finance_backup_YYYYMMDD_HHMMSS.db`、復元前の自動退避が `finance_before_restore_YYYYMMDD_HHMMSS.db`。
- 世代は自動削除しない。バックアップ実行時、保存先のバックアップが今回の分を含めて4件以上あれば、その件数を利用者に通知する。数えるのは手動と自動退避の両方。
- 取得は、画面からの手動操作と復元前の自動退避のみ。復元対象は保存先フォルダの一覧から選ぶ。
- 取得・書き戻しは SQLite backup API を使う。復元前に、アプリより新しいスキーマでないことも検証する。

---

## 12. テスト方針

### 12.1 単体テスト

- 金額符号の検証
- カテゴリ区分の一致
- カテゴリ循環参照の拒否
- 振替ペア生成、更新、削除
- CSVの日付、金額、区分変換
- CSV構文設定による区切り・囲み文字・エスケープの解析
- 桁区切り、小数点、通貨記号、負数表現の正規化
- 単一金額列方式の符号検証
- 支出・収入2列方式の片側入力、両側入力、両側空欄、0金額
- 取引区分値マッピングと未知値拒否
- CSV必須列不足
- CSV重複判定
- 残高更新

### 12.2 Repositoryテスト

- CRUD
- 論理無効化
- 複合一意制約
- 外部キー制約
- eager loadingの確認

### 12.3 結合テスト

- CSV構文・金額設定のサンプルプレビュー
- 単一金額列および支出・収入2列方式のCSVプレビューから保存まで
- 一括編集の全件rollback
- 振替ペア保存時のrollback
- DBバックアップと復元検証
- ダッシュボード集計で振替が除外されること

### 12.4 受入条件の例

- CSVフォーマットを画面から追加し、コード修正なしで取込できる。
- 囲み文字を含むCSVと、支出・収入が別列の銀行CSVを設定だけで正規化できる。
- JSONを直接記入せずに取引区分の値マッピングと基本的な金額正規化を設定できる。
- 重複明細はDB登録されず、プレビューで識別できる。
- 振替を1回登録すると2口座に対応明細が生成される。
- 振替を編集・削除するとペア両方へ反映される。
- 有効口座の残高合計がダッシュボード総資産と一致する。
- 含み損益は登録・集計されない。

---

## 13. 実装優先順位

### Phase 0: 開発基準の固定

- 依存バージョン固定
- coding style、型チェック、テスト実行方法の決定
- Git除外設定
- Alembic導入判断と初期化

完了条件:

- 新規環境でアプリとテストを起動できる。

### Phase 1: DB基盤とモデル

- Base、Session、SQLite外部キー有効化
- 全モデル、Enum、制約
- 初期マイグレーション
- seed
- Repository基盤

完了条件:

- 空DB作成、seed、主要制約のテストが成功する。

### Phase 2: 設定・マスタ管理
- 設定トップ
- 口座種、名義、カテゴリCRUD
- カテゴリ階層
- CSVフォーマットおよび列マッピングCRUD
- CSV構文設定と金額正規化設定
- 単一金額列方式と支出・収入2列方式の設定
- 変換種別ごとのフォーム、取引区分値マッピング、詳細JSON表示
- サンプルCSVによる構文・正規化プレビュー

完了条件:
- UIから全マスタを登録、編集、無効化できる。
- JSON直接入力を必須とせず、CSV構文と金額方式を設定できる。
- 支出・収入2列方式の必須列と排他条件を保存前に検証できる。

### Phase 3: 口座管理

- 口座一覧、登録、編集、無効化
- 残高手動更新
- 口座別明細件数

完了条件:

- 口座CRUDと残高更新がService経由で動作する。

### Phase 4: 明細管理と振替

- 明細一覧、フィルター、検索
- 収入・支出の登録、編集、削除
- 振替ペアの登録、編集、削除
- 重複制約

完了条件:

- 全取引区分を安全に操作でき、振替ペアの不整合が生じない。

### Phase 5: 明細一括編集

- 行追加、先頭追加、途中挿入、削除
- 行検証と一括rollback
- 保存結果表示

完了条件:

- 複数行を一括保存でき、1件の失敗で全件rollbackされる。

### Phase 6: CSVインポート
- reader、mapper、transformer、validator
- CSV構文設定を使用した解析
- 単一金額列方式と支出・収入2列方式の正規化
- プレビュー
- 重複検知
- 一括編集への受渡し
- 明細、残高、取込履歴の原子的保存

完了条件:
- ユーザー定義フォーマットで取込でき、エラー行と重複行を識別できる。
- 支払金額・預り金額が別列のCSVを、支出は負数、収入は正数へ正規化できる。
- 両金額列入力、両金額列空欄、0金額、未知の区分値を取込前に検出できる。

### Phase 7: ダッシュボード

- 総資産
- 月次収支
- カテゴリ別集計
- 推計資産推移

完了条件:

- 振替を収支から除外し、口座残高と明細から各指標を表示できる。

### Phase 8: バックアップ、品質向上、リリース準備

- DBバックアップ・復元
- ログ整備
- 例外メッセージ統一
- 結合テスト
- Windows起動手順、run.bat、README

完了条件:

- 新規Windows環境で手順に従って起動でき、バックアップと復元を検証できる。

---

## 14. 実装時のThink Deeper利用方針

実装支援モデルはThink Deeperを使用する。

特に次の作業で、設計書との整合性確認を明示的に依頼する。

- SQLAlchemyモデルとDB制約の実装
- 自己参照リレーションを使う振替ペア処理
- CSV変換ルールと入力検証
- ServiceとRepositoryの責務分離
- 一括保存のトランザクション境界
- NiceGUIの状態管理と画面遷移
- 既存コード変更時の影響分析
- テストケースの不足確認

実装依頼はPhase単位、可能であれば1ユースケース単位に分ける。各依頼には以下を含める。

1. 対象Phaseと完了条件
2. 変更対象ファイル
3. 守るべきDB・業務制約
4. 既存実装との互換性
5. 必要なテスト
6. 実装後の自己レビュー項目

---

## 15. 実装開始前チェックリスト

- [ ] Pythonおよび主要依存バージョンを固定した
- [ ] SQLite外部キー有効化を実装した
- [ ] Alembicの利用方針を確定した
- [ ] 金額を全レイヤーでDecimalとして扱う
- [ ] `transactions.date` を `transaction_date` に統一した
- [ ] 振替の符号、ペア作成、更新、削除規則をテスト化した
- [ ] CSV変換ルールで任意コードを実行しない
- [ ] CSV構文設定と値変換ルールを分離した
- [ ] 単一金額列方式と支出・収入2列方式の制約をテスト化した
- [ ] 囲み文字、桁区切り、小数点、通貨記号、負数表現のプレビューを用意した
- [ ] 通常画面でJSON直接入力を必須にしない
- [ ] 重複制約の制約名とエラー変換を定義した
- [ ] マスタ削除は原則無効化とした
- [ ] 一括保存のrollbackテストを用意した
- [ ] バックアップ復元前の自動退避を実装対象に含めた
- [ ] 推計資産推移の注意表示を画面要件に含めた

---

## 16. 確定事項と将来検討事項

### 確定事項

- CSVフォーマットは利用者が自由に追加・編集できる。
- CSV列と内部項目は完全マッピング方式で管理する。
- CSV構文設定と列値変換を分離する。
- 金額方式は単一符号付き列と、支出・収入2列の両方を初期リリース対象とする。
- 囲み文字、桁区切り、小数点、通貨記号、負数表現は専用設定として管理する。
- 取引区分の値マッピングは表形式UIから設定し、JSON直接入力を通常操作の前提にしない。
- 支出・収入2列方式で両列入力または両列空欄の行は自動差引せずエラーとする。
- 重複判定は `account_id, transaction_date, amount, memo` とDB一意制約を使用する。
- クレジットカード利用単位の管理は初期対象外で、銀行引落時に支出計上する。
- `current_balance` は `NUMERIC(15,2)` とする。
- 残高はCSV取込と手動の両方で更新できる。
- 振替は通常明細画面から登録し、2明細を自己参照リンクする。
- カテゴリは `parent_id` により階層化できる。
- マスタ管理は対象ごとの独立画面に分割する。
- 証券口座の含み損益は管理しない。
- 利益・損失は確定時に通常取引として登録する。
- 残高履歴・スナップショットテーブルは初期リリースでは作成しない。

### 将来検討事項

- 正当な同日・同額・同摘要取引を許可する重複判定への移行
- 取込元取引IDまたはフィンガープリントの追加
- 残高調整履歴の専用監査テーブル
- 外貨と換算レート
- 証券専用の保有資産・時価評価テーブル
- ユーザー認証と権限
- クラウド同期

---

## 17. 完了定義

初期リリースは、以下をすべて満たした時点で完成とする。

- マスタ、口座、明細をUIから管理できる。
- 収入、支出、振替を整合性を保って登録できる。
- ユーザー定義CSVフォーマットで取込できる。
- 単一金額列と支出・収入2列の銀行CSVを設定により正規化できる。
- CSV構文と金額正規化をサンプルプレビューで確認できる。
- CSV取込前にプレビュー、一括編集、重複確認ができる。
- 現在残高と主要集計をダッシュボードで確認できる。
- SQLite DBをバックアップ・復元できる。
- 主要ServiceとCSV変換にテストがある。
- Windowsで再現可能な起動手順が文書化されている。
