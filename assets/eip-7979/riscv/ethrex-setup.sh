#!/bin/sh
# Build ethrex's Zisk guest in its evm-test mode, for the ethrex row of
# the Zisk tables in README.md.
#
#   sh ethrex-setup.sh [DIR]   then
#   RV_ETHREX=DIR/guest-zisk-evm-test python3 harness.py zisk
#
# The guest is crates/guest-program-v2/bin/zisk of lambdaclass/ethrex.  Its
# README gives the build, and this script follows it at the commit the
# README tables here were taken at: with Zisk's Rust toolchain and
# cargo-zisk installed (ziskup v1.4.0-alpha, toolchain zisk-4.1.0), copy
# the workspace to the fixed path the README names and run
# `cargo-zisk build --release --features evm-test` with its RUSTFLAGS.
#
# The tables' guest was built from that commit by hand, without ziskup:
# cargo was run directly with the flags cargo-zisk v1.4.0-alpha passes.
# This script as written has not been run.
set -e
DIR=${1:-/tmp/ethrex-rv}
COMMIT=6084404684abbc1cf5f4a4671031c0cb1d7246ff      # main, 1 Dec 2026
B=/tmp/ethrex-guest-zisk-build
mkdir -p "$DIR"
[ -d "$DIR/ethrex" ] || git clone --quiet https://github.com/lambdaclass/ethrex "$DIR/ethrex"
git -C "$DIR/ethrex" checkout --quiet $COMMIT
rm -rf $B && mkdir -p $B && cp -a "$DIR/ethrex/crates/guest-program-v2/." $B/
(cd $B/bin/zisk && RUSTFLAGS="-C target-feature=+unaligned-scalar-mem -C llvm-args=-enable-tail-merge=false \
  --remap-path-prefix=$B=/ethrex-guest \
  --remap-path-prefix=$(cd "${CARGO_HOME:-$HOME/.cargo}" && pwd -P)=/cargo \
  --remap-path-prefix=$(cd "${RUSTUP_HOME:-$HOME/.rustup}" && pwd -P)=/rustup" \
  cargo-zisk build --release --features evm-test)
cp $B/bin/zisk/target/elf/riscv64ima-zisk-zkvm-elf/release/guest-zisk "$DIR/guest-zisk-evm-test"
echo "built $DIR/guest-zisk-evm-test; set RV_ETHREX=$DIR/guest-zisk-evm-test"
