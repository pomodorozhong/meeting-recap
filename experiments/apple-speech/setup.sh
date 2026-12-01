#!/bin/bash
# Build the Swift recognizer and install Apple's zh-TW and en-US transcription models (the install needs the network
# once; run.py then runs offline). Needs macOS 26 and the Swift 6 toolchain.
# Plan: docs/experiments/2026-12-01-apple-speech-synthetic.md.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
swift build -c release --package-path "$here"
for locale in zh-TW en-US; do "$here/.build/release/AppleSpeech" --install "$locale"; done
"$here/.build/release/AppleSpeech" --locales
