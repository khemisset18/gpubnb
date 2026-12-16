//! Recheck the public NU7 fixture and canonical Regtest archive with Zebra.
//! stdin starts with <funding hex> <claim hex> <refund hex>, then one record
//! <height> <block hash> <block hex> for each canonical height from 1 to 105.
use std::io::{self, BufRead};
use std::str::FromStr;
use std::sync::Arc;

use zebra_chain::{
    block::{merkle::Root, Block, Hash as BlockHash, Height},
    parameters::{
        testnet::{ConfiguredActivationHeights, RegtestParameters},
        Network, NetworkUpgrade,
    },
    serialization::{ZcashDeserialize, ZcashSerialize},
    transaction::{Hash as TxHash, Transaction},
    transparent::{Input, OutPoint, Output},
};
use zebra_script::CachedFfiTransaction;

const GENESIS: &str = "029f11d80ef9765602235e1bc9727e3eb6ba20839319f761fee920d63401e327";

fn transaction(raw: &str) -> Transaction {
    let bytes = hex::decode(raw).expect("hex transaction");
    let tx = Transaction::zcash_deserialize(&bytes[..]).expect("Zebra transaction");
    assert_eq!(
        tx.zcash_serialize_to_vec().unwrap(),
        bytes,
        "non-canonical bytes"
    );
    assert_eq!(
        (tx.version(), tx.network_upgrade()),
        (5, Some(NetworkUpgrade::Nu7))
    );
    assert!(!tx.has_shielded_inputs() && !tx.has_shielded_outputs());
    assert_eq!(tx.expiry_height(), None);
    tx
}

fn spends(tx: &Transaction, outpoint: OutPoint, output: &Output) {
    let inputs = tx.inputs();
    assert!(
        matches!(inputs.as_slice(), [Input::PrevOut { outpoint: actual, .. }] if *actual == outpoint),
        "wrong previous output"
    );
    CachedFfiTransaction::new(
        Arc::new(tx.clone()),
        Arc::new(vec![output.clone()]),
        NetworkUpgrade::Nu7,
    )
    .expect("Zebra script verifier")
    .is_valid(0)
    .expect("valid signature and script");
}

fn main() {
    let mut lines = io::stdin().lock().lines().map(Result::unwrap);
    let fixture = lines.next().expect("fixture");
    let parts: Vec<_> = fixture.split_whitespace().collect();
    let [funding, claim, refund] = parts.as_slice() else {
        panic!("three transactions required");
    };
    let (funding, claim, refund) = (
        transaction(funding),
        transaction(claim),
        transaction(refund),
    );
    let funding_id = TxHash::from(&funding);
    let claim_id = TxHash::from(&claim);
    let refund_id = TxHash::from(&refund);
    let funding_outputs = funding.outputs();
    assert_eq!(funding_outputs.len(), 2);
    let escrow = &funding_outputs[0];
    assert_eq!(u64::from(escrow.value), 1_000_000);
    let point = OutPoint {
        hash: funding_id,
        index: 0,
    };
    spends(&claim, point, escrow);
    spends(&refund, point, escrow);
    assert_eq!((claim.raw_lock_time(), refund.raw_lock_time()), (0, 104));
    let claim_outputs = claim.outputs();
    let refund_outputs = refund.outputs();
    assert_eq!((claim_outputs.len(), refund_outputs.len()), (1, 1));
    assert_eq!(u64::from(claim_outputs[0].value), 990_000);
    assert_eq!(u64::from(refund_outputs[0].value), 990_000);
    assert_ne!(claim_outputs[0].lock_script, refund_outputs[0].lock_script);

    let network = Network::new_regtest(RegtestParameters {
        activation_heights: ConfiguredActivationHeights {
            nu5: Some(1),
            nu7: Some(2),
            ..Default::default()
        },
        ..Default::default()
    });
    let mut parent = BlockHash::from_str(GENESIS).unwrap();
    let mut checked = 0;
    for line in lines {
        let parts: Vec<_> = line.split_whitespace().collect();
        let [height, hash, raw] = parts.as_slice() else {
            panic!("invalid archive line");
        };
        checked += 1;
        assert_eq!(height.parse::<u32>().unwrap(), checked);
        let bytes = hex::decode(raw).expect("public block hex");
        let block = Block::zcash_deserialize(&bytes[..]).expect("Zebra block");
        assert_eq!(block.zcash_serialize_to_vec().unwrap(), bytes);
        assert_eq!(block.coinbase_height(), Some(Height(checked)));
        assert_eq!(block.header.previous_block_hash, parent);
        assert_eq!(block.hash(), BlockHash::from_str(hash).unwrap());
        assert_eq!(
            block.header.merkle_root,
            block.transactions.iter().collect::<Root>()
        );
        block
            .check_transaction_network_upgrade_consistency(&network)
            .unwrap();
        if checked == 1 {
            let reward = block.transactions[0].as_ref();
            let coins = reward.outputs();
            spends(
                &funding,
                OutPoint {
                    hash: TxHash::from(reward),
                    index: 0,
                },
                &coins[0],
            );
            assert_eq!(
                u64::from(coins[0].value)
                    - funding_outputs
                        .iter()
                        .map(|o| u64::from(o.value))
                        .sum::<u64>(),
                10_000
            );
        }
        match checked {
            102 => {
                assert_eq!(block.transactions.len(), 2);
                assert_eq!(block.transactions[1].as_ref(), &funding);
                println!("funding {height} {hash} {funding_id} 1000000");
            }
            105 => {
                assert_eq!(block.transactions.len(), 2);
                assert_eq!(block.transactions[1].as_ref(), &refund);
                println!("refund {height} {hash} {refund_id} 990000");
            }
            _ => assert_eq!(block.transactions.len(), 1),
        }
        parent = block.hash();
    }
    assert_eq!(checked, 105);
    println!("claim_signed_offline {claim_id} 990000");
    println!("archive_verified {checked} {parent}");
}
