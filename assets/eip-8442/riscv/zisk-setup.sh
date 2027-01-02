# Build ziskemu, the Zisk zkVM emulator, for the Zisk rows of README.md.
#
#   sh zisk-setup.sh            then   python3 harness.py zisk
#
# What it does, and why each step is there (found the hard way, 5 Dec 2026):
#   1. Installs the native libraries the build needs.  ziskemu itself only
#      emulates and counts steps, but its crate graph links the STARK
#      prover (pil2-proofman), whose C++ build wants MPI, nlohmann/json,
#      gmp, libsodium and OpenMP, and whose Rust side runs bindgen (libclang)
#      and cmake.  Needs root, or the packages already present.
#   2. Puts an `mpicc` shim first on PATH.  The prover's Makefile asks
#      `mpicc --showme:compile`, which is OpenMPI's dialect; Ubuntu's MPICH
#      does not answer it, so the include path comes back empty and the
#      build dies on mpi.h.  The shim answers in OpenMPI's form with
#      MPICH's paths.
#   3. Clones zisk at tag v1.4.0-alpha and builds the ziskemu crate.
#      At v1.0.0-alpha this took about eight minutes and 1.1 GB on two
#      cores; the cost the README tables give is the VARIABLE line of
#      `ziskemu -X` at v1.4.0-alpha.
#
# The result is /tmp/zisk-src/target/release/ziskemu, where harness.py
# looks by default (RV_ZISKEMU overrides).  Built this way the emulator
# is unmodified; nothing is stubbed.  Needs cargo (rustup.rs), git, and
# network.  Tested on Ubuntu 24.04 with Rust 1.97, at v1.0.0-alpha.  The
# costs in README.md were taken with ziskemu 1.4.0-alpha (64a1f16) built
# with the prover's crates stubbed out, which `ziskemu -X` does not use.
set -e

PKGS="build-essential pkg-config cmake libclang-dev libmpich-dev
      nlohmann-json3-dev libgmp-dev libsodium-dev libomp-dev"

command -v cargo >/dev/null || { echo "need cargo: https://rustup.rs"; exit 1; }

# 1. native dependencies
missing=$(for p in $PKGS; do dpkg -s "$p" >/dev/null 2>&1 || echo "$p"; done)
if [ -n "$missing" ]; then
    if [ "$(id -u)" = 0 ]; then
        apt-get install -y --no-install-recommends $missing
    elif command -v sudo >/dev/null; then
        sudo apt-get install -y --no-install-recommends $missing
    else
        echo "missing packages and no root to install them:"; echo "  $missing"; exit 1
    fi
fi

# 2. the mpicc shim
MPICH=/usr/lib/x86_64-linux-gnu/mpich
[ -f $MPICH/include/mpi.h ] || { echo "mpi.h not under $MPICH; adjust MPICH= above"; exit 1; }
mkdir -p /tmp/rv/bin
cat > /tmp/rv/bin/mpicc <<EOF
#!/bin/sh
# OpenMPI-style --showme answers for MPICH (see zisk-setup.sh)
case "\$1" in
  --showme:compile) echo "-I$MPICH/include";;
  --showme:link)    echo "-L$MPICH/lib -lmpich";;
  *) exec /usr/bin/mpicc "\$@";;
esac
EOF
chmod +x /tmp/rv/bin/mpicc
# The prover's build runs a bare `make -j`: a compiler for every file at
# once.  On a machine with 8 GB that ran 32 of them and the kernel killed
# the build for lack of memory (1 Jan 2027).  This gives the -j a number.
cat > /tmp/rv/bin/make <<'EOF'
#!/bin/sh
n=${ZISK_MAKE_JOBS:-2}
for a in "$@"; do
  shift
  case "$a" in -j) set -- "$@" "-j$n";; *) set -- "$@" "$a";; esac
done
exec /usr/bin/make "$@"
EOF
chmod +x /tmp/rv/bin/make
export PATH=/tmp/rv/bin:$PATH

# 3. clone and build
if [ ! -d /tmp/zisk-src ]; then
    git clone --depth 1 --branch v1.4.0-alpha https://github.com/0xPolygonHermez/zisk.git /tmp/zisk-src
fi
cd /tmp/zisk-src
cargo build --release -p ziskemu

ls -l target/release/ziskemu
echo "done: python3 harness.py zisk"
