# 口座管理アプリ

Python、NiceGUI、SQLAlchemy、SQLiteを使用する、Windows向けのローカル口座管理アプリです。

この時点で実装されているのは、設計書のPhase 0・Phase 1、およびPhase 2の大半（設定系画面とCSV基盤）です。詳細な現状と業務ルールは `CLAUDE.md` と `docs/spec_base.md` を参照してください。

## 実装済みの範囲

### Phase 0: 開発基準

- Pythonバージョンの指定
- 依存バージョンの固定
- RuffによるLintとフォーマット
- mypyによる型チェック
- pytestによるテスト
- Git除外設定
- Alembicの初期設定
- NiceGUIの最小起動確認ページ

### Phase 1: DB基盤とモデル

- SQLAlchemy 2.x形式のDeclarative Base
- SQLite EngineとSession factory
- SQLite外部キー制約の有効化
- 全8業務テーブル
- Enum相当値
- CHECK制約
- 一意制約
- 外部キー制約
- 振替ペアの自己参照リレーション
- 初期Alembicマイグレーション
- 初期口座種seed
- commitしないRepository基盤
- 一時SQLite DBを使用するテスト

### Phase 2: 設定系機能（大半）

- 画面: `/settings`、`/settings/account-types`、`/settings/owners`、`/settings/categories`、`/settings/csv-formats`（サンプルCSVプレビュー付き）
- Service: AccountType、Owner、Category、CsvFormat、CsvPreview、CsvImportPreparation
- CSV基盤: `app/csv` の reader、transformer、validator
- マイグレーション: `0001_initial_schema`、`0002_csv_format_v3_settings`

## 未実装の範囲

主な未実装機能は次のとおりです（詳細は `CLAUDE.md` の3.2を参照）。

- 口座管理（Service・画面）
- 明細管理（収入・支出）と振替ペアの作成・更新・削除
- 明細一括編集
- CSV取込保存（取込履歴・残高更新）
- ダッシュボード
- バックアップと復元
- ロギング整備

## 動作環境

- Windows 10またはWindows 11
- Python 3.13
- ローカルファイルへ書込み可能な環境
- Webブラウザー

アプリケーションはローカルホストで起動します。

## ディレクトリ構成

```text
my_finance_app/
├── app/            # config, database, main, seed, exceptions, models, repositories,
│                   # schemas, services, views, csv
├── alembic/        # マイグレーション（versions/ に 0001, 0002）
├── tests/          # pytest（services/, repositories/, migrations/ など）
├── data/           # SQLite DB（Git管理外）
├── logs/
├── docs/           # 設計書（spec_base.md）
├── run.bat
├── pyproject.toml
└── requirements.txt
```

## 1. 仮想環境の作成

PowerShellまたはコマンドプロンプトで、プロジェクトルートへ移動します。

```powershell
cd C:\path\to\my_finance_app
```

Python 3.13を指定して仮想環境を作成します。

```powershell
py -3.13 -m venv .venv
```

PowerShellで有効化する場合:

```powershell
.\.venv\Scripts\Activate.ps1
```

コマンドプロンプトで有効化する場合:

```bat
.venv\Scripts\activate.bat
```

PowerShellの実行ポリシーにより有効化できない場合も、以降のコマンドで `.venv\Scripts\python.exe` を直接使用できます。

Pythonの確認:

```powershell
python --version
```

期待結果:

```text
Python 3.13.x
```

## 2. 依存関係のインストール

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip freeze
```

失敗した場合は、仮想環境、Pythonバージョン、`requirements.txt` の配置、ネットワークやプロキシ設定を確認してください。

## 3. DBパスの確認

既定のDBパスは `data\finance.db` です。

PowerShellで別の場所を使う場合:

```powershell
$env:FINANCE_DB_PATH = "C:\data\my_finance\finance.db"
```

コマンドプロンプトの場合:

```bat
set FINANCE_DB_PATH=C:\data\my_finance\finance.db
```

## 4. Alembicマイグレーション

Alembic環境は初期化済みです。`alembic init alembic` は実行しません。

```powershell
python -m alembic current
python -m alembic upgrade head
python -m alembic current
```

期待されるrevision:

```text
0002_csv_format_v3_settings (head)
```

初期マイグレーションは空DBへの新規導入用です。既存DBに同名テーブルがある場合は、そのまま適用しないでください。

次のコマンドは業務テーブルを削除する破壊的操作です。利用者データが入ったDBでは実行しないでください。

```powershell
python -m alembic downgrade base
```

## 5. DB作成

DBはAlembicマイグレーションによって作成します。

```powershell
python -m alembic upgrade head
```

通常運用では `Base.metadata.create_all()` をDB初期化に使用しません。テストでは一時DBの準備に使用します。

## 6. seed実行

```powershell
python -m app.seed
```

初回の期待結果:

```text
seed completed: inserted=5, updated=0, unchanged=0
```

登録される口座種:

1. 銀行口座
2. 証券口座
3. 現金・財布
4. クレジットカード
5. 電子マネー

同じDBへ再実行した場合の期待結果:

```text
seed completed: inserted=0, updated=0, unchanged=5
```

seedは名義、カテゴリ、口座、明細、CSVフォーマット、CSV取込履歴を登録しません。

## 7. アプリ起動

```powershell
python -m app.main
```

または:

```powershell
.\run.bat
```

設定系の画面（`/settings` 以下）は利用できます。口座・明細・取込・ダッシュボードなどの業務画面は未実装で、`/` は暫定の開発状況ページです。

`run.bat` は `alembic upgrade head` を実行してから `python -m app.main` を起動します。

既定のアクセス先は `http://127.0.0.1:8080` です。停止する場合は、起動したコンソールで `Ctrl+C` を押します。

## 8. テストと品質確認

次の4コマンドがすべて成功することを確認します。

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m mypy
```

自動整形する場合:

```powershell
.venv\Scripts\python.exe -m ruff format .
```

テストはpytestの一時DB／インメモリDBを使用し、通常の `data\finance.db` は使用しません。`docs/` はRuffの対象外です。

## 9. 主なDB制約

### 口座種と名義

- 名称は一意
- 表示順の既定値は0
- 有効フラグの既定値はtrue

### カテゴリ

- 区分は `INCOME` または `EXPENSE`
- 親カテゴリは同じテーブルを参照
- 自分自身を直接の親にできない
- 複数階層の循環と親子区分の一致はServiceで検証する

### 口座

- 口座種と名義は必須
- 残高は `NUMERIC(15, 2)`
- Pythonでは `Decimal`
- 有効フラグによる論理無効化を使用する

### 取引

- 取引日列は `transaction_date`
- 区分は `INCOME`、`EXPENSE`、`TRANSFER`
- 金額0は禁止
- 金額は `NUMERIC(15, 2)`
- Pythonでは `Decimal`
- 状態は `CONFIRMED` または `PENDING`
- 振替相手は自己参照外部キー
- 振替相手IDは一意
- 自分自身を振替相手にできない
- 重複キーは `account_id`、`transaction_date`、`amount`、`memo`

### CSVフォーマット

- ヘッダー行番号は0以上
- 区切り文字は空文字不可
- 文字コードは空文字不可
- CSV内部項目名は固定された許可値のみ
- 変換ルールはJSON文字列として保存
- Python式や任意コードを実行しない

## 10. Repositoryとトランザクション

Repositoryは `commit`、`rollback`、業務検証、NiceGUI操作を行いません。必要に応じて `flush` できます。

トランザクション境界はApplication Serviceまたは独立ユースケースが管理します。Phase 1では、seedが独立ユースケースとしてcommitとrollbackを管理します。

## 11. トラブルシューティング

### `No module named app`

プロジェクトルートでコマンドを実行しているか確認してください。

```powershell
cd C:\path\to\my_finance_app
python -m app.main
```

### `No module named alembic` または `No module named nicegui`

```powershell
python -m pip install -r requirements.txt
```

### `table ... already exists`

空DB用の初期マイグレーションを既存テーブルがあるDBへ適用している可能性があります。DBファイルを削除してよいか不明な場合は削除せず、既存スキーマの調査と専用移行を行ってください。

### `FOREIGN KEY constraint failed`

参照先マスタの存在、削除順、共通Engine生成処理の利用を確認してください。

### `UNIQUE constraint failed`

口座種名、名義名、CSVフォーマット名、明細の重複キー、振替相手ID、CSV列マッピングの組合せを確認してください。

### PowerShellで仮想環境を有効化できない

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m app.main
```

## 12. DBファイルの取扱い

SQLite DB、バックアップ、ログはGitへ追加しません。利用者データを含むSQLite DBをソースコードリポジトリへcommitしないでください。

## 13. 次Phaseへの拡張方針

依存方向は次を維持します。

```text
NiceGUI View
    ↓
Application Service
    ↓
Repository
    ↓
SQLAlchemy Session / Model
    ↓
SQLite
```

ViewからRepositoryまたはSessionを直接呼び出しません。ServiceはDTO入力の検証、業務ルール、複数Repositoryの協調、トランザクション境界、予測可能なDB例外から業務例外への変換を担当します。Repositoryは永続化と検索に限定します。
