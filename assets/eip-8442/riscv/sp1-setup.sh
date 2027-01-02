# Build sp1run, which runs a guest in the SP1 zkVM's executor, for the
# SP1 rows of README.md.
#
#   sh sp1-setup.sh             then   python3 harness.py sp1
#
# What it does:
#   1. Clones SP1 at the commit the README's figures were taken with.
#   2. Builds sp1run (sp1run/, a few lines over SP1's SDK) against it.
#      On two cores that took seven minutes with the crates already
#      fetched, longer the first time, and 3 GB of disk.
#
# The result is /tmp/sp1-rv/sp1run/target/release/sp1run, where
# harness.py looks by default (RV_SP1RUN overrides).  SP1 is unmodified.
# sp1run executes and costs a run; it generates no proof.
#
# Needs cargo (rustup.rs), git, network, and protoc with the protobuf
# include files (Ubuntu: protobuf-compiler, libprotobuf-dev), which the
# SDK's build wants.  Tested on Ubuntu 24.04 with Rust 1.100.
#
# Build from outside the SP1 clone, as here: inside it, SP1's
# rust-toolchain.toml asks rustup for components this build does not use.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DIR=${1:-/tmp/sp1-rv}
SP1_COMMIT=7534b7c89e2747b42a2b989abc9c2a7518118ab8     # main, 22 Dec 2026: v6.10.0 and after

command -v cargo >/dev/null || { echo "need cargo: https://rustup.rs"; exit 1; }
command -v protoc >/dev/null || { echo "need protoc: apt-get install protobuf-compiler libprotobuf-dev"; exit 1; }

mkdir -p "$DIR" && cd "$DIR"
if [ ! -d sp1 ]; then
    git clone --quiet https://github.com/succinctlabs/sp1.git sp1
    git -C sp1 checkout --quiet $SP1_COMMIT
fi
mkdir -p sp1run
cp -r "$HERE/sp1run/Cargo.toml" "$HERE/sp1run/src" sp1run/
[ -f sp1run/Cargo.lock ] || cp sp1/Cargo.lock sp1run/    # SP1's own versions of its dependencies
cd sp1run
cargo build --release

ls -l target/release/sp1run
echo "done: python3 harness.py sp1"
