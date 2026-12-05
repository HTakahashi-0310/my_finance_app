# 口座管理アプリ

Python、NiceGUI、SQLAlchemy、SQLiteを使用する、Windows向けのローカル口座管理アプリです。

この時点で実装されているのは、設計書のPhase 0およびPhase 1です。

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

## 未実装の範囲

次の機能は後続Phaseの対象であり、まだ実装されていません。

- 設定画面
- 口座種、名義、カテゴリのCRUD Serviceと画面
- CSVフォーマット管理画面
- 口座管理画面
- 残高手動更新Service
- 明細管理画面
- 収入・支出のService
- 振替ペアの作成、更新、削除Service
- 明細一括編集
- CSV読込、変換、検証、プレビュー
- ダッシュボード
- バックアップと復元
- 本番向けログ整備

## 動作環境

- Windows 10またはWindows 11
- Python 3.13
- ローカルファイルへ書込み可能な環境
- Webブラウザー

アプリケーションはローカルホストで起動します。

## ディレクトリ構成

```text
my_finance_app/
├── .gitignore
├── .python-version
├── README.md
├── alembic.ini
├── pyproject.toml
├── requirements.txt
├── run.bat
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── database.py
│   ├── main.py
│   ├── seed.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── account.py
│   │   ├── base.py
│   │   ├── csv_format.py
│   │   ├── enums.py
│   │   ├── master.py
│   │   └── transaction.py
│   └── repositories/
│       ├── __init__.py
│       ├── account_repository.py
│       ├── base.py
│       ├── csv_format_repository.py
│       ├── master_repository.py
│       └── transaction_repository.py
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       └── 0001_initial_schema.py
├── data/
│   └── .gitkeep
├── logs/
│   └── .gitkeep
└── tests/
    ├── __init__.py
    ├── conftest.py
    ├── test_database.py
    ├── test_migrations.py
    ├── test_models_constraints.py
    ├── test_seed.py
    └── repositories/
        ├── __init__.py
        ├── test_account_repository.py
        ├── test_csv_format_repository.py
        ├── test_master_repository.py
        └── test_transaction_repository.py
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
0001_initial_schema (head)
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

初期画面はPhase 0・1の起動確認用です。業務画面はまだ実装されていません。

既定のアクセス先は `http://127.0.0.1:8080` です。停止する場合は、起動したコンソールで `Ctrl+C` を押します。

## 8. テスト実行

```powershell
python -m pytest -v
```

ファイル単位で実行する場合:

```powershell
python -m pytest tests\test_database.py -v
python -m pytest tests\test_migrations.py -v
python -m pytest tests\test_models_constraints.py -v
python -m pytest tests\test_seed.py -v
python -m pytest tests\repositories -v
```

テストはpytestの一時ディレクトリにSQLite DBを作成し、通常の `data\finance.db` は使用しません。

## 9. Ruff

```powershell
python -m ruff check .
python -m ruff format --check .
```

自動整形する場合:

```powershell
python -m ruff format .
```

## 10. mypy

```powershell
python -m mypy app tests
```

## 11. 構文確認

```powershell
python -m compileall app tests alembic
```

成功時は構文エラーが表示されません。

## 12. 推奨確認順序

```powershell
python -m compileall app tests alembic
python -m ruff format --check .
python -m ruff check .
python -m mypy app tests
python -m pytest -v
python -m alembic upgrade head
python -m app.seed
python -m app.main
```

## 13. 主なDB制約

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

## 14. Repositoryとトランザクション

Repositoryは `commit`、`rollback`、業務検証、NiceGUI操作を行いません。必要に応じて `flush` できます。

トランザクション境界はApplication Serviceまたは独立ユースケースが管理します。Phase 1では、seedが独立ユースケースとしてcommitとrollbackを管理します。

## 15. トラブルシューティング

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

## 16. DBファイルの取扱い

SQLite DB、バックアップ、ログはGitへ追加しません。利用者データを含むSQLite DBをソースコードリポジトリへcommitしないでください。

## 17. 次Phaseへの拡張方針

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
