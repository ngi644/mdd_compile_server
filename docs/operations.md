# 運用ガイド

本番サーバーでの更新の反映、点検、バックアップ、障害時の対応をまとめる。

このリポジトリは公開されている。IP アドレス、ドメイン、サーバー上のパス、パスワード、利用者の情報は、このファイルにもコミットにも書かないこと。サーバー固有の情報は、リポジトリの外で管理する。

以下のコマンドは、どれもサーバー上のリポジトリのディレクトリで実行する。

`docker compose exec -T` は標準入力を読み込む。複数行をまとめて貼り付けたりスクリプトにしたりすると、後ろの行が `exec` に読み込まれて実行されないことがある。そのため、入力を渡さない `exec` には `</dev/null` を付けている。

## 1. 構成

```
ブラウザ ─HTTPS→ nginx ─→ api_server(:8000) ─→ redis ─→ compile_worker ─→ コンパイル用コンテナ
                                 │                            │            （1 件ごとに作って消す）
                                 └────────── db (PostgreSQL) ←┘
```

| サービス | 役割 |
|---|---|
| `api_server` | Web 画面と API（FastAPI）。nginx からの転送だけを受ける（`127.0.0.1:8000`） |
| `compile_worker` | Celery のワーカー。要求ごとにコンパイル用のコンテナを作り、結果を DB に保存する。同時に 16 件まで処理する |
| `codal_env` | micro:bit 用のコンパイル環境のイメージ |
| `platformio_env` | M5Stack 用のコンパイル環境のイメージ |
| `redis` | API とワーカーの間で要求を受け渡す。外部には公開しない |
| `db` | コンパイル結果を保存する。PostgreSQL 15 |
| `db-init` | 起動時にテーブルを作る（すでにあれば何もしない） |
| `monitor` | サーバーの状態（CPU、メモリ、ディスク、コンパイルの混み具合）を 1 秒ごとに CSV に記録する（「12. 授業中の記録」を参照） |

- 外部から接続できるのは、SSH（22）、HTTP（80）、HTTPS（443）だけにする。クラウドのファイアウォール（Azure なら NSG）でも、そのように制限する。
- Redis と DB は Docker の内部ネットワークだけで使う。`docker-compose.yml` で `ports` を追加しないこと。
- `codal_env` と `platformio_env` のコンテナは待機しているだけで、実際のコンパイルには使われない。ワーカーは、これらのイメージから要求ごとに新しいコンテナを作る。

## 2. 初めて設置するとき

1. リポジトリを取得する。
2. `.env` を作る。

   ```
   cp .env.example .env
   chmod 600 .env
   ```

   `POSTGRES_PASSWORD` と `LIST_API_PASSWORD` に、それぞれ `openssl rand -hex 24` で作った文字列を設定する。`COMPOSE_PROJECT_NAME` は変えない。

3. ビルドして起動する。コンパイル用イメージのビルドには数分〜十数分かかる。

   ```
   docker compose build
   docker compose up -d
   ```

4. nginx でリバースプロキシを設定する。HTTPS の証明書は Let's Encrypt（certbot）で取る。転送先は `http://127.0.0.1:8000`。
5. 「6. 動作の確認」の手順で確認する。

- `.env` がないと、`docker compose ps` や `logs` などのコマンドもエラーで止まる。
- サービスには `restart: always` を付けているので、サーバーを再起動しても自動で起動する。

## 3. 更新を反映する

授業のない時間帯に行う。

```
git pull
docker compose build <作り直すサービス>
docker compose up -d
```

変更した場所に応じて、作り直すサービスを選ぶ。

| 変更した場所 | 作り直すサービス |
|---|---|
| `api_server/` | `api_server` |
| `compile_worker/` | `compile_worker` |
| `shared/` | `api_server` と `compile_worker` の両方 |
| `codal_env/` | `codal_env` |
| `monitor/` | `monitor` |
| `platformio_env/` | `platformio_env` |
| `docker-compose.yml` だけ | なし（`up -d` だけで反映される） |
| `init_db/` | なし。既存の DB には反映されないので、必要なら手で SQL を実行する |

- **ワーカーの作り直しを忘れないこと。** 以前、ワーカーのイメージが古いままで、M5Stack の要求がすべて `unregistered task` として捨てられていたことがある。
- どこが変わったかは、`git pull` の前に `git diff --stat HEAD origin/main` で確認できる（先に `git fetch` を実行する）。
- コンパイル中に `compile_worker` を作り直すと、処理中の要求が失われる。作り直す前に、`docker ps` でコンパイル用のコンテナ（`codal_` や `platformio_` で始まる名前）がないことを確認する。
- 反映が終わったら、古いイメージとビルドキャッシュを削除してディスクを空ける。

  ```
  docker image prune -f
  docker builder prune -f
  ```

## 4. ディスクの容量

- イメージの大きさは、`platformio_env` が約 4.8GB、`codal_env` が約 1.9GB。作り直している間は、古いイメージと一時的に共存する。
- ディスクは 64GB 程度あるとよい。空きが 10GB を下回ったら、上の `prune` を実行する。
- 確認するコマンドは次のとおり。

  ```
  df -h /
  docker system df
  ```

- ディスクがいっぱいになると、DB と Redis への書き込みも失敗する。

## 5. DB のパスワードを変える

`POSTGRES_PASSWORD` は、DB のデータを初めて作るときにしか使われない。既存の DB のパスワードを変えるときは、次の手順で行う。

```
# 1. API とワーカーのイメージを先に作っておく（必要な場合だけ。止まる時間を短くするため）
docker compose build api_server compile_worker

# 2. 新しいパスワードを作り、先に .env に書いておく（途中で止まっても値が残るように）
NEW=$(openssl rand -hex 24)
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$NEW/" .env

# 3. DB のユーザーのパスワードを変える
docker compose exec -T -e NEWPW="$NEW" db sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "ALTER USER \"$POSTGRES_USER\" PASSWORD '"'"'$NEWPW'"'"'"' </dev/null

# 4. 新しいパスワードでサービスを起動し直す
docker compose up -d
```

- 3 から 4 の間は、API とワーカーが DB に接続できない。続けて実行すれば数十秒で済む。授業のない時間帯に行う。
- DB のコンテナの中からの接続にはパスワードが要らないので、3 の手順は古いパスワードがわからなくても実行できる。
- **3 のあとは、必ず 4 まで実行すること。** 3 だけで止まると、API とワーカーは古いパスワードのままなので、コンパイルができなくなる。

## 5.1 一覧 API と API ドキュメントのパスワードを変える

一覧 API（`/api/compile/list`、`/api/compile/list/range/...`）と API ドキュメント（`/docs`、`/redoc`、`/openapi.json`）は Basic 認証で保護している。ユーザー名とパスワードは `.env` の `LIST_API_USER` と `LIST_API_PASSWORD` で決まる。

```
sed -i "s/^LIST_API_PASSWORD=.*/LIST_API_PASSWORD=$(openssl rand -hex 24)/" .env
docker compose up -d api_server
grep '^LIST_API_PASSWORD=' .env     # 新しいパスワードを確認する
```

- `LIST_API_PASSWORD` が空のときは、一覧 API と API ドキュメントは使えない（503 を返す）。
- `.env` に `LIST_API_PASSWORD` の行がなければ、先に `LIST_API_PASSWORD=` の行を追加する。
- パスワードは、使う人にだけ別の方法で伝える。

## 6. 動作の確認

```
docker compose ps                      # すべて running になっているか
docker compose logs --tail 50 compile_worker
docker ps --format '{{.Names}}' | grep -E '^(codal|platformio)_'   # 残っているコンパイル用コンテナ
```

- Web 画面から、micro:bit と M5Stack のプログラムをそれぞれ 1 回ずつコンパイルし、書き込みまで確認する。
- 再起動の直後は、最初の 1 回のコンパイルだけ時間がかかる（micro:bit で数秒、M5Stack で 10 数秒）。イメージのファイルがまだメモリに読み込まれていないため。

## 7. バックアップと復元

DB にはコンパイル結果（HEX ファイルなど）が入っていて、数 GB ある。

```
# バックアップ（圧縮形式）
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' </dev/null > backup-$(date +%Y%m%d).dump

# 復元（既存のデータは上書きされる）
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < backup-YYYYMMDD.dump
```

- バックアップのファイルは、サーバーの外（クラウドのストレージなど）に保管する。リポジトリには入れない。
- PostgreSQL のメジャーバージョンを上げる（16 以上にする）ときは、この方法でデータを移す。データボリュームは 15 で作られているので、イメージを変えるだけでは起動しない。

## 8. テストの記録を消す

動作確認でコンパイルを要求すると、DB に記録が残る。テストのときは `user_id` に決まった値（例: `deploy-check`）を使い、終わったら消す。

```
docker compose exec -T db sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DELETE FROM task_results WHERE user_id = '"'"'deploy-check'"'"'"' </dev/null
```

テストで書き込みページも開いたときは、書き込みのログ（`flash_logs`）にも記録が残る。上の削除の前に、次のコマンドで消しておく。

```
docker compose exec -T db sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DELETE FROM flash_logs WHERE task_id IN (SELECT task_id FROM task_results WHERE user_id = '"'"'deploy-check'"'"')"' </dev/null
```

## 9. VM のサイズとディスク

- 20 人がほぼ同時にコンパイルする授業なら、8 vCPU / 16GB で足りる。詳しくは [report-2026-12-04-server-sizing.md](report-2026-12-04-server-sizing.md) を参照。
- サイズの変更やディスクの拡張には、VM の停止が必要。授業のない時間帯に行う。
- ディスクを広げたあとは、Ubuntu の cloud-init が起動時にパーティションとファイルシステムを自動で広げる。広がっていなければ、次のコマンドで広げる。

  ```
  sudo growpart /dev/sda 1
  sudo resize2fs /dev/sda1
  ```

- パブリック IP が「動的」のときは、VM を停止すると IP が変わることがある。

## 10. OS の更新

- セキュリティ更新は定期的に適用する（`sudo apt update && sudo apt upgrade`）。
- カーネルが更新されたら再起動する。サービスは自動で起動するので、「6. 動作の確認」で確認する。
- 証明書は certbot が自動で更新する。`sudo certbot renew --dry-run` で、更新できる状態かを確認できる。

## 11. よくあるトラブル

| 症状 | 原因と対処 |
|---|---|
| M5Stack のコンパイルが終わらない。ワーカーのログに `unregistered task` | ワーカーのイメージが古い。`docker compose build compile_worker && docker compose up -d` |
| すべてのコンパイルが失敗する。ログに、イメージ `mdd_compile_server-...` が見つからないというエラー（`No such image` や `pull access denied`） | プロジェクト名が違う。`.env` の `COMPOSE_PROJECT_NAME` を確認してから、イメージを作り直す |
| API やワーカーが起動しない。ログに `password authentication failed` | `.env` のパスワードと DB のパスワードが合っていない。「5. DB のパスワードを変える」の 2 以降を行う |
| `docker compose` が `POSTGRES_PASSWORD を .env に設定してください` で止まる | `.env` がない。「2. 初めて設置するとき」の手順で作る |
| `db` が起動しない。ログにデータディレクトリの互換性のエラー | `.env` の `POSTGRES_VERSION` が、データボリュームを初期化したときの版と違う。`PG_VERSION` の値（`.env.example` を参照）に合わせる |
| `codal_` や `platformio_` で始まるコンテナが残っている | コンパイルの途中で異常終了した。`docker rm -f <名前>` で消す |
| ディスクがいっぱい | 「4. ディスクの容量」の `prune` を実行する |

## 12. 授業中の記録

授業中にコンパイルや書き込みが遅くなったり失敗したりしたときに、後から原因を調べられるよう、次の 2 つを記録している。

| 記録 | 内容 | 場所 |
|---|---|---|
| サーバーの状態 | CPU、メモリ、ディスク、コンパイルの混み具合（1 秒ごと） | `logs/metrics/metrics-YYYY-MM-DD.csv` |
| 書き込みのログ | 学習者がデバイスに書き込んだときの、開始・成功・失敗など | DB の `flash_logs` テーブル |

どちらも利用者を特定できる情報を含みうるので、リポジトリには入れない（`logs/` は `.gitignore` 済み）。

### 12.1 サーバーの状態（`monitor` サービス）

- `monitor` サービスが、ホストの `/proc` と DB・Redis を 1 秒ごとに読み、日本時間の日付ごとの CSV に追記する。
- 記録は `.env` の `METRICS_RETENTION_DAYS`（既定 90 日）より古いものから自動で消える。1 日 11 時間動かして、1 日あたり約 4MB。
- 記録するディスクは `.env` の `METRICS_DISK`（既定 `sda`）。`cat /proc/diskstats` で名前を確かめられる。

| 列 | 意味 |
|---|---|
| `time` | 記録した時刻（日本時間） |
| `cpu_user` / `cpu_system` | CPU 使用率（%）。アプリの計算 / OS の処理 |
| `cpu_iowait` | ディスクの読み書きを待っていた割合（%） |
| `cpu_steal` | 同じ物理サーバーのほかの VM に CPU を取られた割合（%） |
| `cpu_idle` | CPU の空き（%） |
| `procs_running` / `procs_blocked` | 実行中・実行待ちのプロセス数 / ディスクなどの待ちで止まっているプロセス数 |
| `load1` | 1 分間のロードアベレージ |
| `mem_used_mb` / `mem_available_mb` | 使用中のメモリ / 使えるメモリ（MB） |
| `disk_reads_s` / `disk_writes_s` | ディスクの読み書きの回数（1 秒あたり） |
| `disk_read_kb_s` / `disk_write_kb_s` | ディスクの読み書きの量（KB / 秒） |
| `disk_util` | ディスクが動いていた時間の割合（%） |
| `compiling` | 処理中のコンパイルの数 |
| `queued` | 順番待ちのコンパイルの数（同時に処理できる 16 件を超えた分） |

ある時間帯だけを取り出すには、次のようにする。

```
awk -F, 'NR == 1 || ($1 >= "YYYY-MM-DD 10:25:00" && $1 < "YYYY-MM-DD 10:27:00")' logs/metrics/metrics-YYYY-MM-DD.csv
```

コンパイルが遅くなった時間帯の値から、原因の見当をつけられる。

| 様子 | 考えられる原因 |
|---|---|
| `cpu_idle` がほぼ 0 | CPU（コア数）が足りない |
| `cpu_iowait` や `disk_util` が高い | ディスクの読み書きが詰まっている |
| `cpu_steal` が高い | 同じ物理サーバーのほかの VM の影響（Azure 側） |
| `queued` が 0 より大きい | 同時に処理できる数（16 件）を超えて順番待ちになっている |
| どれも余裕がある | Docker の内部の順番待ちなど、ほかの原因 |

コンパイルの段階ごとの時間（コンテナを作る、コンパイルする、片付ける）は、ワーカーのログ（`docker compose logs compile_worker`）に時刻つきで残っている。

### 12.2 書き込みのログ（`flash_logs` テーブル）

書き込みページ（micro:bit は `/webusb`、M5Stack は `/webserial`）のブラウザが、場面ごとに `/api/compile/{task_id}/flash-log` へ記録を送る。

| 場面（`event`） | 意味 |
|---|---|
| `page_view` | 書き込みページを開いた（M5Stack は `detail` にボード名） |
| `unsupported_browser` | ブラウザが WebUSB / WebSerial に対応していない |
| `download_click` | ファイルのダウンロードを選んだ |
| `flash_click` → `device_selected` → `flash_start` → `flash_success` | micro:bit：ボタンを押した → デバイスを選んだ → 書き込みを始めた → 終わった |
| `flash_error` | micro:bit：失敗した（`detail` にエラーの内容）。`flash_start` より前なら接続の段階、後なら書き込みの途中で失敗している |
| `flash_cancel` | micro:bit：デバイスを選ばずに選択の画面を閉じた（micro:bit がつながっていないときも、こうなる） |
| `flash_abandoned` | micro:bit：書き込みの途中でページを離れた（読み込み直し、閉じるなど）。届かないこともある |
| `install_click` → `install_dialog` → `install_preparing` → `install_erasing` → `install_writing` → `install_finished` | M5Stack：ボタンを押した → 接続して書き込みの画面が開いた → 準備 → 消去 → 書き込み → 終わった |
| `install_error` / `install_closed` | M5Stack：失敗した（`detail` にエラーの内容） / 書き込みの画面を閉じた |

- `elapsed_ms` は、書き込みページを開いてからの経過時間（ミリ秒）。`created_at` はサーバーが受け取った時刻。
- micro:bit で書き込みを途中でやめると、次の書き込みが接続の段階で `Bad response for ...` と失敗し続けることがある。USB ケーブルを抜き差しすると直る（書き込みページにもそう表示する）。
- 1 つのタスクにつき 200 件までしか記録しない（それ以上は捨てる）。
- M5Stack の書き込みは、ESP Web Tools の内部の状態を 0.5 秒ごとに見て記録している。ESP Web Tools の版（`webserial_template.html` で 10.5.2 に固定）を上げるときは、記録が取れているかを確かめること。

授業の時間帯の、場面ごとの件数と学習者数を数える例。

```
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT f.event, count(*) AS n, count(DISTINCT t.user_id) AS users
FROM flash_logs f JOIN task_results t USING (task_id)
WHERE f.created_at >= 'YYYY-MM-DD 10:00+09' AND f.created_at < 'YYYY-MM-DD 11:00+09'
GROUP BY f.event ORDER BY n DESC;
SQL
```

失敗の内容を多い順に並べる例。

```
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT event, detail, count(*) FROM flash_logs
WHERE event IN ('flash_error', 'install_error') AND created_at >= now() - interval '1 day'
GROUP BY event, detail ORDER BY count(*) DESC;
SQL
```
