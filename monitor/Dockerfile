# monitor/Dockerfile
# サーバーの状態（CPU、メモリ、ディスク、コンパイルの混み具合）を 1 秒ごとに CSV に記録する
FROM python:3.12-slim-bookworm

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sampler.py .

CMD ["python", "-u", "sampler.py"]
