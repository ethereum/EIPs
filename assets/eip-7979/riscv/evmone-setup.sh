#!/bin/sh
# Build evmone for RISC-V, for the two evmone rows of README.md.
#
#   sh evmone-setup.sh [DIR]     then   RV_EVMONE=DIR/evmone-run python3 harness.py measure
#
# evmone is the interpreter the tables take as the status quo: its Baseline
# interpreter, and its Advanced one.  This fetches evmone v0.26.0 and intx
# v0.16.0, the 256-bit arithmetic it uses, and compiles the interpreter
# library, its Keccak, and evmone_run.cpp into one static RISC-V binary.
#
# evmone needs C++23, which the gcc 11 cross compiler the rest of the
# harness uses does not have.  The compiler here is clang, taken from the
# `ziglang` package on PyPI: `zig c++` is clang with a libc++ and a musl
# libc for RISC-V.  The flags are evmone's own for a release build
# (optimized, NDEBUG, no exceptions, no RTTI); zig turns both -O2 and -O3
# into the same optimized build.  The README tables were taken with
# ziglang 0.17.1 (clang 22.1.8).
#
# Needs python3 with pip, git, and network.  No root.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DIR=${1:-/tmp/evmone-rv}
mkdir -p "$DIR" && cd "$DIR"

python3 -m pip install --quiet --target "$DIR/zig" ziglang==0.17.1
ZIG="$DIR/zig/ziglang/zig"
[ -d evmone ] || git clone --quiet --depth 1 --branch v0.26.0 https://github.com/ethereum/evmone
[ -d intx ] || git clone --quiet --depth 1 --branch v0.16.0 https://github.com/chfast/intx

echo '#define PROJECT_VERSION "0.26.0"' > version.h
FLAGS="-target riscv64-linux-musl -std=c++23 -O2 -DNDEBUG -include $DIR/version.h
       -Wno-unknown-attributes
       -Ievmone/include -Ievmone/evmc/include -Iintx/include -Ievmone/lib"
mkdir -p obj
for src in evmone/lib/evmone/*.cpp evmone/lib/evmone_precompiles/keccak.cpp; do
    case $src in */cpu_check.cpp) continue ;; esac     # x86 only
    $ZIG c++ $FLAGS -fno-exceptions -fno-rtti -c "$src" -o "obj/$(basename "$src" .cpp).o"
done
$ZIG c++ $FLAGS -c "$HERE/evmone_run.cpp" -o obj/evmone_run.o
$ZIG c++ -target riscv64-linux-musl -O2 -static obj/*.o -o evmone-run
echo "built $DIR/evmone-run; set RV_EVMONE=$DIR/evmone-run"
