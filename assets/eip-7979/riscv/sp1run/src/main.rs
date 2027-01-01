//! Run guest ELFs in SP1's executor.  No proof is generated.
//!
//!     sp1run ELF...
//!
//! For each, one line of tab-separated fields: the path, `ok` or `err`,
//! then the exit code, the RISC-V instructions executed, the system
//! calls, SP1's gas (its own estimate of the cost of proving the run),
//! and what the guest wrote to descriptor 1, with `|` where one write
//! ended and the next began.
use sp1_sdk::{Elf, Prover, ProverClient, SP1Stdin};
use std::sync::Arc;

#[tokio::main]
async fn main() {
    let client = ProverClient::builder().light().build().await;
    for path in std::env::args().skip(1) {
        let bytes: Arc<[u8]> = std::fs::read(&path).expect("read elf").into();
        let (tx, rx) = tokio::sync::watch::channel(String::new());
        let run = client
            .execute(Elf::Dynamic(bytes), SP1Stdin::new())
            .calculate_gas(true)
            .stdout(tx);
        match run.await {
            Ok((_public_values, report)) => {
                let out = rx.borrow().trim_end().replace('\n', "|");
                println!(
                    "{path}\tok\texit={}\tinstructions={}\tsyscalls={}\tgas={}\tout={}",
                    report.exit_code,
                    report.total_instruction_count(),
                    report.total_syscall_count(),
                    report.gas().map(|g| g.to_string()).unwrap_or("-".into()),
                    out
                );
            }
            Err(e) => println!("{path}\terr\t{e:?}"),
        }
    }
}
