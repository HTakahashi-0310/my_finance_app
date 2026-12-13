# CLAUDE.md

口座管理アプリ（my_finance_app）で作業するエージェント向けの指示書。
正となる設計書は [docs/spec_base.md](docs/spec_base.md)（v3）。本書はその要約と、現時点の実装との差分をまとめたもの。
設計書と本書が食い違う場合は設計書を優先し、本書を更新すること。

---

## 1. プロジェクト概要

- Windows上で完全ローカル動作する、個人〜2名程度向けの口座管理アプリ。
- 技術構成: Python 3.13 / NiceGUI 4.1.0 / SQLAlchemy 2.1.9 / SQLite / Alembic 1.20.1
  - 開発: pytest 9.2.0 / ruff 0.17.6 / mypy 2.4.1（strict）
  - バージョンは `pyproject.toml` と `requirements.txt` で固定済み。
- DBは単一SQLiteファイル（既定 `data/finance.db`、環境変数 `FINANCE_DB_PATH` で変更可）。
- 起動: `run.bat`（`alembic upgrade head` → `python -m app.main`、127.0.0.1:8080）。家庭内LAN向けに `run_lan.bat`（`FINANCE_HOST` 未設定なら 0.0.0.0、`FINANCE_PORT` 既定 8080。認証なし）も任意で使える。

### 1.1 基本方針

- 口座番号・パスワード・認証情報は保持しない。
- 収入（INCOME）、支出（EXPENSE）、登録口座間の振替（TRANSFER）を管理する。
- 金融機関ごとのCSV差異はコード分岐ではなく、**CSV構文設定・金額正規化設定・列マッピング**で吸収する。
- 金額列は「単一符号付き列（SIGNED_SINGLE）」と「支出・収入2列（DEBIT_CREDIT）」に対応。
- 通常利用でJSON直接入力を必須にしない（変換ルールは種別ごとのフォームで生成し、JSONは詳細設定扱い）。
- マスタは物理削除せず `is_active = false` で無効化する。
- 過剰設計を避ける。履歴スナップショット・残高履歴テーブルは作らない。

### 1.2 スコープ外（初期リリース）

- クラウド同期、マルチデバイス同時編集、外部金融API連携
- **クレジットカード利用明細**（銀行引落時点で支出計上する）
- **証券の保有銘柄・数量・取得単価・時価評価・含み損益**（確定した売却益・配当は INCOME、確定損は EXPENSE で登録）
- 外貨換算損益、ユーザー認証・権限管理
- CSV由来の振替自動判定（一括編集画面で手動変換）

---

## 2. アーキテクチャと業務ルール

### 2.1 レイヤー構成と責務

```text
View (app/views, app/components)  → NiceGUI。入力・表示・UI状態・Service呼出し
  ↓
Service (app/services)            → ユースケース、検証、複数Repository協調、トランザクション境界
  ↓
Repository (app/repositories)     → 集約単位の永続化・検索
  ↓
Model (app/models)                → テーブル構造・リレーション・制約
  ↓
SQLite
Schema/DTO (app/schemas)          → View⇔Service間の値受渡し（frozen dataclass）
CSV処理 (app/csv)                 → reader / mapper / transformer / validator（DBに触れない純粋関数）
```

| 層 | 禁止事項 |
|---|---|
| View | SQLを発行しない。Repository・Sessionを直接使わない（Serviceに `SessionLocal` を渡すのみ） |
| Service | NiceGUIコンポーネントを操作しない。ORMエンティティをViewへ返さず `*Read` DTOへ変換する |
| Repository | **commit / rollback しない**（flushのみ可）。業務ルールを持ち込まない |
| Model | 画面固有ロジックを持ち込まない |
| Schema/DTO | DB Sessionを保持しない |

- トランザクション境界は `app.database.session_scope(session_factory)` を Service 内で使う。
- Service は `sessionmaker` を受け取るコンストラクタDI（例: `CategoryService(SessionLocal)`）。テストではインメモリ／一時ファイルEngineのfactoryを渡す。
- 予測可能なDB例外（`IntegrityError`）は `app/exceptions.py` の業務例外に変換する。Viewは `ApplicationError` を捕捉して利用者向け文言を表示し、スタックトレースを画面に出さない。
- 保存ボタンは処理中に無効化（二重送信防止）、不可逆操作は確認ダイアログ必須。

### 2.2 DB共通ルール

- **SQLite外部キーは接続イベントで `PRAGMA foreign_keys=ON`**（`app/database.py` 実装済み）。新しいEngineを作る場合も必ず `create_sqlite_engine` / `create_in_memory_sqlite_engine` を使う。
- **金額は必ず `NUMERIC(15,2)` + `Decimal`**。float禁止。Service入口でDecimalへ正規化する。
- Enum相当は `app/models/enums.py` の `StrEnum` とDBのCHECK制約を併用。
- 制約名は `app/models/base.py` の命名規約に従う（CHECKは `ck_<table>_<name>` になる点に注意）。
- スキーマ変更は必ずAlembicマイグレーションを追加する（既存DBのデータを保全し、既定値を補完する）。`Base.metadata.create_all` に頼らない。

### 2.3 取引（transactions）のルール

- 符号: INCOME は正、EXPENSE は負、TRANSFER は出金側負・入金側正。金額0は禁止（CHECK制約あり）。
- カテゴリ: INCOME には INCOME カテゴリ、EXPENSE には EXPENSE カテゴリのみ。TRANSFER は `category_id = NULL`。
- 重複判定キー: `(account_id, transaction_date, amount, memo)`。DB一意制約 `uq_transaction_duplicate` と同一。memoがない場合は空文字。
- 削除しても `accounts.current_balance` は自動補正しない（残高は独立したスナップショット）。

### 2.4 振替ペアのルール

- 振替は `TransferService` で **2明細を同一DBトランザクション内**で生成する。
- 2件をflush後、相互に `linked_transaction_id` を設定して再flush（`post_update=True`）。
- 振替元と振替先に同一口座は不可。2明細は絶対額・取引日・状態を一致させ、符号を反対にする。
- 編集・削除は必ずペア単位。片側だけの操作は禁止（`TransferConsistencyError`）。
- 通常明細⇔振替の区分変更は単純更新ではなく「既存削除＋新規作成」相当の専用処理。

### 2.5 カテゴリのルール

- `(type, parent_id, name)` の一意性をアプリ側で検証。親子で `type` 不一致は禁止。自己参照・循環参照は禁止。
- 無効化時、有効な子カテゴリがあれば警告または一括無効化の選択を出す。
- 参照明細が存在するカテゴリの区分変更は原則禁止。

### 2.6 CSV正規化のルール

- **構文設定と値変換を分離**: reader は区切り・囲み・エスケープ・文字コード・ヘッダー行だけを扱い、桁区切り除去や区分変換はしない（transformer の責務）。ファイルは `newline=''` 相当で読む。
- 金額共通設定（桁区切り・小数点・通貨記号・負数表現）はフォーマット単位（`csv_formats`）で持ち、列の `transform_rule` に重複登録しない。
- SIGNED_SINGLE: `amount` を1列だけマッピング。符号（または `sign_by_column`）で区分決定。`transaction_type` がある場合、符号との矛盾は行エラー。
- DEBIT_CREDIT: `debit_amount` と `credit_amount` を各1列、`amount` は定義しない。
  - debit のみ → EXPENSE・負数 / credit のみ → INCOME・正数
  - **両方に値 → 行エラー（自動差引しない）／両方空 → 行エラー**
  - 空欄と0は区別し、0は値ありとして解析後に「金額0禁止」で行エラー。
- `transform_rule` は許可された変換種別（`value_map` / `date_format` / `remove_chars` / `sign_by_column` / `combine_columns`）とパラメータだけのJSON。**`eval`・`exec`・動的import・任意関数呼出しは禁止**。キー・型・値をServiceでスキーマ検証してから保存する。
- `value_map` で取引区分へ出力できるのは `INCOME` / `EXPENSE` / `TRANSFER` のみ。未登録値の既定は `error`（勝手な既定区分へ変換しない）。
- 取込の原子性: 明細登録・口座残高更新・取込履歴登録を1トランザクションで行い、途中失敗は全rollback。失敗時は履歴を残さずログに記録。CSV本体はDBに保存しない。
- 重複行は初期状態で取込対象外とし、理由を表示する。

---

## 3. 現在の実装状況（2026-12-13 調査時点）

コミット: `4f55732` Phase 0・1完了 → `03ae569` Phase 2 開発中。
`537730f` Phase 2 設定・マスタ機能を完了 → `31c634d` Phase 3 口座管理機能を完了 → `a71d6f4` Phase 4 明細・振替機能を完了 → `4da663b` Phase 5 明細一括編集機能を完了 → `186efa0` Phase 6 CSVインポート機能を完了 → `1ff2986` Phase 7 ダッシュボード機能を完了 → `e1a603c` Phase 8 バックアップ・品質向上・リリース準備を完了 → `5fe5290` Q1・Q16 の決定を設計書に反映（いずれも画面の手動確認済み。Phase 6 の「破棄してやり直す」修正のみ画面未確認）。
MVP（設計書 17章のリリース完了条件10項目）は充足済み。TASKS.md の全タスク完了、5章の要確認事項はすべて決定済み。
`pytest`: 962 passed / `ruff check`・`ruff format --check`: クリーン / `mypy`（strict）: クリーン（Phase 8 完了時点）。タスクの進捗は [TASKS.md](TASKS.md) で管理する。

### 3.1 実装済み

| Phase | 内容 |
|---|---|
| 0 | 依存固定、ruff/mypy/pytest設定、`.gitignore`、Alembic導入、`run.bat` |
| 1 | `config.py`（FINANCE_DB_PATH）、`database.py`（FK有効化・session_scope）、全モデル（account_types / owners / categories / accounts / transactions / csv_formats / csv_format_columns / csv_import_histories）、Enum・CHECK制約、マイグレーション `0001_initial_schema` / `0002_csv_format_v3_settings`、`seed.py`（口座種5件）、全Repository（Account / Transaction / Master / CsvFormat / CsvFormatColumn / CsvImportHistory） |
| 2 | Service: AccountType / Owner / Category（子カテゴリ警告・cascade 無効化、参照明細・子ありの区分変更禁止）/ CsvFormat（構文設定・金額方式・列マッピング・transform_rule スキーマ検証、Q17 警告を `CsvFormatColumnRead.warnings` で返す）/ CsvPreview / CsvImportPreparation。画面: `/settings`、`/settings/account-types`、`/settings/owners`、`/settings/categories`（一括無効化ダイアログ）、`/settings/csv-formats`（種別ごとの専用フォーム `csv_format_rules.py`、取引区分の対応表、詳細設定JSONとの双方向同期、サンプルCSVプレビュー）、共通レイアウト `layout.py` |
| 3 | `schemas/account.py`（AccountCreate / AccountUpdate / AccountRead / AccountBalanceUpdate / AccountBalanceUpdateResult）、`AccountService`（一覧・登録・編集・無効化・再有効化・明細件数・残高手動更新。無効口座の残高更新は拒否=Q4）、`components/account_selector`（有効口座のみ、`exclude_account_id` 対応）、`components/master_options`（編集時に無効な現在値を「（無効）」付きで含める選択肢生成）、`notification.report_exception`（data_table・confirm_dialog で想定外例外も汎用文言で通知しログに記録）、画面 `/accounts`（一覧・登録編集・無効化・残高更新の2段階確認） |
| 4 | `schemas/transaction.py`（TransactionCreate / Update / Read / SearchCriteria / Page、TransferCreate / Update / Read）、`TransactionService`（search: サーバー側ページング既定50・取引日降順、create / update / delete: 符号は検証のみで補正しない、memo 正規化、重複は事前検査＋DB制約変換、振替の片側操作は拒否）、`TransferService`（ペア作成・更新・削除、`convert_to_transfer` / `convert_to_normal` を1トランザクションの削除＋作成で実装）、共通ルール `services/_transaction_rules.py`・金額検証 `services/_money.py`、`components/category_selector`・`transaction_form`（絶対額入力、区分から符号決定）、画面 `/transactions`（フィルター・ページング・登録・編集・削除・区分変換の確認。区分変更時は `get_draft_values` で金額を厳密解析しない）、結合テスト `tests/integration/test_transfer_flow.py`。明細の操作で `current_balance` は自動更新しない（設計書 8.4） |
| 5 | `schemas/bulk_edit.py`（BulkRowDraft: 対象口座は画面単位で固定、金額は符号付き、振替は対象口座側1行＋`transfer_account_id`、CHANGED/DELETED は読込時の `original` 必須）、`BulkEditService`（validate: 画面内・DB既存との重複、Q14＝1件でもエラーなら全件保存しない／save: `BEGIN IMMEDIATE` で検証と適用を同一トランザクション、削除→更新(memo退避2段階)→作成、方向・相手口座変更や区分変換は削除＋作成、楽観的排他で他操作の変更・削除を行エラー化）、`services/import_session_store.py`（Q6: トークン鍵・Lock・60分TTL・100件上限のプロセス内ストア、`schemas/csv_import.ImportDraft`）、画面 `/bulk-edit`（`views/bulk_edit.py`＋純粋ロジック `bulk_edit_model.py`、行ごとのNiceGUI要素で50行ずつ表示・読込上限1000行、`?draft=<token>` でCSV取込結果を NEW 行として受取、beforeunload とメニュー遷移の離脱警告。無効口座は選択不可＝再有効化が必要）、結合テスト `tests/integration/test_bulk_edit_flow.py` |
| CSV基盤 | `app/csv/reader.py`、`transformer.py`（金額正規化・date_format・remove_chars・value_map・sign_by_column・combine_columns・`normalize_memo`・balance/currency）、`transform_rules.py`（ルール検証・種別の適用可能範囲・フォーム⇔ルール⇔JSON変換）、`validator.py`（ヘッダー・必須列） |
| 横断基盤 | `pyproject.toml` で `docs/` を ruff 対象外に。`app/exceptions.py` に `DuplicateTransactionError` / `ReferencedMasterError` / `TransferConsistencyError` / `CsvRowError` / `BackupRestoreError` を追加。`app/services/_errors.py` の `translate_integrity_error`（CHECK は制約名、UNIQUE は列名集合で判定。FK違反は一律 `ReferencedMasterError`）。`app/logger.py`（`logs/app.log`、1MB×5世代、`FINANCE_LOG_PATH` で変更可、起動・終了・未処理例外を記録）。`app/components/` の `notification`（`error_message` ほか）/ `confirm_dialog`（二重実行防止）/ `page_header` / `data_table`（4状態、page_size 既定50、クライアント側ページング）/ `money_input`（`parse_money`・`format_money`・`MoneySign`、float不使用、小数3桁以上はエラー） |
| 6 | `csv/mapper.py`（列→内部項目の対応付け、ヘッダー重複は CsvFormatError）、`csv/row_parser.py`（1行解析をプレビューと本取込で共通化。value_map の TRANSFER は行エラーにせず区分 TRANSFER として保持）、`validator.py` 拡張（本取込上限 `config.CSV_IMPORT_MAX_BYTES`=5MB・`CSV_IMPORT_MAX_ROWS`=5000 行＝Q7、金額方式×マッピング、参照列）、`CsvImportService`（analyze: 全行を READY / TRANSFER_CANDIDATE / DUPLICATE_EXISTING / DUPLICATE_IN_FILE / ERROR に分類、既存重複は `TransactionRepository.list_duplicate_keys` で日付範囲を1クエリ照会、残高採用は Q8 の規則、`to_import_draft`）、保存は Q9 により一括編集経由: `BulkEditService.save(..., import_context)` が明細・残高更新(選択時)・`csv_import_histories` 登録を1トランザクションで実行し、解析後の残高変化は `ImportBalanceConflictError`。画面 `/import`（`views/csv_import.py`＋`csv_import_model.py`、アップロード5MB、行別プレビュー・絞り込み、残高更新の選択、`/bulk-edit?draft=<token>` へ遷移）、`/bulk-edit` の取込モード（取込メタ・残高選択・振替先指定、Q10）。取込履歴の画面は作らない（Q15）。結合テスト `tests/integration/test_csv_import_flow.py` |
| 7 | Q11: plotly パッケージは追加せず NiceGUI 同梱の plotly.js に辞書形式 figure を渡す。`schemas/dashboard.py`（PeriodPreset: 直近3/6/12か月・今年・昨年・全期間、既定は直近12か月=Q12、MonthRange、DashboardSummary、MonthlyTotal、CategoryExpenseItem、AssetTrend）、`DashboardService`（clock 注入。総資産・口座別残高・推計資産推移は有効口座のみ、月次収支・カテゴリ別支出は無効口座の明細も含む。TRANSFER 除外。集計は GROUP BY 1クエリ、SUM は Decimal へ正規化。カテゴリは最上位の親へ合算、NULL は「未分類」。資産推移は現在残高から月末より後の明細を差し引く逆算で、推計フラグと注記を返す）、Repository の集計メソッド追加、画面 `/`（`views/dashboard.py`＋figure 組み立ての純粋関数 `dashboard_model.py`。KPIは常に当月、期間フィルターは3グラフのみに適用、カテゴリ別は上位10件＋その他）、結合テスト `tests/integration/test_dashboard_flow.py` |
| 8 | `BackupService`（SQLite backup API で手動バックアップ `finance_backup_*.db` と復元前の自動退避 `finance_before_restore_*.db`。保存先 `data/backups/`＝`FINANCE_BACKUP_DIR`、世代は自動削除せず今回分含め4件以上で通知、復元前にスキーマ新旧と整合性を検証、復元後は再起動）、`schemas/backup.py`、画面 `/settings/backup`（`views/settings/backup.py`、確認ダイアログ・再起動案内）。例外→利用者向け文言を `components/notification` に集約（全 `ApplicationError` サブクラスに文言、全 View が `report_exception` 経由）。監査ログ: `services/_audit.py` の `@audited` で Service の操作成功・失敗を記録（金額・memo・例外メッセージは出さない）、`app/migration_status.py` で起動時にマイグレーション状態を記録。`translate_integrity_error` は Account / Transaction / Transfer / BulkEdit に適用。`tests/conftest.py` は `FINANCE_DB_PATH` / `FINANCE_LOG_PATH` / `FINANCE_BACKUP_DIR` を一時ディレクトリへ隔離し、利用者の DB・バックアップ・ログに触れない。README 最終版、`run.bat` 確認、設計書15章チェック（TASKS.md 6.6）、結合テスト `tests/integration/test_backup_restore_flow.py` |
| MVP後 | X-01 LANモード: `Settings.host` / `port`（環境変数 `FINANCE_HOST` 既定 127.0.0.1 / `FINANCE_PORT` 既定 8080、不正ポートは ValueError）、`config.is_loopback_host`、`main.run` は loopback のときだけ `show=True`、loopback 以外で待受時は起動ログに警告、`run_lan.bat`（既定 0.0.0.0 で `run.bat` を呼出し）、README「家庭内LANからの利用」。認証なし・家庭内LAN限定 |

### 3.2 未実装（設計書 3.3 のファイル構成との差分）

- ヘッダーなしCSVで、列を列番号で指定する方式（列マッピング・`sign_by_column` 等の参照列とも未対応）
- 依存: plotly パッケージは意図的に未追加（Q11。NiceGUI 同梱の plotly.js を使用）。
- `CsvImportPreparationService` は旧来の準備用サービスとして残存（本取込は `CsvImportService` を使う）。
- 負数の `△` / `▲` 表記は非対応（利用者判断で当面不要）。

### 3.3 設計書との食い違い・未充足（要対応）

1. ~~変換ルールUI~~: P2-09・P2-10 で解消（画面の手動確認は未実施）。
2. ~~transform_rule の検証不足~~: P2-06 で解消。`sign_by_column` / `combine_columns` の仕様は TASKS.md 5章 Q2 の決定を正とする。
3. ~~変換種別の未実装~~: P2-07 で解消。
4. ~~TRANSFER の扱い~~: P6-04・P6-10 で解消（本取込・プレビューとも振替候補として扱う）。
5. ~~memo 正規化の不一致~~: P2-08 で解消。memo は必ず `app.csv.transformer.normalize_memo` を通す（連続空白を半角1つに圧縮・前後trim）。今後の取引登録 Service でも、保存前と重複照会前に必ず適用すること。
6. ~~プレビューの制限~~: P6-04・P6-05 で解消（`CsvPreviewService` は1MB・20行のサンプル用のまま、本取込は `CsvImportService`）。
7. ~~カテゴリ業務ルール~~: P2-11・P2-12 で解消。
8. ~~`csv_formats.currency_symbols`~~: Q1 で解消。実装(NOT NULL・既定 `'[]'`)を正とし、設計書を修正済み。
9. **CHECK制約名**: 命名規約により `ck_transactions_transaction_amount_nonzero` 等になり、設計書記載の `ck_transaction_amount_nonzero` と異なる。制約名でエラー変換する場合は実DBの名前を使うこと。一意制約 `uq_transaction_duplicate` は設計書どおり。
10. ~~README.md~~: P8-07 で最終版へ更新済み（解消）。
11. ~~設計書側の不整合~~: Q16 で解消。4.2 ER図の `CSV_FORMATS` に v3 追加列を反映済み。

### 3.4 積み残し（MVP必須ではない今後の改善）

MVP 完了時点の確認で見つかった任意の改善項目。着手する場合はユーザーに確認し、TASKS.md にタスクとして起票してから進める。

1. **マスタ系 Service の DB 例外変換の統一**: AccountType / Owner / Category / CsvFormat の各 Service は `translate_integrity_error` を使わず、各 catch 内で固定文言の業務例外へ変換している。無効化・再有効化・列削除などの flush は try の外にあり、万一 `IntegrityError` が起きると変換されずに View へ届く（View では汎用文言で表示される）。`translate_integrity_error` へ統一するか、これらの flush も業務例外へ変換する。
2. **`CsvImportPreparationService` の整理**: 本取込は `CsvImportService` を使っており、旧来の準備用サービスとして残存している。参照箇所を確認し、不要なら削除する（関連テストも整理）。
3. **ヘッダーなしCSV（列番号指定）への対応**: 設計書 9.7 はヘッダー行の存在を前提としており初期リリースの必須ではない。対応する場合は列マッピング・`sign_by_column`・`combine_columns` の参照列も列番号で指定できるようにする（スキーマ変更を伴う可能性あり）。
4. **負数の `△` / `▲` 表記への対応**: `negative_format` は LEADING_MINUS / TRAILING_MINUS / PARENTHESES のみ。利用者判断で当面不要。

---

## 4. エージェント運用ルール

### 4.1 コンテキスト節約・委譲

- **実装・調査・テスト実行は原則サブエージェントへ委譲する**。メインセッションは方針決定・設計書との整合確認・タスク分割・結果の統合に集中し、ソースコード全文やテスト実行ログを直接抱え込まない。
  - 広範囲の検索・現状調査 → `Explore`（または `explorer`）エージェント
  - 実装計画の立案 → `Plan` エージェント
  - ユースケース単位の実装・テストコード追加 → `general-purpose`（または `coder`）エージェント
  - テスト・リンター・型チェックの実行と結果集約 → `verifier` サブエージェント
- 委譲時の依頼には必ず次を含める（設計書 14章）:
  1. 対象Phaseと完了条件
  2. 変更対象ファイル
  3. 守るべきDB・業務制約（設計書の該当節）
  4. 既存実装との互換性（既存マイグレーション・DTO・テストを壊さない）
  5. 必要なテスト
  6. 実装後の自己レビュー項目
- 依頼は Phase 単位、可能なら1ユースケース単位に分割する。
- サブエージェントの報告は要点だけをユーザーへ伝え、ファイル全文や生ログをメインのコンテキストに読み込まない。

### 4.2 テスト・品質確認

- **テストは pytest で確認する**。変更後は必ず実行し、結果（件数・失敗内容）をそのまま報告する。

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m mypy
```

- 新しい Service / CSV変換 / 制約には対応するテストを `tests/services/`・`tests/repositories/`・`tests/csv/` に追加する。
- スキーマ変更時はマイグレーションテスト（`tests/test_migrations.py`、`tests/migrations/`）も更新する。
- テストは利用者DB（`data/finance.db`）を使わない。`tests/conftest.py` の一時DB・インメモリEngineを使う。

### 4.3 その他

- `data/*.db` とバックアップファイルはコミットしない・上書きしない。
- 設計書にない仕様判断が必要な場合は、実装前にユーザーへ確認する。
- docstring・コメントに全角括弧などの紛らわしい文字を使うと ruff の RUF002/RUF003 で失敗する。半角を使う。
- **日本語を含むファイルを PowerShell 5.1 の `Get-Content` / `Set-Content` で読み書きしない**（既定のANSI(CP932)で読まれて文字化けし、復元不能になる。実際に TASKS.md が破損した）。編集は Edit / Write ツールを使う。
- TASKS.md のチェックボックス更新はメインセッションが行う（並行作業中のサブエージェント同士の上書きを避けるため）。
- コミットはユーザーの指示があるときのみ行う。
