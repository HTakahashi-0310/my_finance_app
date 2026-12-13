# TASKS.md 残作業タスク一覧

## 1. 目的・凡例・更新ルール

- 目的: 設計書 `docs/spec_base.md`（v3、正）と `CLAUDE.md` の差分から、残作業を「1ユースケース／1 Service／1画面／1共通コンポーネント」単位に分割し、`coder` サブエージェントへ1タスクずつ委譲できるようにする。
- タスクID: `P<Phase番号>-<連番>`。依存欄のIDが完了してから着手する。
- 凡例: `[ ]` 未着手 / `[x]` 完了。Service と View は原則別タスク。
- 更新ルール:
  - タスクが完了し、pytest・ruff check・ruff format --check・mypy がすべて通ったら `[ ]` を `[x]` に更新する。
  - 要確認事項（第5章）が解決したら、該当タスクの記述を更新し、解決内容を第5章に追記または削除する。
  - 設計書と食い違う判断が出た場合は設計書を優先し、CLAUDE.md も更新する。
  - 委譲時は CLAUDE.md 4.1 の6項目（Phase・完了条件／対象ファイル／DB・業務制約／既存互換性／必要なテスト／自己レビュー項目）を依頼文に含める。
- 全タスク共通の制約（各タスクの完了条件に暗黙で含む）:
  - 金額は `Decimal`（DBは `NUMERIC(15,2)`）。float禁止。Service入口でDecimalへ正規化。
  - Repository は commit/rollback しない（flushのみ）。トランザクション境界は Service の `session_scope`。
  - View は SQL・Repository・Session を直接使わず、ORM を受け取らず `*Read` DTO を使う。
  - 既存の Alembic マイグレーション・DTO・162件のテストを壊さない。テストは `tests/conftest.py` の一時DB／インメモリEngineを使い `data/finance.db` に触れない。
  - 検証コマンド: `.venv\Scripts\python.exe -m pytest -q` / `-m ruff check .` / `-m ruff format --check .` / `-m mypy`。

## 2. 現状サマリ（2026-12-12 時点）

- コミット `03ae569`（Phase 2 開発中）。pytest 162 passed / ruff check クリーン / mypy strict クリーン（63ファイル）。`ruff format --check` は未確認。
- 完了: Phase 0・1。Phase 2 は大半（AccountType / Owner / Category / CsvFormat / CsvPreview / CsvImportPreparation Service、`/settings` 配下5画面、`layout.py`、`csv/` の reader・transformer・validator）。
- 未実装: `app/logger.py`、`app/csv/mapper.py`、`tests/csv/`、`app/components/` 全体、schemas（account / transaction）、services（account / transaction / transfer / csv_import / dashboard / backup）、views（dashboard / transactions / bulk_edit / accounts / csv_import / settings/backup）、例外5種、Plotly 依存。
- CLAUDE.md 3.3 の食い違い 1〜10 は本書のタスクへ割当済み（対応表は第6章）。11 は設計書側の問題のため第5章へ。

## 3. 推奨着手順

1. P0-01, P0-02（品質ベースライン確認）
2. 横断基盤: P2-01（例外）→ P2-02（logger）→ P2-03〜P2-05（共通コンポーネント）
3. Phase 2 残り: P2-06 → P2-07 → P2-08 → P2-09 → P2-10 → P2-11 → P2-12
4. Phase 3 → Phase 4 → Phase 5 → Phase 6 → Phase 7 → Phase 8 の順（Phase 7 の Service 部分は Phase 4 完了後なら Phase 5・6 と並行可）

---

## 4. タスク一覧

### Phase 0: 開発基準の固定（完了済み。残作業のみ）

- [x] **P0-01 ruff format の確認と整形**
  - 対象Phase: Phase 0
  - 目的: 未確認の `ruff format --check` を通し、品質ベースラインを確定する。
  - 対象ファイル: 差分が出た `app/`・`tests/` 配下のファイル（整形のみ、ロジック変更なし）
  - 完了条件: `ruff format --check .` / `ruff check .` / `mypy` / `pytest -q`（162件）が全て成功。差分が出た場合は整形のみのコミット対象として分離する。
  - 必要なテスト: 既存全テストの再実行
  - 依存: なし

- [x] **P0-02 README.md の現状反映（暫定）**
  - 対象Phase: Phase 0（食い違い10の暫定解消。最終版は P8-07）
  - 目的: 「実装済み範囲」が Phase 0・1 のままの記述を現状（Phase 2 大半完了）へ更新する。
  - 対象ファイル: `README.md`
  - 完了条件: 実装済み範囲・起動手順・テスト実行コマンドが CLAUDE.md の記載と一致する。
  - 必要なテスト: なし（文書のみ）。記載コマンドを実際に実行して確認
  - 依存: P0-01

### Phase 1: DB基盤とモデル（完了済み。残作業のみ）

- [x] **P1-01 csv_formats.currency_symbols の NULL 可否整合（要確認事項Q1の回答後）**
  - 対象Phase: Phase 1（食い違い8）
  - 目的: 設計書 4.3.6 は NULL 可、実装は NOT NULL・既定 `'[]'` の差分を解消する（またはCLAUDE.mdへ「意図的差分」として明記）。
  - 対象ファイル: `app/models/csv_format.py`、`alembic/versions/0003_*.py`（変更する場合）、`tests/test_migrations.py`、`tests/migrations/`
  - 完了条件: Q1の決定に従い、(a) マイグレーション追加で NULL 可へ変更し既存行の `'[]'` を保全する、または (b) 差分を文書化して終了。(a) の場合 `alembic upgrade head` が既存DBで成功し、Repository/Service が NULL を `[]` として扱う。
  - 必要なテスト: マイグレーションテスト（既存データ保全・downgrade 可否）、CsvFormatService の NULL 入力テスト
  - 依存: Q1の回答

### Phase 2: 設定・マスタ管理（大半完了。残作業と横断基盤）

> 横断基盤（例外・logger・共通コンポーネント）は Phase 3 以降の全タスクで使うため、ここで先に完了させる。

- [x] **P2-01 業務例外の追加と IntegrityError 変換方針**
  - 対象Phase: Phase 2（横断基盤。設計書 11.2、食い違い9）
  - 目的: `DuplicateTransactionError` / `ReferencedMasterError` / `TransferConsistencyError` / `CsvRowError` / `BackupRestoreError` を `ApplicationError` 継承で追加し、IntegrityError を制約名で業務例外へ変換する共通関数を用意する。
  - 対象ファイル: `app/exceptions.py`、`app/repositories/base.py` または新規 `app/services/_errors.py`（変換ヘルパ）
  - 完了条件: 5例外が追加される。変換ヘルパは実DBの制約名（`uq_transaction_duplicate`、`ck_transactions_transaction_amount_nonzero` 等、命名規約適用後の名前）で判定し、制約名の定数を一箇所に集約する。既存例外の挙動は不変。
  - 必要なテスト: 例外階層、実DBで発生させた IntegrityError（重複キー・金額0・FK）が正しい業務例外に変換されること
  - 依存: なし

- [x] **P2-02 logger.py の実装とアプリ起動・終了ログ**
  - 対象Phase: Phase 2（横断基盤。設計書 11.1、3.3）
  - 目的: ロギングが全く未実装のため、`logs/app.log` へのローテーション付きロガーを導入する。
  - 対象ファイル: `app/logger.py`（新規）、`app/main.py`、`app/config.py`（ログ出力先）、`.gitignore`（`logs/` 除外確認）
  - 完了条件: `get_logger(name)` を提供。起動・終了・未処理例外をログ出力。CSV全行・口座番号等の機密情報を出さない方針をdocstringに明記。テスト時に利用者の `logs/` を汚さない（出力先を差し替え可能）。
  - 必要なテスト: ログファイル出力、ハンドラ重複登録の防止、出力先差し替え
  - 依存: なし

- [x] **P2-03 共通コンポーネント: notification / confirm_dialog / page_header**
  - 対象Phase: Phase 2（横断基盤。設計書 7.2、7.4）
  - 目的: `app/components/` を新設し、通知（成功・警告・エラー）、確認ダイアログ、ページヘッダーを提供する。`ApplicationError` を利用者向け文言に変換して通知する関数を含む。
  - 対象ファイル: `app/components/__init__.py`、`notification.py`、`confirm_dialog.py`、`page_header.py`（新規）
  - 完了条件: スタックトレース・DB例外を画面に出さない。確認ダイアログは確認コールバックと処理中の二重実行防止を備える。NiceGUI以外（Service/Repository）を import しない。
  - 必要なテスト: 例外→文言変換の純粋関数のユニットテスト（UI描画は手動確認）
  - 依存: P2-01

- [x] **P2-04 共通コンポーネント: data_table**
  - 対象Phase: Phase 2（横断基盤。設計書 7.2、7.4）
  - 目的: 一覧・空状態・ローディング・エラー・行操作を共通化する。
  - 対象ファイル: `app/components/data_table.py`
  - 完了条件: 空一覧／読込中／エラー／正常の4状態を区別して表示できる。行操作コールバックと、ページング or 件数制限の引数を持つ。
  - 必要なテスト: 状態判定ロジックの純粋関数テスト
  - 依存: P2-03

- [x] **P2-05 共通コンポーネント: money_input**
  - 対象Phase: Phase 2（横断基盤。設計書 7.2）
  - 目的: Decimal 変換・桁区切り表示・負数制御を行う金額入力。
  - 対象ファイル: `app/components/money_input.py`
  - 完了条件: 入力文字列→`Decimal`（floatを経由しない）、`NUMERIC(15,2)` の範囲・小数桁を検証、0 を許可するか否かを引数化（取引は0禁止、残高は0可）、符号制御（収入は正・支出は負など）。
  - 必要なテスト: 変換・検証の純粋関数テスト（"1,234.50"、全角、空、過大桁、0、負数）
  - 依存: P2-03

- [x] **P2-06 transform_rule のスキーマ検証（Service）**
  - 対象Phase: Phase 2（食い違い2。設計書 4.3.7、9.5）
  - 目的: `CsvFormatService._serialize_transform_rule` を、種別ごとにキー・型・値を検証する実装へ強化する。
  - 対象ファイル: `app/services/csv_format_service.py`、`app/schemas/csv_format.py`（変換ルールDTO／TypedDict）、必要なら新規 `app/csv/transform_rules.py`（検証の純粋関数）
  - 完了条件: 5種別（`value_map` / `date_format` / `remove_chars` / `sign_by_column` / `combine_columns`）それぞれの許可キー・型を検証し、未知キー・型違いを `CsvFormatError` とする。`value_map` の出力値が取引区分列では `INCOME`/`EXPENSE`/`TRANSFER` のみ、`unknown_value` は `error` を既定とし許可値以外は拒否。金額共通設定（桁区切り等）が `remove_chars` に重複登録された場合の扱いを検証。`eval`/`exec`/動的import/任意関数名を受け付けない。`sign_by_column`・`combine_columns` のパラメータ仕様は Q2 の回答に従う。
  - 必要なテスト: 種別ごとの正常系・異常系、禁止出力値（例 `"TRANSFERX"`）、不明キー、`unknown_value` 不正値、任意コード風の文字列
  - 依存: Q2の回答（暫定仕様で進める場合は仕様案を明記して着手）

- [x] **P2-07 transformer: sign_by_column / combine_columns / date_format 未指定 / balance・currency**
  - 対象Phase: Phase 2（食い違い3。設計書 4.3.7、9.4）
  - 目的: 素通しになっている変換種別を実装し、`date_format` ルール未指定の日付や `balance`・`currency` 列を明示的に扱う。
  - 対象ファイル: `app/csv/transformer.py`、`app/services/csv_preview_service.py`（プレビュー反映）、`app/schemas/csv_preview.py`
  - 完了条件: SIGNED_SINGLE で `sign_by_column` により符号または区分を決定し、`transaction_type` との矛盾を行エラーにする。`combine_columns` で摘要を結合。`date_format` 未指定でISO以外の日付は行エラーとして明示（黙って通さない）。`balance` は Decimal 変換してプレビュー表示、`currency` はプレビューに表示（外貨換算はしない）。DEBIT_CREDIT の規則（debitのみ→EXPENSE負、creditのみ→INCOME正、両方値あり→行エラー、両方空→行エラー、0は値ありとして解析後に金額0禁止で行エラー）を既存挙動のまま維持する。DBに触れない純粋関数のまま。
  - 必要なテスト: `tests/csv/test_transformer.py` を新設（または既存 tests/services 側から移設）し、sign_by_column・combine_columns・日付書式・balance の正常/異常、DEBIT_CREDIT 4パターン
  - 依存: P2-06

- [x] **P2-08 memo 正規化の共通化**
  - 対象Phase: Phase 2（食い違い5。CLAUDE.md 2.3、設計書 4.3.5）
  - 目的: Preparation は空白を圧縮して重複キーを作る一方 Preview は圧縮しない不一致を解消し、「保存される memo」と「重複キーの memo」を同一関数で生成する。
  - 対象ファイル: `app/csv/transformer.py`（`normalize_memo` を追加し公開）、`app/services/csv_preview_service.py`、`app/services/csv_import_preparation_service.py`
  - 完了条件: memo 正規化は1箇所のみ（None→空文字、空白圧縮の可否は Q3 の決定に従う）。Preview・Preparation・後続の保存・重複判定すべてが同関数を使う。
  - 必要なテスト: 正規化関数の単体テスト、Preview と Preparation で同一入力から同一 memo／重複キーが得られること
  - 依存: Q3の回答

- [x] **P2-09 変換ルールUI（1）: 種別ごとの専用フォーム**
  - 対象Phase: Phase 2（食い違い1。設計書 7.3、9.5、受入条件）
  - 目的: 列マッピング画面の「変換種別セレクト＋JSONテキストエリア」を、種別ごとの専用フォーム（`date_format` の書式、`remove_chars` の文字、`sign_by_column` の参照列・対応、`combine_columns` の列・区切り）へ置換する。フォーム入力から `transform_rule` を生成するロジックは Service/純粋関数側に置く。
  - 対象ファイル: `app/views/settings/csv_formats.py`（肥大化する場合は `app/views/settings/csv_format_rules.py` を新設）、`app/services/csv_format_service.py`（フォーム値⇔ルールの変換）
  - 完了条件: JSONを直接記入せずに `date_format`/`remove_chars`/`sign_by_column`/`combine_columns` を設定できる。保存時 P2-06 の検証を通り、エラーは利用者向け文言で表示される。各項目に説明・入力例を表示（設計書 9.6）。
  - 必要なテスト: フォーム値→ルール変換のユニットテスト、ルール→フォーム値の復元（往復）テスト
  - 依存: P2-03, P2-06

- [x] **P2-10 変換ルールUI（2）: 取引区分 value_map 対応表と詳細JSON隔離**
  - 対象Phase: Phase 2（食い違い1。設計書 7.3、9.5、12.4 受入条件）
  - 目的: 取引区分の `value_map` を「CSV値 ↔ INCOME/EXPENSE/TRANSFER」の対応表UIで編集でき、未登録値の扱い（既定 `error`）を選べるようにする。生JSONは「詳細設定」折りたたみへ隔離し、通常操作で必須としない。
  - 対象ファイル: `app/views/settings/csv_formats.py`（または `csv_format_rules.py`）
  - 完了条件: 対応表の行追加・削除ができ、選択肢は3区分のみ。`unknown_value` 初期値は `error`。詳細設定のJSON編集も P2-06 の検証を通る。対応表⇔JSONが双方向で同期される。
  - 必要なテスト: 対応表⇔JSON 変換の純粋関数テスト（P2-09 と同モジュールに配置可）。画面は手動確認手順を記載
  - 依存: P2-09

- [x] **P2-11 CategoryService 業務ルール（Service）**
  - 対象Phase: Phase 2（食い違い7。CLAUDE.md 2.5、設計書 8.2）
  - 目的: 無効化時の有効子カテゴリ検出と一括無効化、参照明細・子カテゴリを持つカテゴリの区分変更禁止を実装する。
  - 対象ファイル: `app/services/category_service.py`、`app/schemas/master.py`、`app/repositories/master_repository.py`（参照明細数・有効子取得の検索のみ追加）、`app/repositories/transaction_repository.py`（カテゴリ参照件数）
  - 完了条件: 無効化APIは有効な子がある場合に結果DTO（警告・子一覧）を返すか、`cascade=True` 指定時に子を同一トランザクションで無効化する。参照明細が存在するカテゴリの `type` 変更は `ReferencedMasterError`／`ValidationError`。`(type,parent_id,name)` 一意・親子type一致・自己/循環参照禁止は既存挙動を維持。物理削除はしない。
  - 必要なテスト: `tests/services/test_category_service.py` に、子あり無効化の警告・一括無効化、参照明細ありの区分変更拒否、子ありの区分変更拒否、cascade 時のrollback
  - 依存: P2-01

- [x] **P2-12 カテゴリ管理画面: 無効化警告・一括無効化UI**
  - 対象Phase: Phase 2（食い違い7。設計書 8.2）
  - 目的: P2-11 の結果を受け、無効化時に警告と「子も一括無効化／キャンセル」の選択を確認ダイアログで提示し、区分変更拒否を利用者向け文言で表示する。
  - 対象ファイル: `app/views/settings/categories.py`
  - 完了条件: 有効な子を持つカテゴリの無効化で選択ダイアログが出る。区分変更不可の理由が表示される。二重送信防止。
  - 必要なテスト: View は手動確認手順を記載（Service側は P2-11）
  - 依存: P2-03, P2-11

### Phase 3: 口座管理

- [x] **P3-01 schemas/account.py（口座DTO）**
  - 対象Phase: Phase 3（設計書 3.3、4.3.5、8.3）
  - 目的: `AccountCreate` / `AccountUpdate` / `AccountRead`（口座種名・名義名・明細件数含む）/ 残高更新用DTO を frozen dataclass で定義する。
  - 対象ファイル: `app/schemas/account.py`（新規）
  - 完了条件: 金額は `Decimal`。Session・ORMを保持しない。既存 `master.py` と命名・スタイルが一致。
  - 必要なテスト: DTO生成の単体テスト（任意）。mypy strict 通過
  - 依存: なし

- [x] **P3-02 AccountService: 口座CRUD・無効化・明細件数**
  - 対象Phase: Phase 3（設計書 8.3）
  - 目的: 一覧（無効含む切替）・登録・編集・無効化と口座別明細件数取得を提供する。
  - 対象ファイル: `app/services/account_service.py`（新規）、`app/repositories/account_repository.py`（件数集計クエリが不足していれば追加。commit禁止）
  - 完了条件: 登録時に有効な口座種・名義のみ許可（無効・不存在は `ValidationError`/`EntityNotFoundError`）。口座名の重複は許容。明細がある口座は物理削除せず無効化のみ（削除APIは提供しない）。`current_balance` は Decimal（NUMERIC(15,2)）。ORMでなく `AccountRead` を返す。`session_scope` で境界を管理。作成・更新・無効化をログ出力（P2-02）。
  - 必要なテスト: `tests/services/test_account_service.py`: 登録・編集・無効化、無効な口座種/名義の拒否、同名口座の許容、明細件数、Decimal精度、無効口座を一覧から除外/包含
  - 依存: P2-01, P2-02, P3-01

- [x] **P3-03 AccountService: 残高手動更新**
  - 対象Phase: Phase 3（設計書 4.3.5、8.3、11.1）
  - 目的: 残高手動更新ユースケースを追加する。更新前後の値を返し、口座IDと更新前後をアプリログへ記録する。
  - 対象ファイル: `app/services/account_service.py`、`app/schemas/account.py`
  - 完了条件: 更新後残高は Decimal・NUMERIC(15,2) 範囲内（範囲外は `ValidationError`）。戻り値に更新前後を含む。ログに口座ID・更新前・更新後を記録（口座番号等は含めない）。取引履歴からの自動補正はしない（履歴テーブルも作らない）。無効口座の更新可否は Q4 に従う。
  - 必要なテスト: 更新前後値、範囲外・不正値の拒否、ログ出力（caplog）、既存明細が残高に影響しないこと
  - 依存: P3-02

- [x] **P3-04 共通コンポーネント: account_selector**
  - 対象Phase: Phase 3（設計書 7.2）
  - 目的: 有効な口座のみを選択肢とする口座セレクタ（名義・口座種併記）。
  - 対象ファイル: `app/components/account_selector.py`
  - 完了条件: 有効口座のみ表示（編集時は現在選択中の無効口座を表示可能にするオプション）。表示ラベルは名義・口座種を併記。選択肢生成は純粋関数に分離。
  - 必要なテスト: 選択肢生成関数のテスト
  - 依存: P3-02

- [x] **P3-05 口座管理画面（/accounts）: 一覧・登録・編集・無効化**
  - 対象Phase: Phase 3（設計書 6.1、7.3）
  - 目的: `/accounts` ルートと一覧、新規登録・編集ダイアログ、無効化（確認ダイアログ）を実装し、サイドメニューのリンクを有効化する。
  - 対象ファイル: `app/views/accounts.py`（新規）、`app/main.py`（ルート登録）、`app/layout.py`（必要なら）
  - 完了条件: 一覧に名義・口座種・残高・登録明細数を併記。物理削除ボタンなし。保存ボタンは処理中無効化。`ApplicationError` を利用者向け文言で表示。
  - 必要なテスト: 手動確認手順を記載。ルート登録の smoke（import 可能性）
  - 依存: P2-03, P2-04, P2-05, P3-02

- [x] **P3-06 口座管理画面: 残高手動更新ダイアログ**
  - 対象Phase: Phase 3（設計書 6.2、8.3）
  - 目的: 更新前後の残高を表示する確認ダイアログ付きの残高更新UI。
  - 対象ファイル: `app/views/accounts.py`
  - 完了条件: 新残高入力（`money_input`、0は可）→ 更新前後表示の確認ダイアログ→ Service 呼出し。確認なしで更新されない。
  - 必要なテスト: 手動確認手順（Service は P3-03）
  - 依存: P3-03, P3-05

### Phase 4: 明細管理と振替

- [x] **P4-01 schemas/transaction.py（取引DTO）**
  - 対象Phase: Phase 4（設計書 3.3、4.3.4）
  - 目的: `TransactionCreate` / `TransactionUpdate` / `TransactionRead`（口座名・カテゴリ名・振替ペア情報含む）/ `TransactionSearchCriteria`（口座・期間・区分・カテゴリ・キーワード・ページ）/ `TransferCreate` / `TransferUpdate` を frozen dataclass で定義する。
  - 対象ファイル: `app/schemas/transaction.py`（新規）
  - 完了条件: 金額 Decimal、`memo` は空文字既定、振替用DTOは絶対額・振替元口座・振替先口座を持つ。
  - 必要なテスト: mypy strict 通過、DTO単体テスト（任意）
  - 依存: なし

- [x] **P4-02 TransactionService: 検索・一覧（フィルター・ページング）**
  - 対象Phase: Phase 4（設計書 7.3 明細一覧）
  - 目的: 口座・期間・区分・カテゴリ・キーワードでの検索と、ページングまたは件数制限を提供する。
  - 対象ファイル: `app/services/transaction_service.py`（新規）、`app/repositories/transaction_repository.py`（検索クエリ追加。N+1回避の eager loading）
  - 完了条件: 全フィルタの組合せが AND で効く。ページ上限（Q5）。結果は `TransactionRead` で、振替明細にはペア相手（口座名・ID）が含まれる。総件数も返す。
  - 必要なテスト: `tests/services/test_transaction_service.py` と repositories テストにフィルタ・ページング・eager loading
  - 依存: P4-01, P2-01

- [x] **P4-03 TransactionService: 収入・支出の登録（検証・重複）**
  - 対象Phase: Phase 4（設計書 8.4、CLAUDE.md 2.3）
  - 目的: INCOME / EXPENSE の単一明細登録ユースケース。
  - 対象ファイル: `app/services/transaction_service.py`
  - 完了条件: 符号（INCOME正・EXPENSE負）、金額0禁止、カテゴリ区分一致（INCOME→INCOMEカテゴリ、EXPENSE→EXPENSEカテゴリ、有効なもののみ）、口座有効、`memo` None→空文字（P2-08 の正規化を使用）。重複キー `(account_id, transaction_date, amount, memo)` は事前検査＋`uq_transaction_duplicate` の IntegrityError を `DuplicateTransactionError` へ変換。TRANSFER 区分はこのAPIでは拒否（`TransferService` へ誘導）。登録をログ出力。
  - 必要なテスト: 符号違い・金額0・カテゴリ区分不一致・無効カテゴリ・重複・TRANSFER拒否・memo空文字化
  - 依存: P4-01, P2-01, P2-08

- [x] **P4-04 TransactionService: 通常明細の更新・削除**
  - 対象Phase: Phase 4（設計書 8.4）
  - 目的: INCOME/EXPENSE 明細の編集・削除。
  - 対象ファイル: `app/services/transaction_service.py`
  - 完了条件: 更新後も符号・カテゴリ区分・金額0禁止・重複キーを満たす（自分自身は重複判定から除外）。**振替明細（`linked_transaction_id` あり／TRANSFER）を単独で更新・削除しようとしたら `TransferConsistencyError`**。削除しても `current_balance` は自動補正しない。
  - 必要なテスト: 更新の重複衝突、振替片側操作の拒否、削除後残高不変
  - 依存: P4-03

- [x] **P4-05 TransferService: 振替ペアの作成**
  - 対象Phase: Phase 4（設計書 8.4、CLAUDE.md 2.4）
  - 目的: 振替の2明細を同一DBトランザクションで生成する。
  - 対象ファイル: `app/services/transfer_service.py`（新規）、`app/repositories/transaction_repository.py`（必要最小限）
  - 完了条件: 出金側は負・入金側は正で絶対額・取引日・状態が一致。同一口座は `ValidationError`。`category_id = NULL`。2件 flush 後に相互に `linked_transaction_id` を設定し再 flush（`post_update=True`）。どちらかで重複キー違反や失敗した場合は2件とも rollback。作成をログ出力（ペアID）。
  - 必要なテスト: ペア整合（符号・金額・日付・相互リンク）、同一口座拒否、片側重複でのrollback（片側のみ残らない）、両口座の有効性検証
  - 依存: P4-01, P2-01, P2-02

- [x] **P4-06 TransferService: 振替ペアの更新・削除**
  - 対象Phase: Phase 4（設計書 8.4）
  - 目的: ペア単位の編集・削除。
  - 対象ファイル: `app/services/transfer_service.py`
  - 完了条件: どちら側のIDを指定してもペア両方へ反映。金額・日付・口座・memo変更時も2明細の整合（絶対額一致・符号反対）を維持。ペア不整合（リンク欠落・相手不在）の検出時は `TransferConsistencyError`。削除は2件同時で、相互参照FKを考慮した順序（リンクをNULL化してから削除など）で行う。`current_balance` は自動補正しない。
  - 必要なテスト: 編集がペア両方へ反映、削除で2件とも消える、不整合データでの拒否、更新失敗時の両件rollback
  - 依存: P4-05

- [x] **P4-07 通常明細⇔振替の区分変換**
  - 対象Phase: Phase 4（設計書 8.4）
  - 目的: 通常明細→振替、振替→通常明細の区分変更を「既存削除＋新規作成」相当の専用処理として提供する。
  - 対象ファイル: `app/services/transfer_service.py`（または `transaction_service.py` から委譲）
  - 完了条件: 単純 UPDATE を使わず、1トランザクション内で削除＋作成。途中失敗時は元の明細が無傷で残る（全rollback）。振替→通常の場合は2明細を削除し新規1件作成（どちら側を残すかの指定を引数化）。
  - 必要なテスト: 変換成功、作成側の失敗（重複・カテゴリ不正）で元データ保全、ペア片側が残らないこと
  - 依存: P4-04, P4-06

- [x] **P4-08 共通コンポーネント: category_selector**
  - 対象Phase: Phase 4（設計書 7.2）
  - 目的: INCOME/EXPENSE に応じてカテゴリを絞り込むセレクタ（階層表示）。
  - 対象ファイル: `app/components/category_selector.py`
  - 完了条件: 区分に一致する有効カテゴリのみ。TRANSFER の場合はカテゴリ入力を無効化。階層は親子名で併記。選択肢生成は純粋関数。
  - 必要なテスト: 選択肢生成関数のテスト
  - 依存: P2-03

- [x] **P4-09 共通コンポーネント: transaction_form**
  - 対象Phase: Phase 4（設計書 7.2、7.3）
  - 目的: 取引区分で項目を切替える入力フォーム（INCOME/EXPENSE: 口座・日付・金額・カテゴリ・memo、TRANSFER: 振替元・振替先・日付・金額・memo）。
  - 対象ファイル: `app/components/transaction_form.py`
  - 完了条件: 区分切替で項目が切替わり、符号は入力ではなく区分から決定（利用者は絶対額入力）。`money_input`/`category_selector`/`account_selector` を使用。入力値を `TransactionCreate` / `TransferCreate` へ変換する純粋関数を分離。
  - 必要なテスト: フォーム値→DTO 変換関数のテスト（符号決定・TRANSFER の絶対額）
  - 依存: P2-05, P3-04, P4-01, P4-08

- [x] **P4-10 明細一覧画面（/transactions）: 一覧・フィルター**
  - 対象Phase: Phase 4（設計書 6.1、7.3）
  - 目的: `/transactions` ルートとフィルター（口座・期間・区分・カテゴリ・キーワード）、ページング、明細テーブルを実装する。
  - 対象ファイル: `app/views/transactions.py`（新規）、`app/main.py`
  - 完了条件: 振替明細にペアであることを示す表示（相手口座）。空・読込中・エラー・正常の4状態。サイドメニューのリンク有効化。
  - 必要なテスト: 手動確認手順（Service は P4-02）
  - 依存: P2-04, P3-04, P4-02, P4-08

- [x] **P4-11 明細一覧画面: 登録・編集・削除ダイアログ**
  - 対象Phase: Phase 4（設計書 7.3、8.4）
  - 目的: 新規登録（収入・支出・振替）、編集、削除確認ダイアログを実装する。
  - 対象ファイル: `app/views/transactions.py`
  - 完了条件: 振替の編集・削除はペア単位であることをダイアログに明示。重複・ペア不整合・カテゴリ不一致を利用者向け文言で表示。保存ボタンの二重送信防止。区分変更は P4-07 を呼ぶ。
  - 必要なテスト: 手動確認手順（Service は P4-03〜P4-07）
  - 依存: P4-03, P4-04, P4-06, P4-07, P4-09, P4-10

- [x] **P4-12 結合テスト: 振替ペアのrollback・全区分操作**
  - 対象Phase: Phase 4（設計書 12.3）
  - 目的: 振替保存時のrollback、INCOME/EXPENSE/TRANSFER を通した結合テスト。
  - 対象ファイル: `tests/integration/test_transfer_flow.py`（新規）
  - 完了条件: 作成途中の強制失敗でペアが残らない、削除後に孤立リンクが残らない、重複制約が全経路で効く。
  - 必要なテスト: 上記シナリオ（本タスク自体がテスト）
  - 依存: P4-07

### Phase 5: 明細一括編集

- [x] **P5-01 一括編集DTOと行検証（Service）**
  - 対象Phase: Phase 5（設計書 8.5 手順1〜2）
  - 目的: 一括編集の行DTO（新規／変更／削除予定の状態、行番号）と、行単位検証（必須・型・区分・カテゴリ・金額符号・重複）を提供する。
  - 対象ファイル: `app/schemas/transaction.py`（`BulkRowDraft`、`BulkRowError` 追加）、`app/services/transaction_service.py` または新規 `app/services/bulk_edit_service.py`
  - 完了条件: 全行を検証し、セル単位のエラー（行番号・項目・メッセージ）を返す。DBへ書込まず、全行が妥当な場合のみ保存可能と判定。画面内の行同士の重複キーも検出。
  - 必要なテスト: 行検証の各エラー（必須欠落・符号・カテゴリ区分・金額0・画面内重複・DB既存との重複）
  - 依存: P4-03, P4-05

- [x] **P5-02 一括保存トランザクション（追加・更新・削除・振替）**
  - 対象Phase: Phase 5（設計書 8.5 手順3〜7）
  - 目的: 検証済みの行を1トランザクションで適用し、1件でも失敗したら全rollbackする。
  - 対象ファイル: `app/services/bulk_edit_service.py`
  - 完了条件: 追加・更新・削除を同一 `session_scope` で適用。振替行はペア単位で検証・保存・削除。結果DTOに追加/更新/削除件数を含む。成功後に再読込可能。途中失敗で全rollback（DBに一切変更が残らない）。口座残高は自動補正しない。
  - 必要なテスト: 全件成功、途中の重複/制約違反で全rollback、振替行を含む保存と失敗時のペア整合、削除予定行の適用
  - 依存: P5-01, P4-06

- [x] **P5-03 CSV→一括編集の受渡し用一時状態ストア**
  - 対象Phase: Phase 5（設計書 6.3）
  - 目的: DB保存前DTOリストをサーバー側一時状態（再起動をまたがない）として保持・取り出し・破棄する。
  - 対象ファイル: `app/schemas/csv_import.py`（受渡しDTO）、`app/services/import_session_store.py`（新規。方式は Q6 の決定に従う。トークン鍵・Lock・TTL・件数上限）
  - 完了条件: 保存・取得・保存完了後の破棄が行え、他セッションと混ざらない。CSV本体全文を保持しない（DTOのみ）。再起動で消えることをdocstringに明記。
  - 必要なテスト: 保存/取得/破棄、トークン分離、期限切れ・上限超過、複数スレッドからの同時アクセス
  - 依存: P5-01

- [x] **P5-04 一括編集画面（/bulk-edit）: グリッドと行操作**
  - 対象Phase: Phase 5（設計書 6.1、7.3）
  - 目的: 対象口座表示、行追加・先頭追加・途中挿入・削除、新規／変更／削除予定の状態表示。
  - 対象ファイル: `app/views/bulk_edit.py`（新規）、`app/main.py`
  - 完了条件: 行操作が機能し、既存明細の読込（口座・期間指定）ができる。サイドメニューのリンク有効化。
  - 必要なテスト: 手動確認手順（行操作ロジックは純粋関数に分離しテスト）
  - 依存: P4-02, P5-03, P2-05, P4-08

- [x] **P5-05 一括編集画面: 検証表示・保存前サマリー・一括保存・離脱警告**
  - 対象Phase: Phase 5（設計書 6.3、7.3）
  - 目的: セル単位の入力エラー表示、保存前サマリー（追加/更新/削除件数）、一括保存ボタン、保存結果表示、画面離脱時の未保存破棄警告。
  - 対象ファイル: `app/views/bulk_edit.py`
  - 完了条件: P5-01 のセルエラーを該当セルに表示。保存ボタンは処理中無効化。保存成功後は画面状態を再読込し一時状態を破棄。失敗時は全体失敗であることを明示。
  - 必要なテスト: 手動確認手順
  - 依存: P5-02, P5-04

- [x] **P5-06 結合テスト: 一括編集の全件rollback**
  - 対象Phase: Phase 5（設計書 12.3）
  - 目的: 一括保存の全件rollbackを結合テストで担保する。
  - 対象ファイル: `tests/integration/test_bulk_edit_flow.py`（新規）
  - 完了条件: 100件のうち1件の失敗で0件登録。振替を含む場合も孤立明細なし。
  - 必要なテスト: 上記シナリオ
  - 依存: P5-02

- [x] **P5-07 一括編集の同時編集検出（楽観的排他）**
  - 対象Phase: Phase 5（Q6 の決定）
  - 目的: 2人が同じ口座を同時に一括編集したとき、後から保存した側が先の変更を気付かずに上書きしないようにする。
  - 対象ファイル: `app/schemas/bulk_edit.py`、`app/services/bulk_edit_service.py`
  - 完了条件:
    - 変更行と削除予定行は、読込時の元の値（日付・区分・金額・カテゴリ・メモ・状態、振替は相手の口座も）を持つ。
    - 保存時の検証で DB の現在値と比べ、違っていたり明細がすでに消えていたりしたら、行エラー「他の操作で変更されています。再読込してください」とし、全件を保存しない。
    - 同時に保存しても重複明細ができないことを、DB の一意制約で担保していることも確かめる。
  - 必要なテスト: 他の操作で変更された行、削除された行、振替の片側が変わった場合、変更のない行は通ること。
  - 依存: P5-02

### Phase 6: CSVインポート

- [x] **P6-01 csv/mapper.py（列→内部項目の対応付け）**
  - 対象Phase: Phase 6（設計書 9.1）
  - 目的: reader の行（辞書／リスト）と列マッピング定義から内部項目（`transaction_date` / `amount` / `debit_amount` / `credit_amount` / `transaction_type` / `memo` / `balance` / `currency` 等）へ対応付ける純粋関数を実装する。
  - 対象ファイル: `app/csv/mapper.py`（新規）、`app/services/csv_preview_service.py`・`csv_import_preparation_service.py`（重複した対応付けロジックがあれば置換）
  - 完了条件: DBに触れない。`(csv_column_name, field_name)` 一意の前提で動作。必須列欠落・未マップ列を検出。ヘッダー名重複時の挙動を明記。既存プレビュー結果が変わらない。
  - 必要なテスト: `tests/csv/test_mapper.py`: 完全一致・欠落・余剰列・DEBIT_CREDIT で `amount` が定義されないこと
  - 依存: P2-07

- [x] **P6-02 CSV基盤の単体テスト整備（tests/csv/）**
  - 対象Phase: Phase 6（設計書 12.1）
  - 目的: reader / transformer / validator の設計書 12.1 項目を `tests/csv/` で網羅する。
  - 対象ファイル: `tests/csv/__init__.py`、`test_reader.py`、`test_transformer.py`、`test_validator.py`
  - 完了条件: 区切り・囲み・エスケープ・`newline=''` 相当の改行入りフィールド、桁区切り・小数点・通貨記号・負数表現、SIGNED_SINGLE の符号矛盾、DEBIT_CREDIT の片側・両側・両空・0、値マッピングと未知値拒否、必須列不足。P2-07 で作成したテストと重複する場合は移設・統合する。
  - 必要なテスト: 本タスク自体がテスト
  - 依存: P2-07, P6-01

- [x] **P6-03 validator 拡張: ファイルサイズ上限・金額方式×マッピング検証**
  - 対象Phase: Phase 6（設計書 9.7）
  - 目的: ファイルサイズ上限、ヘッダー行存在、必須列、金額方式と列マッピングの組合せ（9.4）の取込前検証をまとめる。
  - 対象ファイル: `app/csv/validator.py`、`app/config.py`（上限値。Q7）
  - 完了条件: 過大ファイルを読込前に拒否（`CsvFormatError`/`ValidationError`）。SIGNED_SINGLE で `amount` 無し・DEBIT_CREDIT で `debit_amount`/`credit_amount` 欠落または `amount` 定義ありを `CsvFormatError`。サンプル用プレビューの1MB上限と本取込上限の関係を明記（食い違い6の一部）。
  - 必要なテスト: 上限境界、各不整合マッピング
  - 依存: P6-01

- [x] **P6-04 CsvImportService: 全行解析（TRANSFER候補対応）**
  - 対象Phase: Phase 6（食い違い4・6。設計書 9.6〜9.7）
  - 目的: 本取込用に全行を解析し、画面用DTOリストを生成する。値マッピングが `TRANSFER` を返した行は行エラーにせず区分候補として保持し、保存前に振替先を要求する状態（振替先未指定）にする。
  - 対象ファイル: `app/services/csv_import_service.py`（新規）、`app/services/csv_import_preparation_service.py`（拡張または統合）、`app/schemas/csv_import.py`
  - 完了条件: 取込上限は Q7 に従い、サンプル用 `CsvPreviewService`（1MB・20行）は変更しない。行単位に 正常／重複／エラー／振替候補（要振替先） を区別。DEBIT_CREDIT（両値あり・両空・0）、未知区分値、日付・金額変換失敗、金額0を行エラーにする。CSV由来の振替自動判定はしない。口座はプレビュー前に必須。CSV本体・全行をログに出さない。
  - 必要なテスト: `tests/services/test_csv_import_service.py`: 単一金額列／2列方式／囲み文字／TRANSFER 値マッピング／未知値／各行エラー／大量行
  - 依存: P6-01, P6-03, P2-08

- [x] **P6-05 CsvImportService: 重複検知（既存明細照会）**
  - 対象Phase: Phase 6（食い違い6。設計書 9.7、12.4）
  - 目的: 既存明細との重複を Repository 経由で照会し（現状は呼出し側が `existing_keys` を渡す）、ファイル内重複も検出して「初期状態で取込対象外・理由表示」にする。
  - 対象ファイル: `app/services/csv_import_service.py`、`app/repositories/transaction_repository.py`（キー一括照会の追加。日付範囲で絞る）
  - 完了条件: 重複キー `(account_id, transaction_date, amount, memo)` を保存時と同じ memo 正規化（P2-08）で判定。重複行は取込対象外・理由（既存明細と重複／ファイル内重複）付き。重複行をDB登録しようとしても `uq_transaction_duplicate` で守られる。
  - 必要なテスト: 既存明細との重複、ファイル内重複、memo空文字と空白差の扱い、金額符号違いは重複でないこと
  - 依存: P6-04

- [x] **P6-06 CsvImportService: CSV残高の採用行と更新後残高**
  - 対象Phase: Phase 6（設計書 4.3.5、9.7）
  - 目的: `balance` 列がある場合に、採用する行と更新後残高を確定する解析結果を提供する。
  - 対象ファイル: `app/services/csv_import_service.py`、`app/schemas/csv_import.py`
  - 完了条件: 採用行の決定規則は Q8 に従い、更新前残高（口座の現在値）・更新後残高（Decimal）をDTOで返す。残高更新は「選択した場合のみ」。balance 変換失敗行は残高採用対象外。
  - 必要なテスト: 採用行規則、balance なし／空欄行、選択しない場合に更新されないこと
  - 依存: P6-04, Q8の回答

- [x] **P6-07 CsvImportService: 原子的保存と取込履歴**
  - 対象Phase: Phase 6（設計書 4.3.8、9.8）
  - 目的: 明細登録・残高更新・取込履歴登録を1トランザクションで実行する。
  - 対象ファイル: `app/services/csv_import_service.py`、`app/repositories/csv_import_history_repository.py`（既存を利用）
  - 完了条件: 途中失敗は全rollbackし履歴を残さない（失敗内容は件数・理由のみログ。CSV行は出さない）。成功時のみ `csv_import_histories` に `import_count`/`skip_count`/`error_count`/`imported_at`/`file_name` を登録。CSV本体はDBに保存しない。振替行は `TransferService` 経由（ペア同一トランザクション）で保存し、振替先未指定のまま保存要求された場合は拒否。保存は一括編集経由か直接かを Q9 に従い実装。
  - 必要なテスト: 全成功、途中失敗で明細・残高・履歴すべて未登録、残高更新あり／なし、振替行を含む保存、重複行のスキップ件数
  - 依存: P6-05, P6-06, P4-05, P5-02

- [x] **P6-08 CSVインポート画面（/import）: 選択・アップロード・検証結果**
  - 対象Phase: Phase 6（設計書 6.1、7.3）
  - 目的: フォーマット選択、取込先口座選択（必須）、ファイルアップロード、ヘッダー・必須列・構文設定の検証結果表示。
  - 対象ファイル: `app/views/csv_import.py`（新規）、`app/main.py`
  - 完了条件: 口座未選択ではアップロード・プレビューに進めない。過大ファイル・構文不整合を利用者向け文言で表示。サイドメニュー `/import` 有効化。
  - 必要なテスト: 手動確認手順
  - 依存: P3-04, P6-04

- [x] **P6-09 CSVインポート画面: 行別プレビュー・残高更新選択・一括編集への遷移**
  - 対象Phase: Phase 6（設計書 7.3、6.3）
  - 目的: 正常／重複／エラー／振替候補の行別状態、重複理由、CSV残高の採用行と更新前後の表示と更新選択、一括編集画面への遷移（P5-03の一時状態へ格納）。
  - 対象ファイル: `app/views/csv_import.py`
  - 完了条件: 重複行は初期で除外状態かつ理由表示。エラー行の内容が確認できる。残高更新は選択式で更新前後を確認可能。遷移時に未保存破棄の警告。
  - 必要なテスト: 手動確認手順
  - 依存: P6-05, P6-06, P5-03, P5-04, P6-08

- [x] **P6-10 一括編集画面: CSV由来行の振替先指定・取込保存**
  - 対象Phase: Phase 6（設計書 9.7、6.3）
  - 目的: TRANSFER 区分候補の行へ保存前に振替先口座を要求し、CSV由来行の一括保存で取込履歴・残高更新を実行する。
  - 対象ファイル: `app/views/bulk_edit.py`、`app/services/bulk_edit_service.py`（取込メタ付き保存の呼出し）
  - 完了条件: 振替先未指定の TRANSFER 行がある場合は保存不可（セルエラー）。振替先は取込先口座と異なること。通常行を一括編集で手動に振替へ変更できる。保存は P6-07 を使用。
  - 必要なテスト: 手動確認手順＋Service側は P6-07 のテスト
  - 依存: P6-07, P5-05, P6-09, Q10の回答

- [x] **P6-11 結合テスト: CSV取込（単一金額列・2列方式）**
  - 対象Phase: Phase 6（設計書 12.3、12.4）
  - 目的: サンプルプレビューから保存までの結合テスト。`docs/` のサンプルCSVを流用してよい。
  - 対象ファイル: `tests/integration/test_csv_import_flow.py`（新規）
  - 完了条件: 囲み文字入りCSV・支払金額/預り金額別列CSV・TRANSFER値マッピングを含み、エラー行・重複行を識別、保存はDBに反映、途中失敗は全rollback、再取込で重複がDB登録されない。
  - 必要なテスト: 上記シナリオ
  - 依存: P6-07

### Phase 7: ダッシュボード

- [x] **P7-01 Plotly 依存の追加とバージョン固定**
  - 対象Phase: Phase 7（設計書 2、5）
  - 目的: ダッシュボードのグラフ用に Plotly を追加し固定する（NiceGUI の `ui.plotly` 利用）。
  - 対象ファイル: `pyproject.toml`、`requirements.txt`
  - 完了条件: バージョンはQ11の決定に従い完全固定。`pip install -r requirements.txt` と import が成功。mypy/ruff に影響なし（型スタブが無い場合の設定を含む）。
  - 必要なテスト: import smoke、既存テスト全通過
  - 依存: Q11の回答

- [x] **P7-02 DashboardService: 総資産・口座別残高・月次収支**
  - 対象Phase: Phase 7（設計書 10.1〜10.2）
  - 目的: 総資産（有効口座の `current_balance` 合計）、口座別残高、指定月の INCOME 合計・EXPENSE 絶対値合計・収支差額を提供する。
  - 対象ファイル: `app/services/dashboard_service.py`（新規）、`app/schemas/dashboard.py`（新規）、`app/repositories/transaction_repository.py`・`account_repository.py`（集計クエリ追加）
  - 完了条件: 総資産は `COALESCE(SUM(current_balance),0)`（有効口座のみ、無効は除外）で Decimal。収支差額＝INCOME＋EXPENSE（EXPENSEは負で保持）。**TRANSFER は収支から除外**。含み損益は扱わない。
  - 必要なテスト: `tests/services/test_dashboard_service.py`: 振替除外、無効口座除外、口座0件、収支差額の符号、月境界
  - 依存: P4-05

- [x] **P7-03 DashboardService: カテゴリ別集計**
  - 対象Phase: Phase 7（設計書 7.3、13章 Phase7）
  - 目的: 期間指定のカテゴリ別支出（必要なら収入）集計。
  - 対象ファイル: `app/services/dashboard_service.py`、`app/schemas/dashboard.py`、`app/repositories/transaction_repository.py`
  - 完了条件: TRANSFER を除外。親カテゴリ集約の有無は Q12 に従う。支出は絶対額で返す。
  - 必要なテスト: カテゴリ別合計、振替除外、親子集約、期間境界
  - 依存: P7-02

- [x] **P7-04 DashboardService: 推計資産推移**
  - 対象Phase: Phase 7（設計書 10.3）
  - 目的: 現在残高と登録明細から過去方向へ逆算する推計推移を提供する。
  - 対象ファイル: `app/services/dashboard_service.py`、`app/schemas/dashboard.py`
  - 完了条件: 履歴スナップショットテーブルを作らない。結果DTOに「登録明細からの推計」であることを示すフラグ／注記を含める。振替は総資産に影響しないため、全口座合算では相殺されること（口座別は影響すること）を担保。粒度・期間は Q12 に従う。
  - 必要なテスト: 逆算の正確性、振替の相殺、明細なし、手動残高更新で実残高と乖離し得る旨のテスト用ケース
  - 依存: P7-02, Q12の回答

- [x] **P7-05 ダッシュボード画面（/）: KPI・口座別残高**
  - 対象Phase: Phase 7（設計書 7.3）
  - 目的: KPIカード（総資産・当月収入・当月支出・当月収支）と口座別残高一覧。暫定の開発状況ページを置き換える。
  - 対象ファイル: `app/views/dashboard.py`（新規）、`app/main.py`
  - 完了条件: 有効口座の残高合計と総資産が一致して表示される。期間フィルター（月選択）を持つ。空状態（口座・明細なし）を表示。
  - 必要なテスト: 手動確認手順
  - 依存: P7-02, P2-04

- [x] **P7-06 ダッシュボード画面: グラフと推計注意表示**
  - 対象Phase: Phase 7（設計書 7.3、10.3、15）
  - 目的: 月次収支推移グラフ、カテゴリ別支出グラフ、資産推移グラフと期間フィルター。
  - 対象ファイル: `app/views/dashboard.py`
  - 完了条件: 資産推移グラフに「登録明細からの推計」の注記を必ず表示。グラフは Plotly。データ0件でもエラーにならない。
  - 必要なテスト: 手動確認手順
  - 依存: P7-01, P7-03, P7-04, P7-05

- [x] **P7-07 結合テスト: 集計の整合**
  - 対象Phase: Phase 7（設計書 12.3、12.4）
  - 目的: 振替除外と総資産一致を結合テストで担保する。
  - 対象ファイル: `tests/integration/test_dashboard_flow.py`（新規）
  - 完了条件: 振替登録後も収支が変わらない。有効口座の残高合計が総資産と一致。含み損益に関する項目が存在しない。
  - 必要なテスト: 上記シナリオ
  - 依存: P7-04

### Phase 8: バックアップ、品質向上、リリース準備

- [x] **P8-01 BackupService: バックアップ作成**
  - 対象Phase: Phase 8（設計書 8.6、11.3）
  - 目的: SQLiteファイルのバックアップを作成する。
  - 対象ファイル: `app/services/backup_service.py`（新規）、`app/config.py`（バックアップ先）
  - 完了条件: 書込み中コピーを避ける（SQLite backup API 使用またはトランザクション/接続状態を考慮）。保存先とファイル名（タイムスタンプ付き）を明示して返す。`data/*.db` とバックアップをGit管理しない（`.gitignore` 確認）。ログ出力。保存先・世代はQ13に従う。
  - 必要なテスト: `tests/services/test_backup_service.py`: 作成したバックアップが開ける、内容一致、書込み中でも整合
  - 依存: P2-01, P2-02, Q13の回答

- [x] **P8-02 BackupService: 復元（自動退避・検証）**
  - 対象Phase: Phase 8（設計書 8.6、11.3）
  - 目的: 復元前に現在DBを自動退避し、復元ファイルを検証して復元する。
  - 対象ファイル: `app/services/backup_service.py`
  - 完了条件: 自動退避が失敗したら復元しない。SQLiteとして開けること・必要テーブルが存在することを検証し、不正は `BackupRestoreError`。復元失敗時は元DBを保全。復元完了後はアプリ再起動要求を結果に含める。操作をログ出力。
  - 必要なテスト: 正常復元、不正ファイル（非SQLite・テーブル不足）の拒否と元DB保全、自動退避ファイルの生成
  - 依存: P8-01

- [x] **P8-03 バックアップ画面（/settings/backup）**
  - 対象Phase: Phase 8（設計書 6.1）
  - 目的: バックアップ作成・一覧・復元のUI。設定トップからの導線追加。
  - 対象ファイル: `app/views/settings/backup.py`（新規）、`app/views/settings/index.py`、`app/main.py`
  - 完了条件: 復元は確認ダイアログ必須で、自動退避が行われる旨と再起動要求を表示。`BackupRestoreError` を利用者向け文言で表示。
  - 必要なテスト: 手動確認手順
  - 依存: P8-02, P2-03

- [x] **P8-04 例外メッセージ統一と未処理例外ハンドリング**
  - 対象Phase: Phase 8（設計書 7.4、11.2）
  - 目的: 全画面でのエラー表示を統一し、未処理例外が画面にスタックトレースを出さずログに記録されるようにする。
  - 対象ファイル: `app/components/notification.py`、`app/main.py`、各 views（個別 try/except の置換）
  - 完了条件: 各業務例外に対応する利用者向け文言が1箇所に集約される。全 View の保存処理が同じ補助関数を経由する。
  - 必要なテスト: 例外→文言マップの網羅テスト（全 `ApplicationError` サブクラスに文言がある）
  - 依存: Phase 3〜7 の views 完了

- [x] **P8-05 ログ整備の網羅確認**
  - 対象Phase: Phase 8（設計書 11.1）
  - 目的: 11.1 の対象（起動・終了、DB初期化・マイグレーション、CRUD成功・失敗、振替ペア作成・更新・削除、CSV取込開始・完了・件数・失敗理由、残高手動更新、バックアップ・復元、未処理例外）がすべて記録されることを確認し、不足を補う。
  - 対象ファイル: `app/services/*.py`、`app/main.py`、`run.bat`（マイグレーションログの扱い）
  - 完了条件: 全項目に対応するログがあり、機密情報・CSV全行が出力されない（caplog でCSV行内容が含まれないことを検証）。
  - 必要なテスト: 主要ユースケースごとの caplog テスト
  - 依存: P8-02, P6-07

- [x] **P8-06 総合結合テスト・設計書 12.3 の充足確認**
  - 対象Phase: Phase 8（設計書 12.1〜12.3）
  - 目的: 12.1〜12.3 の項目に未カバーがないかを洗い出し、不足テストを追加する。DBバックアップ・復元の結合テストを含む。
  - 対象ファイル: `tests/integration/`、`tests/services/`、`tests/csv/`、`tests/repositories/`
  - 完了条件: 12.1（残高更新・CSV重複判定含む）、12.2（論理無効化・複合一意・FK・eager loading）、12.3 の全項目に対応テストが存在し、対応表を第6章へ追記する。
  - 必要なテスト: 不足分の追加
  - 依存: P4-12, P5-06, P6-11, P7-07, P8-02

- [x] **P8-07 run.bat・README の最終整備**
  - 対象Phase: Phase 8（設計書 13章 Phase8、17章、食い違い10の最終解消）
  - 目的: 新規Windows環境での起動手順・テスト実行・バックアップ/復元・既知の制約（クレカ・証券時価評価対象外、残高は独立スナップショット等）を文書化する。
  - 対象ファイル: `README.md`、`run.bat`、`CLAUDE.md`（3章の現状を更新）
  - 完了条件: 新規環境（venv作成→依存導入→`run.bat`）の手順が再現可能。CLAUDE.md 3章を最新状況へ更新。
  - 必要なテスト: 手順書どおりにクリーンな環境で起動確認
  - 依存: P8-06

- [x] **P8-08 最終品質ゲートと設計書15チェックリスト確認**
  - 対象Phase: Phase 8（設計書 15、17）
  - 目的: pytest・ruff check・ruff format --check・mypy をすべて通し、15章チェックリスト16項目を確認する。
  - 対象ファイル: 変更なし（確認結果を本ファイルへ記録）。必要に応じ `.gitignore`（`data/*.db`、`logs/`、バックアップ除外）
  - 完了条件: 全コマンド成功、`git status` に DB・バックアップ・ログが含まれない、15章の各項目に「根拠（テスト名または実装箇所）」を記録。
  - 必要なテスト: 全テストスイート
  - 依存: P8-07

### MVP後の改善

- [x] **X-01 家庭内LANからのアクセス(LANモード起動)**
  - 対象: MVP後の改善(利用者承認済み 2026-12-13)。既定は従来どおり 127.0.0.1 のみ。
  - 目的: 環境変数 `FINANCE_HOST` / `FINANCE_PORT` で待受先を切り替え、`run_lan.bat` で家庭内LANの他端末から利用できるようにする。
  - 対象ファイル: `app/config.py`、`app/main.py`、`run_lan.bat`(新規)、`README.md`、`CLAUDE.md`、テスト
  - 完了条件: 環境変数未設定時は `127.0.0.1:8080`・ブラウザ自動起動の従来動作。`run_lan.bat` は `0.0.0.0` で待ち受け、ブラウザを自動起動しない。不正なポートは起動前にエラー。README に LAN 利用手順・ファイアウォール設定・注意点(認証なし・HTTP・同時編集非推奨・ポート開放禁止)を記載。
  - 必要なテスト: 設定の既定値・環境変数上書き・不正値
  - 依存: なし

---

## 5. 要確認事項（設計書に明記がない・判断が必要な点）

実装前にユーザーの判断が必要。決定後は本節を更新し、影響タスクの記述へ反映する。

- Q1 `csv_formats.currency_symbols` の NULL 可否（設計書 4.3.6 は NULL 可、実装は NOT NULL・既定 `'[]'`）: マイグレーション 0003 で NULL 可へ合わせるか、実装を正として設計書／CLAUDE.md を直すか。（P1-01）
  - 【決定】実装を正とする(NOT NULL・既定 `'[]'`)。マイグレーションは追加せず、設計書 4.3.6 の表とモデル例を実装に合わせて修正した。
- Q2 【決定 2026-12-12: 仕様選定はエージェントに一任】`sign_by_column` / `combine_columns` のパラメータ仕様。決定内容:
  - 共通: JSONのキーは下記以外を許可しない（未知キーは `CsvFormatError`）。参照する列は、既存の列マッピングと同じ方法（ヘッダーあり=ヘッダー名、ヘッダーなし=列番号）で指定する。
  - `sign_by_column`（`amount` 列にのみ設定可。SIGNED_SINGLE 方式のみ）:
    `{"type": "sign_by_column", "column": "入出金区分", "mapping": {"入金": "INCOME", "出金": "EXPENSE"}, "unknown_value": "error"}`
    - `column`: 区分を読む別列（必須、空文字不可、`amount` 自身の列は不可）。
    - `mapping`: CSV値 → `INCOME` / `EXPENSE`（必須、1件以上）。照合は前後の空白を除いた完全一致。`TRANSFER` は出力不可（符号で表せないため。振替は一括編集で変換）。
    - `unknown_value`: `"error"` のみ（省略時 `"error"`）。
    - 動作: 金額列の値は絶対額として扱い、INCOME→正、EXPENSE→負にする。金額列に負号があり、区分と矛盾する場合は行エラー。`transaction_type` 列もマッピングされていて結果が矛盾する場合は行エラー。
  - `combine_columns`（`memo` などテキスト項目にのみ設定可。金額・日付・区分の列には不可）:
    `{"type": "combine_columns", "columns": ["メモ", "備考"], "separator": " "}`
    - `columns`: 列マッピングの元列の値の後ろに、順番に結合する追加の列（必須、1〜4列、重複不可、元列自身は不可）。
    - `separator`: 区切り文字（省略時は半角スペース1文字、最大5文字）。
    - 動作: 空の値は飛ばして結合する。結合後に memo 正規化（Q3）を適用する。
  （P2-06, P2-07, P2-09）
- Q3 【決定 2026-12-12: 空白は詰める】memo 正規化: None→空文字。全角スペース・タブ・改行を含む連続空白を半角スペース1つに詰め、前後の空白を除去する。全角英数字の半角化などそれ以外の変換は行わない。保存値と重複キーは同一関数で生成する。（P2-08）
- Q4 【決定 2026-12-12: 推奨案を採用（ユーザーから異論なし）】無効化済み口座に対する残高手動更新・明細登録・CSV取込は、いずれも `ValidationError` で拒否する。口座を再有効化すれば操作可能。一覧・既存明細の参照・口座の編集（名称等）・再有効化は可能。セレクタは有効口座のみを選択肢にする（編集中の既存明細が無効口座を参照している場合の表示は可）。（P3-03, P3-04, P4-03）
- Q5 【決定 2026-12-12: 提案どおり（ユーザーから異論なし）】明細一覧はサーバー側ページング（Repository で LIMIT/OFFSET、総件数も取得）。既定 50 件/ページ。並び順は取引日の降順、次に ID の降順。（P4-02, P4-10）
- Q6 CSV→一括編集の一時状態の保持先（設計書 6.3 は「サーバー側の一時状態または画面状態」）: NiceGUI の client/user storage か、プロセス内ストアか。複数タブ・ブラウザ更新時の扱い。（P5-03）
  - 【決定】サーバーのメモリに置くが、利用者や画面の間で共有はしない。トークンを鍵にした一時ストアにする（一般的なサーバー側セッションの方式）。
    - 下書きごとに推測できないトークン（`secrets.token_urlsafe`）を発行し、そのトークンを鍵にして保持する。画面の遷移では `/bulk-edit?draft=<token>` のようにトークンだけを渡す。複数の利用者・複数のタブが同時に操作しても、互いのデータは混ざらない。同じタブで再読み込みしても、トークンが残っていれば復元できる。
    - ストアの読み書きは `threading.Lock` で排他する。保持期限（最終アクセスから60分）と件数の上限を設け、期限切れのものは掃除する。一括保存が成功したらそのトークンを破棄する。存在しないトークンや期限切れのトークンは、「再取込してください」と案内する。
    - 保持するのは DTO だけで、CSV 本体の全文は持たない。DB には書かない。再起動すると消える。
  - 【決定】同時編集の検出（楽観的排他）を行う。読込時の元の値を行DTOに持たせ、保存時に DB の現在値と比べる。他の利用者が変更または削除していたら、該当行のエラーとして全件を保存しない。スキーマ変更はしない。（P5-07）
- Q7 CSVファイルサイズ上限・取込最大行数の値（設計書 9.7 は「上限を設定する」のみで値なし。プレビューは現状1MB・20行）。（P6-03, P6-04）
  - 【決定】本取込の上限は 5MB・5000行（`app/config.py` の定数）。サンプル用プレビューの1MB・20行は変えない。
- Q8 CSV残高列の採用行ルール（設計書 7.3・9.7 は「採用する行と更新後残高をプレビューに明示」のみ）: 最終行／日付最新行／利用者が行選択のいずれか。取込対象外（重複行）の残高を採用対象に含めるか。（P6-06）
  - 【決定】採用するのは、取引日が最も新しい行。同じ日付が複数あれば、ファイル内で最後の行。重複のため取込対象外になった行も、採用の候補に含める。balance を変換できなかった行は候補から外す。残高を更新するかどうかは、利用者が毎回選ぶ。
- Q9 取込保存の経路（設計書 6.2・9.2・9.8 の整合）: CSVプレビュー画面から直接保存するのか、必ず一括編集画面を経由して保存するのか。取込履歴の登録は一括編集の保存処理に組み込むか。（P6-07, P6-10）
  - 【決定】保存は必ず一括編集画面を経由する。取込画面ではプレビューと確認までを行う。一括編集の保存では、明細の登録・残高の更新（選んだ場合）・取込履歴の登録を1トランザクションで行う。
- Q10 TRANSFER 行の振替先指定UIの詳細（設計書 9.7 は「プレビュー上で区分候補として表示し、保存前に振替先を要求する」のみ）: 行ごと指定か一括指定か、振替元が取込先口座で固定か（入金側CSVの場合の方向）、振替の相手側明細の `memo`・日付の既定値。（P6-10）
  - 【決定】振替先は、一括編集画面で行ごとに指定する。未指定のままでは保存できない。方向は金額の符号で決める。負なら取込先口座からの出金、正なら取込先口座への入金。相手側の明細の日付・メモは同じ値にする。一括指定の機能は作らない。
- Q11 Plotly のバージョン固定（設計書 2章・13章 Phase 7。CLAUDE.md は未追加とのみ記載）: NiceGUI 4.1.0 と互換する固定バージョンの選定。（P7-01）
  - 【決定】plotly パッケージは追加しない。NiceGUI 4.1.0 に同梱の plotly.js で描画し、グラフは辞書形式（data/layout/config）で組み立てる。P7-01 は依存を追加しないことの確認と記録のみ。
- Q12 ダッシュボードの粒度（設計書 10.3・7.3）: 資産推移の期間・粒度（日／月）、カテゴリ別集計で親カテゴリへ集約するか、期間フィルターの既定値と選択肢。（P7-03, P7-04）
  - 【決定】資産推移は月単位で、各月末時点の推計総資産を折れ線で示す。期間は期間フィルターに連動する。計算は、有効口座の現在残高から月末より後の明細を差し引く逆算。グラフには「登録明細からの推計」と注記し、無効口座との振替で差が出ることも注記する。
  - 【決定】カテゴリ別集計は支出のみ。最上位の親カテゴリへ合算し、カテゴリ未設定は「未分類」にまとめる。
  - 【決定】期間フィルターの既定は直近12か月（当月を含む）。選択肢は直近3か月／6か月／12か月／今年／昨年／全期間。対象は月次収支推移・カテゴリ別支出・資産推移。KPIの当月収入・当月支出・当月収支は常に当月、総資産と口座別残高は常に現在値。口座による絞り込みは設けない。
- Q13 バックアップの保存先・保持世代数・ファイル名規則（設計書 11.3 は「バックアップ先とファイル名を明示する」のみで具体値なし。8.6 に世代管理の記載なし）。ブラウザからのダウンロード提供・アップロード復元を行うか、ローカルパス指定か。（P8-01〜P8-03）
  - 【決定】保存先は `data/backups/`。環境変数 `FINANCE_BACKUP_DIR` で変更できる。ブラウザでのダウンロードとアップロードは行わない。
  - 【決定】ファイル名は、手動バックアップが `finance_backup_YYYYMMDD_HHMMSS.db`、復元前の自動退避が `finance_before_restore_YYYYMMDD_HHMMSS.db`。
  - 【決定】世代の自動削除はしない。削除は利用者がエクスプローラーで行う。バックアップを実行したとき、保存先のバックアップが今回の分を含めて4件以上あれば、その件数を利用者に通知する。数えるのは手動と自動退避の両方。
  - 【決定】取得するのは、画面からの手動操作と、復元前の自動退避だけ。起動時やマイグレーション前の自動取得はしない。
  - 【決定】復元するファイルは、画面に出す保存先フォルダの一覧から選ぶ。取得と書き戻しは SQLite の backup API で行う。復元前に、SQLite として開けるか、必要なテーブルがそろっているか、アプリより新しいスキーマでないかを検証する。復元後は再起動を求める。
- Q14 重複明細の扱い（設計書 16章は DB 一意制約を確定、同日・同額・同摘要の正当な取引は将来検討）: 一括編集で重複行を保存しようとした場合の画面上の扱い（エラー固定でよいか）。（P5-01, P6-05）
  - 【決定】重複行（画面内の行同士・DB既存明細との重複）は該当行のエラーとして表示し、1件でもエラーがあれば全件保存しない。
- Q15 取込履歴の閲覧画面（設計書 6.1 の画面一覧に履歴表示がない）: `csv_import_histories` を画面表示するか、DB保存のみで初期リリースでは表示しないか。（P6-07）
  - 【決定】初期リリースでは履歴の画面を作らず、DB に記録するだけにする。
- Q16 設計書 4.2 ER図の `CSV_FORMATS` に v3 追加列が載っていない不整合（CLAUDE.md 3.3 食い違い11）: テーブル定義 4.3.6 を正として、設計書側の図の修正を行うか。コード対応は不要。
  - 【決定】4.3.6 を正として、設計書 4.2 の ER 図の `CSV_FORMATS` に v3 の追加列を載せた。コードの変更はなし。
- Q17 設計書 9.5 と 4.3.7 の `remove_chars` と金額共通設定の優先順位（4.3.7 は「`csv_formats` の設定を優先」）: 重複登録された場合に保存拒否とするか警告のみとするか。（P2-06）
  - 【決定】警告のみとし、保存は拒否しない。実装済みの動作(P2-06。`CsvFormatColumnRead.warnings` で警告を返す)を正とする。値の変換では `csv_formats` の金額共通設定を優先する。

## 6. トレーサビリティ

### 6.1 CLAUDE.md 3.3 食い違いとタスク

| 番号 | 内容 | 解消タスク |
|---|---|---|
| 1 | 変換ルールUI | P2-09, P2-10 |
| 2 | transform_rule 検証不足 | P2-06 |
| 3 | 変換種別未実装（sign_by_column / combine_columns / date_format / balance / currency） | P2-07 |
| 4 | TRANSFER 行の扱い | P6-04, P6-10 |
| 5 | memo 正規化の不一致 | P2-08（P6-05 で適用確認） |
| 6 | プレビュー制限・重複照会 | P6-03, P6-04, P6-05 |
| 7 | カテゴリ業務ルール | P2-11, P2-12 |
| 8 | currency_symbols NOT NULL | P1-01 |
| 9 | CHECK制約名 | P2-01（制約名定数の集約） |
| 10 | README が古い | P0-02, P8-07 |
| 11 | 設計書 ER図の不整合 | Q16（設計書側の修正。コード対応なし） |

### 6.2 受入条件（設計書 12.4）

| 受入条件 | 対応タスク |
|---|---|
| CSVフォーマットを画面から追加し、コード修正なしで取込できる | P2-09, P2-10, P6-04, P6-07, P6-08, P6-11 |
| 囲み文字を含むCSVと支出・収入別列CSVを設定だけで正規化できる | P2-07, P6-02, P6-04, P6-11 |
| JSON直接記入なしで取引区分の値マッピングと基本的な金額正規化を設定できる | P2-06, P2-09, P2-10 |
| 重複明細はDB登録されず、プレビューで識別できる | P4-03, P6-05, P6-09, P6-11 |
| 振替を1回登録すると2口座に対応明細が生成される | P4-05, P4-11, P4-12 |
| 振替を編集・削除するとペア両方へ反映される | P4-06, P4-11, P4-12 |
| 有効口座の残高合計がダッシュボード総資産と一致する | P7-02, P7-05, P7-07 |
| 含み損益は登録・集計されない | P7-02, P7-07（含み損益項目を作らない） |

### 6.3 完了定義（設計書 17章）

| 完了定義 | 対応タスク |
|---|---|
| マスタ、口座、明細をUIから管理できる | P2-11, P2-12, P3-05, P3-06, P4-10, P4-11 |
| 収入、支出、振替を整合性を保って登録できる | P4-03〜P4-07, P4-12 |
| ユーザー定義CSVフォーマットで取込できる | P6-04〜P6-11 |
| 単一金額列と支出・収入2列の銀行CSVを設定により正規化できる | P2-07, P6-02, P6-04, P6-11 |
| CSV構文と金額正規化をサンプルプレビューで確認できる | 既存（CsvPreviewService / プレビューダイアログ）、P2-07 で balance・currency 等を拡充 |
| CSV取込前にプレビュー、一括編集、重複確認ができる | P5-04, P5-05, P6-08, P6-09, P6-10 |
| 現在残高と主要集計をダッシュボードで確認できる | P7-02〜P7-06 |
| SQLite DBをバックアップ・復元できる | P8-01〜P8-03 |
| 主要ServiceとCSV変換にテストがある | 各 Service タスクのテスト、P6-02, P8-06 |
| Windowsで再現可能な起動手順が文書化されている | P8-07 |

### 6.4 設計書 15章チェックリストとの対応

| 項目 | 対応タスク |
|---|---|
| 振替の符号・ペア作成・更新・削除規則のテスト化 | P4-05, P4-06, P4-07, P4-12 |
| 単一金額列・2列方式の制約テスト化 | P2-07, P6-02, P6-03 |
| 重複制約の制約名とエラー変換 | P2-01, P4-03 |
| 一括保存のrollbackテスト | P5-02, P5-06 |
| バックアップ復元前の自動退避 | P8-02 |
| 推計資産推移の注意表示 | P7-04, P7-06 |
| 通常画面でJSON直接入力を必須にしない | P2-09, P2-10 |
| CSV変換ルールで任意コードを実行しない | P2-06 |

### 6.5 設計書 12.1〜12.3 テスト対応表(P8-06)

テストファイルは `tests/` からの相対パス。`::` 以降はテスト関数名。

#### 12.1 単体テスト

| 設計書の項目 | テスト |
|---|---|
| 金額符号の検証 | `services/test_transaction_service.py::test_create_rejects_bad_amount`, `services/test_transfer_service.py::test_create_rejects_bad_amount`, `test_models_constraints.py::test_transaction_check_constraints_reject_invalid_values` |
| カテゴリ区分の一致 | `services/test_transaction_service.py::test_create_category_rules`, `services/test_category_service.py::test_rejects_parent_with_different_type` |
| カテゴリ循環参照の拒否 | `services/test_category_service.py::test_rejects_cycle`, `::test_rejects_self_reference`, `test_models_constraints.py::test_category_cannot_set_itself_as_parent` |
| 振替ペア生成・更新・削除 | `services/test_transfer_service.py::test_create_pair`, `::test_update_from_either_side`, `::test_delete_removes_both`, `integration/test_transfer_flow.py::test_full_crud_flow` |
| CSVの日付・金額・区分変換 | `csv/test_transformer.py::test_date_format_rule`, `::test_normalize_amount_separators_and_symbols`, `::test_value_map_known_values`, `services/test_csv_import_service.py::test_date_amount_and_zero_errors` |
| CSV構文設定(区切り・囲み・エスケープ) | `csv/test_reader.py::test_delimiters`, `::test_quoted_field_with_delimiter_and_doubled_quote`, `::test_custom_quote_char`, `::test_escape_char_inside_quotes`, `::test_quoting_none_treats_quotes_as_literal` |
| 桁区切り・小数点・通貨記号・負数表現の正規化 | `csv/test_transformer.py::test_normalize_amount_separators_and_symbols`, `::test_normalize_amount_negative_formats`, `::test_normalize_amount_keeps_decimal_precision` |
| 単一金額列方式の符号検証 | `csv/test_transformer.py::test_signed_single_type_column_conflicts_with_sign`, `::test_signed_single_zero_amount_is_row_error`, `::test_sign_by_column_ok`, `::test_sign_by_column_errors` |
| 2列方式の片側入力・両側入力・両側空欄・0金額 | `csv/test_transformer.py::test_debit_credit_patterns`, `::test_debit_credit_zero_on_either_side_is_row_error`, `services/test_csv_import_service.py::test_debit_credit_row_errors` |
| 取引区分値マッピングと未知値拒否 | `csv/test_transformer.py::test_value_map_unknown_value_is_rejected`, `::test_value_map_unknown_value_is_row_error_not_default_type`, `services/test_csv_import_service.py::test_unknown_type_value_is_row_error` |
| CSV必須列不足 | `csv/test_validator.py::test_required_columns_missing`, `::test_missing_date_mapping`, `services/test_csv_import_service.py::test_header_and_mapping_errors` |
| CSV重複判定 | `services/test_csv_import_service.py::test_duplicate_with_existing_transaction`, `::test_duplicate_within_file_marks_later_rows`, `::test_memo_blank_vs_space_difference`, `integration/test_csv_import_flow.py::test_existing_and_in_file_duplicates_are_not_saved` |
| 残高更新 | `services/test_account_service.py::test_update_balance_returns_before_and_after`, `::test_update_balance_rejects_inactive_account`, `::test_update_balance_is_independent_of_transactions`, `services/test_csv_import_service.py::test_balance_adopts_latest_date_row`, `integration/test_csv_import_flow.py::test_balance_updated_to_adopted_row_when_chosen` |

#### 12.2 Repositoryテスト

| 設計書の項目 | テスト |
|---|---|
| CRUD | `repositories/test_repository_crud.py`(`test_account_type_and_owner_crud`, `test_category_crud`, `test_account_and_transaction_crud_keep_decimal_amounts`, `test_csv_format_crud`)、各 Repository の検索系テスト |
| 論理無効化 | `repositories/test_master_repository.py::test_account_type_repository_deactivates_without_commit`, `::test_category_repository_deactivates_category`, `repositories/test_account_repository.py::test_account_repository_deactivates_account`, `repositories/test_csv_format_repository.py::test_csv_format_repository_deactivates_without_commit` |
| 複合一意制約 | `test_models_constraints.py::test_transaction_duplicate_constraint`, `::test_transaction_duplicate_key_allows_different_memo`, `::test_csv_mapping_unique_constraint`, `repositories/test_master_repository.py::test_category_repository_finds_same_level_name`(カテゴリの `(type, parent_id, name)` はアプリ側検証) |
| 外部キー制約 | `test_models_constraints.py::test_account_foreign_keys_are_enforced`, `::test_transaction_account_foreign_key_is_enforced`, `::test_category_parent_foreign_key_is_enforced` |
| eager loading | `repositories/test_transaction_repository.py::test_transaction_repository_eager_loads_relations`, `repositories/test_account_repository.py::test_account_repository_loads_master_data_eagerly`, `repositories/test_master_repository.py::test_category_repository_lists_roots_with_children_loaded`, `repositories/test_csv_format_repository.py::test_csv_format_repository_loads_columns_in_order` |

#### 12.3 結合テスト

| 設計書の項目 | テスト |
|---|---|
| CSV構文・金額設定のサンプルプレビュー | `services/test_csv_preview_service.py::test_signed_single_preview_normalizes_values`, `::test_debit_credit_preview_normalizes_each_side` |
| 単一金額列・2列方式のプレビューから保存まで | `integration/test_csv_import_flow.py::test_signed_single_with_quoted_fields_is_saved`, `::test_debit_credit_error_rows_are_excluded_and_counted` |
| 一括編集の全件rollback | `integration/test_bulk_edit_flow.py::test_one_invalid_row_of_100_registers_nothing`, `::test_failure_midway_rolls_back_creates_updates_and_deletes` |
| 振替ペア保存時のrollback | `integration/test_transfer_flow.py::test_transfer_create_failure_leaves_no_pair`, `integration/test_bulk_edit_flow.py::test_mixed_transfer_save_failure_keeps_pairs_intact`, `integration/test_csv_import_flow.py::test_failure_in_transfer_creation_rolls_back_everything` |
| DBバックアップと復元検証 | `integration/test_backup_restore_flow.py`(作成→変更→復元→再オープンで元データ、自動退避に変更後データが残る、整合性検査、SQLiteでないファイルの拒否)、`services/test_backup_service.py` |
| ダッシュボード集計で振替が除外される | `integration/test_dashboard_flow.py::test_transfer_does_not_change_income_expense_or_category_totals` |

#### テスト実行時の隔離

`tests/conftest.py` は app モジュールの import 前に `FINANCE_DB_PATH` / `FINANCE_LOG_PATH` / `FINANCE_BACKUP_DIR` をセッション専用の一時ディレクトリへ向ける。テストは利用者の `data/finance.db`・`data/backups/`・`logs/app.log` を開かない・作らない。

### 6.6 設計書 15章チェックリスト確認結果(P8-08, 2026-12-13)

全16項目を確認し、未充足なし。テストファイルは `tests/` からの相対パス。

| 項目 | 根拠 |
|---|---|
| Pythonおよび主要依存バージョンを固定した | `requirements.txt`(`==` 固定)、`pyproject.toml`(`requires-python`) |
| SQLite外部キー有効化を実装した | `app/database.py` の接続イベント `PRAGMA foreign_keys=ON`、`test_database.py::test_sqlite_foreign_keys_are_enabled`、`test_models_constraints.py::test_account_foreign_keys_are_enforced` |
| Alembicの利用方針を確定した | `alembic/versions/0001`, `0002`、`run.bat` の `alembic upgrade head`、`app/migration_status.py`、`test_migrations.py`、README「新規環境での起動手順」 |
| 金額を全レイヤーでDecimalとして扱う | `NUMERIC(15,2)` + `services/_money.py`、`repositories/test_repository_crud.py::test_account_and_transaction_crud_keep_decimal_amounts`、`repositories/test_account_repository.py::test_account_repository_rejects_float_balance`、`components/test_money_input.py::test_no_float_precision_loss`、`csv/test_transformer.py::test_normalize_amount_keeps_decimal_precision` |
| `transactions.date` を `transaction_date` に統一した | `test_migrations.py::test_initial_migration_uses_transaction_date_column` |
| 振替の符号、ペア作成、更新、削除規則をテスト化した | 6.4 および 6.5(12.1)の振替行: `services/test_transfer_service.py`, `integration/test_transfer_flow.py` |
| CSV変換ルールで任意コードを実行しない | `app/csv/transform_rules.py` は許可種別とパラメータのJSON検証のみ(`eval`/`exec`/動的importなし)、`csv/test_transform_rules.py::test_invalid_rules`, `services/test_csv_format_service.py::test_rejects_unknown_key_and_forbidden_value_map_output` |
| CSV構文設定と値変換ルールを分離した | `app/csv/reader.py`(構文のみ)と `transformer.py`(値変換)、`csv/test_reader.py`, `csv/test_transformer.py` |
| 単一金額列方式と支出・収入2列方式の制約をテスト化した | 6.5(12.1)の単一金額列・2列方式の行 |
| 囲み文字、桁区切り、小数点、通貨記号、負数表現のプレビューを用意した | `services/test_csv_preview_service.py::test_signed_single_preview_normalizes_values`, `::test_debit_credit_preview_normalizes_each_side`、`csv/test_reader.py::test_quoted_field_with_delimiter_and_doubled_quote`、`csv/test_transformer.py::test_normalize_amount_negative_formats` |
| 通常画面でJSON直接入力を必須にしない | `app/views/settings/csv_format_rules.py`(種別ごとの専用フォーム。JSONは詳細設定でフォームと双方向同期)、`csv/test_transform_rule_forms.py::test_rule_form_round_trip` |
| 重複制約の制約名とエラー変換を定義した | `uq_transaction_duplicate`(`test_models_constraints.py::test_transaction_duplicate_constraint`)、`app/services/_errors.py`、`services/test_errors.py::test_duplicate_key_becomes_duplicate_transaction_error`, `::test_zero_amount_becomes_validation_error` |
| マスタ削除は原則無効化とした | `services/test_category_service.py::test_deactivate_and_activate_category`, `services/test_account_type_service.py::test_deactivate_and_activate_account_type`, `repositories/test_master_repository.py::test_account_type_repository_deactivates_without_commit`, `repositories/test_account_repository.py::test_account_repository_deactivates_account` |
| 一括保存のrollbackテストを用意した | 6.5(12.3)の一括編集の全件rollback行 |
| バックアップ復元前の自動退避を実装対象に含めた | `app/services/backup_service.py`(復元前に `finance_before_restore_*` を作成)、`services/test_backup_service.py::test_restore_replaces_data_and_creates_safety`, `::test_restore_aborts_when_safety_backup_fails`、`integration/test_backup_restore_flow.py::test_restore_keeps_post_backup_data_in_automatic_safety_copy` |
| 推計資産推移の注意表示を画面要件に含めた | `app/views/dashboard.py` / `dashboard_model.py` の注記、`views/test_dashboard_view.py::test_asset_trend_note_mentions_estimate`、`services/test_dashboard_service.py`(推計フラグ) |

### 6.7 最終品質ゲート結果(P8-08, 2026-12-13)

- `pytest -q`: 962 passed, 1 warning(opentelemetry 由来)
- `ruff check .`: All checks passed / `ruff format --check .`: 162 files already formatted / `mypy`: no issues found in 152 source files
- `git status`: DB・バックアップ・ログは含まれない(`.gitignore` の `data/*.db`, `data/*.db-*`, `backups/`, `logs/` で除外。`git check-ignore` で `data/finance.db`, `data/backups/*`, `logs/app.log` を確認)
- 手順再現(P8-07): scratch に新規 venv を作成し `pip install -r requirements.txt` 後、`run.bat` で alembic 0001 -> 0002 を適用して起動し、`/` と `/settings/backup` が HTTP 200 を返すことを確認(起動プロセスは停止済み)
