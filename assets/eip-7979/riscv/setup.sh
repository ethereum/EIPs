# Non-root RISC-V toolchain: cross gcc + qemu-user extracted from
# Ubuntu 22.04 debs into /tmp/rv, plus LLVM 15 (opt and llc, RISC-V
# target built in) for the llvm cells.  Needs only network and /tmp.
#
# The counts in README.md come from gcc 11, qemu 6.2 and LLVM 15 as
# Ubuntu 22.04 (jammy) ships them.  On a 22.04 host apt-get download
# fetches exactly those.  On any other Ubuntu it would fetch that
# release's compilers and the interpreter cells would not reproduce, so
# this script then reads the jammy archive through a private apt state
# under /tmp -- still no root -- and pins every package to it.
set -e
mkdir -p /tmp/debs /tmp/rv
cd /tmp/debs

PKGS="qemu-user liburing2 binutils-riscv64-linux-gnu
      gcc-11-riscv64-linux-gnu cpp-11-riscv64-linux-gnu
      libgcc-11-dev-riscv64-cross libgcc-s1-riscv64-cross"
LLVM_PKGS="llvm-15 llvm-15-runtime libllvm15"

. /etc/os-release 2>/dev/null || true
if [ "${VERSION_CODENAME:-}" = jammy ]; then
    apt-get download $PKGS $LLVM_PKGS
else
    echo "host is ${PRETTY_NAME:-not Ubuntu 22.04}; pinning the toolchain to jammy"
    mkdir -p /tmp/apt-jammy/lists/partial /tmp/apt-jammy/cache/archives/partial
    cat > /tmp/apt-jammy/sources.list <<'EOF'
deb http://archive.ubuntu.com/ubuntu jammy main universe
deb http://archive.ubuntu.com/ubuntu jammy-updates main universe
EOF
    APT="apt-get -o Dir::Etc::sourcelist=/tmp/apt-jammy/sources.list
                 -o Dir::Etc::sourceparts=-
                 -o Dir::State::lists=/tmp/apt-jammy/lists
                 -o Dir::Cache=/tmp/apt-jammy/cache
                 -o Dir::Cache::archives=/tmp/apt-jammy/cache/archives"
    # a non-root run prints one "cannot remove /var/cache/apt/.../partial"
    # line as apt tidies a directory it does not own; it is harmless
    $APT update
    # LLVM 15 reached jammy in jammy-updates; the rest are in the release
    $APT download $(for p in $PKGS; do echo $p/jammy; done) \
                  $(for p in $LLVM_PKGS; do echo $p/jammy-updates; done)
fi

for d in *.deb; do dpkg -x "$d" /tmp/rv; done
cat > /tmp/rvenv.sh <<'EOF'
export LD_LIBRARY_PATH=/tmp/rv/usr/lib/x86_64-linux-gnu
LLVM=/tmp/rv/usr/lib/llvm-15/bin
GCC="/tmp/rv/usr/bin/riscv64-linux-gnu-gcc-11 -B /tmp/rv/usr/lib/gcc-cross/riscv64-linux-gnu/11/ -B /tmp/rv/usr/riscv64-linux-gnu/bin/ -O2 -static -nostdlib -nostartfiles -ffreestanding"
QEMU=/tmp/rv/usr/bin/qemu-riscv64
EOF
echo "done: . /tmp/rvenv.sh, then python3 harness.py"
echo "for the Zisk rows, see zisk-setup.sh"
