# sampler.py (monitor)
# サーバーの状態を一定の間隔で CSV に記録する。
# 授業中にコンパイルが遅くなったとき、CPU・ディスク・混み具合のどれが原因かを後から調べるために使う。
#
# - CPU、メモリ、ディスクの値は、ホストの /proc（HOST_PROC にマウント）から読む
# - 処理中のコンパイル数は DB、順番待ちのコンパイル数は Redis（Celery のキュー）から読む
# - ファイルは METRICS_DIR/metrics-YYYY-MM-DD.csv（日本時間の日付）に追記する
# - METRICS_RETENTION_DAYS より古いファイルは削除する
import csv
import glob
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg2
import redis

PROC = os.environ.get("HOST_PROC", "/host/proc")
DISK = os.environ.get("METRICS_DISK", "sda")
OUT_DIR = os.environ.get("METRICS_DIR", "/logs")
INTERVAL = float(os.environ.get("METRICS_INTERVAL", "1"))
RETENTION_DAYS = int(os.environ.get("METRICS_RETENTION_DAYS", "90"))
TZ = ZoneInfo(os.environ.get("METRICS_TZ", "Asia/Tokyo"))

COLUMNS = [
    "time",              # 記録した時刻（日本時間）
    "cpu_user",          # CPU 使用率 %: アプリの計算（nice を含む）
    "cpu_system",        # CPU 使用率 %: OS の処理（割り込みを含む）
    "cpu_iowait",        # CPU 使用率 %: ディスクの読み書き待ち
    "cpu_steal",         # CPU 使用率 %: 同じ物理サーバーのほかの VM に取られた分
    "cpu_idle",          # CPU 使用率 %: 空き
    "procs_running",     # 実行中・実行待ちのプロセス数
    "procs_blocked",     # ディスクなどの待ちで止まっているプロセス数
    "load1",             # 1 分間のロードアベレージ
    "mem_used_mb",       # 使用中のメモリ（MemTotal - MemAvailable）
    "mem_available_mb",  # 使えるメモリ
    "disk_reads_s",      # ディスクの読み込み回数 / 秒
    "disk_writes_s",     # ディスクの書き込み回数 / 秒
    "disk_read_kb_s",    # ディスクの読み込み量 KB / 秒
    "disk_write_kb_s",   # ディスクの書き込み量 KB / 秒
    "disk_util",         # ディスクが動いていた時間の割合 %
    "compiling",         # 処理中のコンパイル数（DB で結果が未保存のもの）
    "queued",            # 順番待ちのコンパイル数（Celery のキューの長さ）
]


def read_cpu():
    """ /proc/stat の CPU の累計時間と、プロセス数を読む """
    cpu, running, blocked = None, 0, 0
    with open(f"{PROC}/stat") as f:
        for line in f:
            if line.startswith("cpu "):
                v = [int(x) for x in line.split()[1:9]]
                user, nice, system, idle, iowait, irq, softirq, steal = v
                cpu = {"user": user + nice, "system": system + irq + softirq,
                       "iowait": iowait, "steal": steal, "idle": idle}
            elif line.startswith("procs_running"):
                running = int(line.split()[1])
            elif line.startswith("procs_blocked"):
                blocked = int(line.split()[1])
    return cpu, running, blocked


def read_disk():
    """ /proc/diskstats から対象ディスクの累計値を読む """
    with open(f"{PROC}/diskstats") as f:
        for line in f:
            p = line.split()
            if len(p) >= 13 and p[2] == DISK:
                return {"reads": int(p[3]), "read_sectors": int(p[5]),
                        "writes": int(p[7]), "write_sectors": int(p[9]), "io_ms": int(p[12])}
    return None


def read_mem():
    mem = {}
    with open(f"{PROC}/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0])  # kB
    return mem


def read_load1():
    with open(f"{PROC}/loadavg") as f:
        return float(f.read().split()[0])


class Counters:
    """ DB と Redis から混み具合を読む。接続が切れても記録は止めない """

    def __init__(self):
        self.db = None
        self.redis = redis.Redis(host=os.environ.get("REDIS_HOST", "redis"), port=6379, db=0,
                                 socket_timeout=0.5, socket_connect_timeout=0.5)

    def compiling(self):
        try:
            if self.db is None or self.db.closed:
                self.db = psycopg2.connect(
                    host=os.environ.get("POSTGRES_HOST", "db"), port=os.environ.get("POSTGRES_PORT", "5432"),
                    user=os.environ.get("POSTGRES_USER", "user"), password=os.environ["POSTGRES_PASSWORD"],
                    dbname=os.environ.get("POSTGRES_DB", "compile_results"), connect_timeout=2)
                self.db.autocommit = True
            with self.db.cursor() as cur:
                cur.execute("SELECT count(*) FROM task_results "
                            "WHERE result IS NULL AND created_at > now() - interval '10 minutes'")
                return cur.fetchone()[0]
        except Exception:
            try:
                if self.db is not None:
                    self.db.close()
            except Exception:
                pass
            self.db = None
            return ""

    def queued(self):
        try:
            return self.redis.llen("celery")
        except Exception:
            return ""


def cleanup_old_files():
    limit = (datetime.now(TZ) - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d")
    for path in glob.glob(os.path.join(OUT_DIR, "metrics-*.csv")):
        day = os.path.basename(path)[len("metrics-"):-len(".csv")]
        if day < limit:
            os.remove(path)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    counters = Counters()
    prev_cpu, _, _ = read_cpu()
    prev_disk = read_disk()
    prev_t = time.monotonic()
    if prev_disk is None:
        print(f"警告: ディスク {DISK} が {PROC}/diskstats に見つかりません。ディスクの列は空になります", flush=True)
    current_day, writer, fh = None, None, None
    last_cleanup = 0.0
    next_tick = time.time() + INTERVAL

    while True:
        time.sleep(max(0.0, next_tick - time.time()))
        next_tick += INTERVAL
        if next_tick < time.time():  # 大きく遅れたときは、まとめて追いつこうとせず次の間隔から再開する
            next_tick = time.time() + INTERVAL
        now = datetime.now(TZ)
        t = time.monotonic()
        dt = max(t - prev_t, 1e-6)

        cpu, running, blocked = read_cpu()
        total = sum(cpu.values()) - sum(prev_cpu.values())
        pct = {k: round(100.0 * (cpu[k] - prev_cpu[k]) / total, 1) if total > 0 else 0.0 for k in cpu}

        disk = read_disk()
        if disk and prev_disk:
            d = {k: disk[k] - prev_disk[k] for k in disk}
            disk_cols = [round(d["reads"] / dt, 1), round(d["writes"] / dt, 1),
                         round(d["read_sectors"] * 512 / 1024 / dt, 1), round(d["write_sectors"] * 512 / 1024 / dt, 1),
                         round(min(100.0, d["io_ms"] / (dt * 1000) * 100), 1)]
        else:
            disk_cols = [""] * 5

        mem = read_mem()
        row = [now.strftime("%Y-%m-%d %H:%M:%S"),
               pct["user"], pct["system"], pct["iowait"], pct["steal"], pct["idle"],
               running, blocked, read_load1(),
               (mem["MemTotal"] - mem["MemAvailable"]) // 1024, mem["MemAvailable"] // 1024,
               *disk_cols, counters.compiling(), counters.queued()]

        day = now.strftime("%Y-%m-%d")
        if day != current_day:
            if fh:
                fh.close()
            path = os.path.join(OUT_DIR, f"metrics-{day}.csv")
            new_file = not os.path.exists(path)
            fh = open(path, "a", newline="")
            writer = csv.writer(fh)
            if new_file:
                writer.writerow(COLUMNS)
            current_day = day
        writer.writerow(row)
        fh.flush()

        prev_cpu, prev_disk, prev_t = cpu, disk, t
        if time.time() - last_cleanup > 3600:
            cleanup_old_files()
            last_cleanup = time.time()


if __name__ == "__main__":
    main()
