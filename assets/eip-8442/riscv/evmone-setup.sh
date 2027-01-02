#!/bin/sh
# Build evmone for RISC-V, for the two evmone rows of README.md.
#
#   sh evmone-setup.sh [DIR]     then   RV_EVMONE=DIR/evmone-run python3 harness.py measure
#                                and    RV_EVMONE_ZISK=DIR/evmone-zisk.o python3 harness.py zisk
#                                and    RV_EVMONE_SP1=DIR/evmone-sp1.o python3 harness.py sp1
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

# The same interpreter for the Zisk table.  Zisk runs bare RV64IMA, with no
# operating system: so the same sources and flags, without the compressed
# and floating-point instructions, and evmone_zisk.cpp in place of the
# driver and the C library.  tracing.cpp, which needs iostreams, is left
# out.  The result is one object, which harness.py links with each kernel.
ZFLAGS="$FLAGS -mcpu=generic_rv64+m+a -mabi=lp64 -mcmodel=medium -fno-pic
        -fno-exceptions -fno-rtti"
mkdir -p zobj
for src in evmone/lib/evmone/*.cpp evmone/lib/evmone_precompiles/keccak.cpp; do
    case $src in */cpu_check.cpp|*/tracing.cpp) continue ;; esac
    $ZIG c++ $ZFLAGS -c "$src" -o "zobj/$(basename "$src" .cpp).o"
done
$ZIG c++ $ZFLAGS -fno-builtin -c "$HERE/evmone_zisk.cpp" -o zobj/evmone_zisk.o
$ZIG ld.lld -r zobj/*.o -o evmone-zisk.o
echo "built $DIR/evmone-zisk.o; set RV_EVMONE_ZISK=$DIR/evmone-zisk.o"

# And for the SP1 table.  SP1 proves RV64IM, without the atomic
# instructions: the same again with -mcpu=generic_rv64+m, and -DSP1 for
# evmone_zisk.cpp's output and halt.
SFLAGS="$FLAGS -mcpu=generic_rv64+m -mabi=lp64 -mcmodel=medium -fno-pic
        -fno-exceptions -fno-rtti"
mkdir -p sobj
for src in evmone/lib/evmone/*.cpp evmone/lib/evmone_precompiles/keccak.cpp; do
    case $src in */cpu_check.cpp|*/tracing.cpp) continue ;; esac
    $ZIG c++ $SFLAGS -c "$src" -o "sobj/$(basename "$src" .cpp).o"
done
$ZIG c++ $SFLAGS -DSP1 -fno-builtin -c "$HERE/evmone_zisk.cpp" -o sobj/evmone_zisk.o
$ZIG ld.lld -r sobj/*.o -o evmone-sp1.o
echo "built $DIR/evmone-sp1.o; set RV_EVMONE_SP1=$DIR/evmone-sp1.o"
