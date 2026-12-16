//! The first line contains funding and NU7 refund hex. Subsequent lines
//! contain height, block hash and serialized block for heights 1 to 105.
use std::io::{self, BufRead};
use std::str::FromStr;
use zebra_chain::{
    block::{merkle::Root, Block, Hash as BlockHash, Height},
    parameters::{
        testnet::{ConfiguredActivationHeights, RegtestParameters},
        Network, NetworkUpgrade,
    },
    serialization::{ZcashDeserialize, ZcashSerialize},
    transaction::{Hash as TxHash, Transaction},
    transparent::Input,
};

fn transaction(hex: &str, upgrade: NetworkUpgrade) -> Transaction {
    let raw = hex::decode(hex).expect("transaction hex");
    let tx = Transaction::zcash_deserialize(&raw[..]).expect("transaction parses");
    assert_eq!(tx.zcash_serialize_to_vec().unwrap(), raw);
    assert_eq!(tx.network_upgrade(), Some(upgrade));
    assert_eq!(tx.version(), 5);
    assert!(!tx.has_shielded_inputs() && !tx.has_shielded_outputs());
    tx
}

fn main() {
    let mut lines = io::stdin().lock().lines().map(Result::unwrap);
    let first = lines.next().expect("funding and refund");
    let parts: Vec<_> = first.split_whitespace().collect();
    let [funding, refund] = parts.as_slice() else {
        panic!("expected two public transactions");
    };
    let funding = transaction(funding, NetworkUpgrade::Nu6_3);
    let refund = transaction(refund, NetworkUpgrade::Nu7);
    let (funding_id, refund_id) = (TxHash::from(&funding), TxHash::from(&refund));
    assert_eq!(u64::from(funding.outputs()[0].value), 1_000_000);
    assert_eq!(refund.outputs().len(), 1);
    assert_eq!(u64::from(refund.outputs()[0].value), 998_000);
    assert!(
        matches!(refund.inputs().as_slice(), [Input::PrevOut { outpoint, .. }]
                     if outpoint.hash == funding_id && outpoint.index == 0)
    );
    assert_eq!(refund.raw_lock_time(), 104);
    assert_eq!(refund.expiry_height(), None);
    let network = Network::new_regtest(RegtestParameters {
        activation_heights: ConfiguredActivationHeights {
            nu5: Some(1),
            nu6_3: Some(2),
            nu7: Some(105),
            ..Default::default()
        },
        ..Default::default()
    });
    let genesis = "029f11d80ef9765602235e1bc9727e3eb6ba20839319f761fee920d63401e327";
    let mut parent = BlockHash::from_str(genesis).unwrap();
    let mut height = 0;
    for line in lines {
        let fields: Vec<_> = line.split_whitespace().collect();
        let [number, hash, bytes] = fields.as_slice() else {
            panic!("invalid archive row");
        };
        height += 1;
        assert_eq!(number.parse::<u32>().unwrap(), height);
        let raw = hex::decode(bytes).expect("block hex");
        let block = Block::zcash_deserialize(&raw[..]).expect("Zebra block");
        assert_eq!(block.zcash_serialize_to_vec().unwrap(), raw);
        assert_eq!(block.coinbase_height(), Some(Height(height)));
        assert_eq!(block.header.previous_block_hash, parent);
        assert_eq!(
            block.header.merkle_root,
            block.transactions.iter().collect::<Root>()
        );
        assert_eq!(block.hash(), BlockHash::from_str(hash).unwrap());
        block
            .check_transaction_network_upgrade_consistency(&network)
            .unwrap();
        match height {
            102 => {
                assert_eq!(block.transactions.len(), 2);
                assert_eq!(block.transactions[1].as_ref(), &funding);
                println!("funding {height} {funding_id} {hash}");
            }
            105 => {
                assert_eq!(block.transactions.len(), 2);
                assert_eq!(block.transactions[1].as_ref(), &refund);
                println!("refund {height} {refund_id} {hash}");
            }
            _ => assert_eq!(block.transactions.len(), 1),
        }
        parent = block.hash();
    }
    assert_eq!(height, 105);
    println!("archive_verified {height} {parent}");
}
