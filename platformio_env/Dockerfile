# platformio_env/Dockerfile
FROM python:3.9-slim

ENV TZ=Asia/Tokyo
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# Install required packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    unzip \
    zip \
    && apt-get autoremove -y \
    && apt-get clean -y \
    && rm -rf /var/lib/apt/lists/*

# Install PlatformIO CLI
# ビルドを再現できるようバージョンを固定する
RUN pip install --no-cache-dir platformio==6.2.0

# Copy template project
COPY template/ /template/
COPY compile_platformio.sh /compile_platformio.sh
RUN chmod +x /compile_platformio.sh

# Pre-compile all boards
# 実際のコンパイルと同じ /workspace で全ボード分をビルドし、プラットフォーム・ツールチェーンと
# /workspace/.pio（ライブラリとビルド済みオブジェクト）をイメージに含める。
# コンパイル時は .pio を残したまま src/ だけを差し替えるので、ユーザーのコードだけが再コンパイルされ、
# ライブラリのダウンロードやフレームワークの再ビルドは起きない。
WORKDIR /workspace
RUN cp -r /template/* /workspace/ && \
    mkdir -p /workspace/src && \
    printf '#include <M5Unified.h>\nvoid setup() { M5.begin(); }\nvoid loop() { M5.update(); }' > /workspace/src/main.cpp && \
    for env in $(sed -n 's/^\[env:\(.*\)\]$/\1/p' /workspace/platformio.ini); do \
        platformio run -e "$env" || exit 1; \
    done && \
    rm -rf /workspace/src /workspace/platformio.ini /workspace/.pio/build/*/firmware.*

WORKDIR /workspace

# Set the entrypoint to keep container running
ENTRYPOINT ["/bin/bash", "-c", "tail -f /dev/null"]
