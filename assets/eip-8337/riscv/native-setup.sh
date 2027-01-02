#!/bin/sh
# Build evmone for this machine's own processor, for the evmone rows of
# native.py's table of wall-clock times.
#
#   sh native-setup.sh [DIR]     then   NATIVE_EVMONE=DIR/evmone-time python3 native.py
#
# DIR is the directory evmone-setup.sh used (default /tmp/evmone-rv): this
# builds the sources it fetched, evmone v0.26.0 and intx v0.16.0, with the
# compiler it fetched and the flags it gives, but for x86-64 Linux and not
# RISC-V.  cpu_check.cpp is left out as it is there, so the two builds are
# of the same files.  Run evmone-setup.sh first.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DIR=${1:-/tmp/evmone-rv}
cd "$DIR"
ZIG="$DIR/zig/ziglang/zig"
[ -x "$ZIG" ] && [ -d evmone ] && [ -d intx ] || { echo "run evmone-setup.sh $DIR first"; exit 1; }

FLAGS="-target x86_64-linux-musl -std=c++23 -O2 -DNDEBUG -include $DIR/version.h
       -Wno-unknown-attributes
       -Ievmone/include -Ievmone/evmc/include -Iintx/include -Ievmone/lib"
mkdir -p nobj
for src in evmone/lib/evmone/*.cpp evmone/lib/evmone_precompiles/keccak.cpp; do
    case $src in */cpu_check.cpp) continue ;; esac
    $ZIG c++ $FLAGS -fno-exceptions -fno-rtti -c "$src" -o "nobj/$(basename "$src" .cpp).o"
done
$ZIG c++ $FLAGS -c "$HERE/evmone_time.cpp" -o nobj/evmone_time.o
$ZIG c++ -target x86_64-linux-musl -O2 -static nobj/*.o -o evmone-time
echo "built $DIR/evmone-time; set NATIVE_EVMONE=$DIR/evmone-time"
