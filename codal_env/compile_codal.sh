#!/bin/bash
# compile_codal.sh

# Check if the required environment variables are set
if [ -z "$ZIP_FILE" ] || [ -z "$OUTPUT_PATH" ]; then
    echo "ERROR: Missing required environment variables ZIP_FILE or OUTPUT_PATH."
    exit 1
fi

# Remove existing source files to avoid conflicts
rm -f ./source/main.cpp
rm -f ./source/Main.cpp

# Unzip the source code
unzip -o "$ZIP_FILE" -d ./source

if [ -e ./source/__MACOSX ]; then
    rm -r ./source/__MACOSX
fi

# ZIP 内のファイルは更新日時が古いことがあるため、取り出したファイルだけ更新日時を現在にする。
# source/samples など既存のファイルには触れず、イメージ内のビルド済みオブジェクトを再利用する。
unzip -Z1 "$ZIP_FILE" | grep -v '^__MACOSX/' | while IFS= read -r f; do
    if [ -f "./source/$f" ]; then
        touch "./source/$f"
    fi
done

rm -f MICROBIT.hex MICROBIT.bin

# ファイルの追加・削除を反映するため cmake を実行する。
# イメージ作成時に codal_extra_definitions.h を安定させてあるので、ライブラリは再ビルドされない。
cmake . -GNinja > /dev/null

# Compile the source code
ninja
cp MICROBIT.hex $OUTPUT_PATH

# remove compiled files
rm MICROBIT.hex
rm MICROBIT.bin

echo "Compilation finished."
