//! Prove guest ELFs in SP1 on this machine's processor, and verify the
//! proofs.  Where sp1run estimates what proving would cost, this does it.
//!
//!     sp1prove core|compressed ELF...
//!
//! For each, one line of tab-separated fields: the path, `ok` or `err`,
//! then the instructions executed, SP1's gas, and the seconds taken to
//! set the program up (its keys), to prove the run, and to verify the
//! proof.  A `core` proof is the first stage, one proof per shard of the
//! run; a `compressed` proof folds those into one of constant size.
use sp1_sdk::{Elf, ProveRequest, Prover, ProverClient, ProvingKey, SP1Stdin};
use std::sync::Arc;
use std::time::Instant;

#[tokio::main]
async fn main() {
    let mut args = std::env::args().skip(1);
    let mode = args.next().expect("core|compressed");
    let client = ProverClient::builder().cpu().build().await;
    for path in args {
        let bytes: Arc<[u8]> = std::fs::read(&path).expect("read elf").into();
        let elf = Elf::Dynamic(bytes);
        let (_, report) = match client.execute(elf.clone(), SP1Stdin::new()).calculate_gas(true).await {
            Ok(r) => r,
            Err(e) => {
                println!("{path}\terr\texecute: {e:?}");
                continue;
            }
        };
        let t = Instant::now();
        let pk = client.setup(elf).await.expect("setup");
        let setup = t.elapsed().as_secs_f64();
        let t = Instant::now();
        let request = client.prove(&pk, SP1Stdin::new());
        let proof = match mode.as_str() {
            "core" => request.core().await,
            "compressed" => request.compressed().await,
            _ => panic!("core|compressed"),
        };
        let prove = t.elapsed().as_secs_f64();
        let proof = match proof {
            Ok(p) => p,
            Err(e) => {
                println!("{path}\terr\tprove: {e:?}");
                continue;
            }
        };
        let t = Instant::now();
        let verified = client.verify(&proof, pk.verifying_key(), None);
        let verify = t.elapsed().as_secs_f64();
        println!(
            "{path}\t{}\tinstructions={}\tgas={}\tsetup={setup:.2}s\tprove={prove:.2}s\tverify={verify:.3}s",
            if verified.is_ok() { "ok" } else { "err\tverify failed" },
            report.total_instruction_count(),
            report.gas().map(|g| g.to_string()).unwrap_or("-".into()),
        );
    }
}
