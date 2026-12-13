# 口座管理アプリ

Windows上で完全ローカルに動作する、個人から2名程度向けの口座管理アプリです。
収入・支出・登録口座間の振替を管理し、CSV取込、明細の一括編集、ダッシュボード、DBバックアップと復元を備えます。
口座番号・パスワード・認証情報は保持しません。

- 技術構成: Python 3.13 / NiceGUI / SQLAlchemy / SQLite / Alembic（バージョンは `requirements.txt` と `pyproject.toml` で固定）
- 設計書: `docs/spec_base.md`、開発者向けの現状と業務ルール: `CLAUDE.md`、タスク管理: `TASKS.md`

## 動作環境

- Windows 10 または Windows 11
- Python 3.13（`py` ランチャーから `py -3.13` で起動できること）
- ローカルファイルへ書込み可能な環境
- Webブラウザー（既定の `run.bat` では `http://127.0.0.1:8080` のみで待ち受け、他の端末からは接続できません。家庭内LANで使う場合は任意で LANモードを使えます。後述の「家庭内LANからの利用」を参照）

## 新規環境での起動手順

プロジェクトルート（`run.bat` のあるフォルダ）で実行します。

```bat
cd C:\path\to\my_finance_app
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
run.bat
```

`run.bat` は次の順で動作します。

1. `.venv` の存在を確認（なければ作成方法を表示して終了）
2. `FINANCE_DB_PATH` が未設定なら `data\finance.db` を使用（`data` フォルダがなければ作成）
3. `python -m alembic upgrade head` でDBを作成・最新スキーマへ更新（既存データは保全されます）
4. `python -m app.main` でアプリを起動

起動後、ブラウザーで `http://127.0.0.1:8080` を開きます（既定ではブラウザーが自動で開きます）。
停止する場合は、起動したコンソールで `Ctrl+C` を押します。

初期データ（口座種5件: 銀行口座、証券口座、現金・財布、クレジットカード、電子マネー）が必要な場合は、`python -m app.seed` で登録できます（再実行しても重複しません）。

## 環境変数

すべて任意です。未設定の場合は既定値を使用します。

| 変数 | 既定値 | 内容 |
|---|---|---|
| `FINANCE_DB_PATH` | `data\finance.db` | SQLite DBファイルのパス |
| `FINANCE_LOG_PATH` | `logs\app.log` | ログファイルのパス（1MB x 5世代でローテーション） |
| `FINANCE_BACKUP_DIR` | `data\backups` | バックアップの保存先フォルダ |
| `FINANCE_HOST` | `127.0.0.1` | 待受ホスト。`0.0.0.0` にするとLAN内の他端末から接続可能（`run_lan.bat` が設定） |
| `FINANCE_PORT` | `8080` | 待受ポート（1〜65535 の整数。不正値だと起動時にエラー） |

相対パスの既定値はプロジェクトルート基準です。`run.bat` を使う場合、`FINANCE_DB_PATH` を設定すると、マイグレーションとアプリの両方がそのDBを使用します。

### 開発用の試行（一時DB・一時バックアップで起動）

利用者の `data\finance.db` に触れずに動作を試す例です。

コマンドプロンプト:

```bat
set FINANCE_DB_PATH=%TEMP%\trial\finance.db
set FINANCE_LOG_PATH=%TEMP%\trial\app.log
set FINANCE_BACKUP_DIR=%TEMP%\trial\backups
mkdir "%TEMP%\trial"
run.bat
```

PowerShell:

```powershell
$env:FINANCE_DB_PATH = "$env:TEMP\trial\finance.db"
$env:FINANCE_LOG_PATH = "$env:TEMP\trial\app.log"
$env:FINANCE_BACKUP_DIR = "$env:TEMP\trial\backups"
New-Item -ItemType Directory -Force "$env:TEMP\trial" | Out-Null
.\run.bat
```

環境変数はそのコンソールの間だけ有効です。試行後は `%TEMP%\trial` を削除してかまいません。

## 家庭内LANからの利用

既定の `run.bat` は `127.0.0.1` のみで待ち受けます。同じ家庭内LANの他の端末（スマートフォン、別PC）から使いたい場合だけ、任意で LANモードを使います。

1. このアプリを動かすPC（ホストPC）で `run_lan.bat` を実行します。`FINANCE_HOST` が未設定なら `0.0.0.0`、`FINANCE_PORT` が未設定なら `8080` を設定したうえで `run.bat` と同じ手順で起動します。LANモードではブラウザーは自動で開きません。
2. 他の端末のブラウザーで `http://<ホストPCのIPアドレス>:8080` を開きます（IPアドレスは `ipconfig` の IPv4 アドレスで確認します）。
3. 接続できない場合は、ホストPCのWindowsファイアウォールで受信を許可します。**管理者として実行した PowerShell** で次を実行します（「アクセスが拒否されました」と出る場合は、管理者として実行していません）。

```powershell
New-NetFirewallRule -DisplayName "my_finance_app 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

   ホストPCのネットワークプロファイルは「プライベート」にしてください（パブリックでは上記規則が適用されません）。
4. ホストPCのIPアドレスが変わらないよう、ルーターでDHCP予約（固定割当て）を設定することを推奨します。

注意点:

- 認証がありません。同じネットワークに接続できる人は誰でも全データを閲覧・変更できます。
- 通信はHTTPで暗号化されません。信頼できる家庭内LANでのみ使用してください。
- 複数端末からの同時編集は非推奨です（排他制御は限定的です）。
- バックアップの復元はアプリの再起動を伴うため、ホストPCで1人で操作してください。
- ルーターのポート開放（ポートフォワーディング）は絶対に行わないでください。インターネットへ公開されます。

## 画面一覧

| 画面 | パス | 内容 |
|---|---|---|
| ダッシュボード | `/` | 総資産、口座別残高、月次収支、カテゴリ別支出、推計資産推移 |
| 明細一覧 | `/transactions` | 検索・絞込み、収入/支出/振替の登録・編集・削除 |
| 明細一括編集 | `/bulk-edit` | 複数明細の入力・編集・削除と一括保存、CSV取込結果の受取 |
| 口座管理 | `/accounts` | 口座の登録・編集・無効化、残高の手動更新 |
| CSVインポート | `/import` | フォーマット選択、アップロード、行別プレビュー、重複確認 |
| 設定トップ | `/settings` | 設定メニュー |
| 口座種管理 | `/settings/account-types` | 口座種の管理 |
| 名義管理 | `/settings/owners` | 名義の管理 |
| カテゴリ管理 | `/settings/categories` | 収入・支出カテゴリの階層管理 |
| CSVフォーマット管理 | `/settings/csv-formats` | CSV構文・金額正規化・列マッピング・変換ルール |
| バックアップ | `/settings/backup` | DBのバックアップ作成・一覧・復元 |

## 基本の使い方

1. **マスタ設定**: `/settings` から口座種・名義・カテゴリを登録します（マスタは削除せず無効化します）。
2. **口座**: `/accounts` で口座を登録し、現在残高を入力します。
3. **CSVフォーマット**: `/settings/csv-formats` で金融機関ごとのCSV形式（区切り・文字コード・ヘッダー行、金額方式、列マッピング、取引区分の対応表）を登録します。サンプルCSVでプレビューを確認できます。JSON直接入力は詳細設定扱いで、通常は不要です。
4. **取込**: `/import` でフォーマットと対象口座を選び、CSVをアップロードします（上限5MB・5000行）。行ごとの判定（取込可・重複・エラー・振替候補）を確認し、必要なら残高更新を選択して一括編集へ進みます。
5. **一括編集**: `/bulk-edit` で取込結果を確認・修正して保存します。1件でもエラーがあれば全件保存されません。重複行は初期状態で取込対象外です。
6. **ダッシュボード**: `/` で総資産と収支を確認します。

振替は `/transactions` または `/bulk-edit` から登録します。2口座に対応する2明細が同時に作られ、編集・削除は常に2明細まとめて行われます。

## バックアップと復元

画面 `/settings/backup` から操作します。

- 保存先: `data\backups\`（`FINANCE_BACKUP_DIR` で変更可）
- ファイル名: 手動バックアップは `finance_backup_YYYYMMDD_HHMMSS.db`、復元前の自動退避は `finance_before_restore_YYYYMMDD_HHMMSS.db`
- 世代は自動削除しません。バックアップ実行時に、保存先のバックアップ（手動と自動退避の合計）が今回の分を含めて4件以上あると、件数が通知されます。不要なファイルは利用者が手動で整理してください。
- 復元: 保存先の一覧から選び、確認ダイアログで実行します。復元前に現在のDBが自動退避されます。アプリより新しいスキーマのバックアップは復元できません。
- **復元後はアプリを再起動してください。** 古いスキーマのバックアップを復元した場合は、再起動時の `run.bat`（`alembic upgrade head`）で最新スキーマへ更新されます。
- 取得・書き戻しにはSQLiteのbackup APIを使用します。DBファイルとバックアップはGitへ追加しません（`.gitignore` で除外済み）。

## テストと品質確認

次の4コマンドがすべて成功することを確認します。

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m mypy
```

自動整形する場合は `.venv\Scripts\python.exe -m ruff format .` を実行します。テストは一時DB・一時ログ・一時バックアップフォルダを使用し、`data\finance.db`、`data\backups\`、`logs\app.log` には触れません。

## 既知の制約

- クレジットカード利用明細は対象外です（銀行引落の時点で支出として登録します）。
- 証券の保有銘柄・数量・時価評価・含み損益は扱いません。確定した売却益・配当は収入、確定損は支出として登録します。
- 口座残高は明細とは独立したスナップショットです。明細の登録・編集・削除では残高は自動更新されません（残高の手動更新、またはCSV取込時の残高採用で更新します）。
- ダッシュボードの資産推移は、現在残高から登録済み明細を逆算した推計です。
- CSVは1行目などにヘッダー行があるものだけ対応します。ヘッダーなしCSV（列番号指定）は未対応です。
- 負数の `△` / `▲` 表記には対応していません。
- CSVからの振替の自動判定は行いません（一括編集画面で手動変換します）。
- グラフはNiceGUI同梱のplotly.jsで描画するため、`plotly` パッケージのインストールは不要です。
- 取込履歴の閲覧画面はありません（DBには記録されます）。
- クラウド同期、複数端末同時編集、外部金融API連携、ユーザー認証は対象外です。

## ディレクトリ構成

```text
my_finance_app/
├── app/            # main, config, database, logger, exceptions, models, repositories,
│                   # schemas, services, views, components, csv
├── alembic/        # マイグレーション（versions/）
├── tests/          # pytest（services, repositories, csv, integration など）
├── data/           # SQLite DBとバックアップ（Git管理外）
├── logs/           # ログ（Git管理外）
├── docs/           # 設計書（spec_base.md）
├── run.bat
├── pyproject.toml
└── requirements.txt
```

依存方向は View → Service → Repository → Model → SQLite です。ViewからRepositoryやSessionを直接使わず、トランザクション境界はServiceが管理します。

## トラブルシューティング

- `No module named app`: プロジェクトルートでコマンドを実行してください。
- `No module named alembic` / `nicegui`: `.venv\Scripts\python.exe -m pip install -r requirements.txt` を実行してください。
- `table ... already exists`: 既存テーブルのあるDBへ初期マイグレーションを適用した可能性があります。DBファイルを削除せず、スキーマを調査してください。
- `FOREIGN KEY constraint failed` / `UNIQUE constraint failed`: 参照先マスタの存在、または重複する明細・名称がないか確認してください。
- 復元後に画面が古いまま: アプリを再起動してください。
- ログは `logs\app.log` に出力されます。画面にはスタックトレースを表示しません。
