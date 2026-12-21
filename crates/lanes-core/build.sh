#!/bin/sh
# Builds the WebAssembly module the explorer embeds. Needs: rustup target add wasm32-unknown-unknown
set -e
cd "$(dirname "$0")"
cargo test --release
cargo build --release --target wasm32-unknown-unknown
cp target/wasm32-unknown-unknown/release/lanes_core.wasm ../../explorer/vendor/lanes/lanes_core.wasm
ls -l ../../explorer/vendor/lanes/lanes_core.wasm
