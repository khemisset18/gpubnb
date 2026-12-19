//! One-use Regtest fixture, built as an example of the pinned zebra-script crate.
//! The separate verify invocation receives only public, already signed data.
use std::{
    io::{self, BufRead},
    str::FromStr,
    sync::Arc,
};

use ripemd::Ripemd160;
use secp256k1::{Message, PublicKey, SecretKey};
use sha2::{Digest, Sha256};
use zebra_chain::{
    block::Height,
    parameters::{NetworkKind, NetworkUpgrade},
    serialization::{ZcashDeserialize, ZcashSerialize},
    transaction::{Hash, HashType, LockTime, Transaction},
    transparent::{Address, Input, OutPoint, Output, Script},
};
use zebra_script::CachedFfiTransaction;

const NU: NetworkUpgrade = NetworkUpgrade::Nu7;
const BEFORE: NetworkUpgrade = NetworkUpgrade::Nu6_3;
const LOCK: u32 = 104;
const CONTRACT: u64 = 1_000_000;
const FEE: u64 = 10_000;
const CONVENTIONAL: u64 = 2_000;

fn key() -> SecretKey {
    loop {
        if let Ok(key) = SecretKey::from_secret_bytes(rand::random::<[u8; 32]>()) {
            return key;
        }
    }
}

fn hash160(bytes: &[u8]) -> [u8; 20] {
    Ripemd160::digest(Sha256::digest(bytes)).into()
}

fn receiver(key: &SecretKey) -> Address {
    let public = PublicKey::from_secret_key(key).serialize();
    Address::from_pub_key_hash(NetworkKind::Regtest, hash160(&public))
}

fn output(value: u64, script: Script) -> Output {
    Output {
        value: value.try_into().expect("bounded laboratory value"),
        lock_script: script,
    }
}

fn push(script: &mut Vec<u8>, bytes: &[u8]) {
    assert!(!bytes.is_empty() && bytes.len() <= 255);
    if bytes.len() > 75 {
        script.push(0x4c); // OP_PUSHDATA1
    }
    script.push(bytes.len() as u8);
    script.extend_from_slice(bytes);
}

fn contract_script(leaf: &[u8]) -> Script {
    let mut script = vec![0xa9, 0x14]; // OP_HASH160 <20 bytes>
    script.extend_from_slice(&hash160(leaf));
    script.push(0x87); // OP_EQUAL
    Script::new(&script)
}

fn redeem(preimage: &[u8; 32], claim: &SecretKey, refund: &SecretKey) -> Vec<u8> {
    // The size check is what makes both legs accept the same secrets: without it the claimer of this
    // leg could use a 33-byte secret that LTC, BTC and DOGE refuse (pairs/preimage_size.py).
    let mut script = vec![0x63, 0x82, 0x01, 0x20, 0x88, 0xa8]; // OP_IF OP_SIZE 32 OP_EQUALVERIFY OP_SHA256
    push(&mut script, &Sha256::digest(preimage));
    script.push(0x88); // OP_EQUALVERIFY
    push(&mut script, &PublicKey::from_secret_key(claim).serialize());
    script.extend_from_slice(&[0xac, 0x67]); // OP_CHECKSIG OP_ELSE
    push(
        &mut script,
        &[u8::try_from(LOCK).expect("laboratory height")],
    );
    script.extend_from_slice(&[0xb1, 0x75]); // OP_CHECKLOCKTIMEVERIFY OP_DROP
    push(&mut script, &PublicKey::from_secret_key(refund).serialize());
    script.extend_from_slice(&[0xac, 0x68]); // OP_CHECKSIG OP_ENDIF
    script
}

fn accepts(tx: &Transaction, previous: &Output) -> bool {
    let upgrade = tx.network_upgrade().expect("pinned V5 branch");
    CachedFfiTransaction::new(
        Arc::new(tx.clone()),
        Arc::new(vec![previous.clone()]),
        upgrade,
    )
    .and_then(|checked| checked.is_valid(0))
    .is_ok()
}

fn signed(
    upgrade: NetworkUpgrade,
    point: OutPoint,
    previous: &Output,
    outputs: Vec<Output>,
    lock: u32,
    code: &[u8],
    key: &SecretKey,
    unlock: impl FnOnce(&mut Vec<u8>),
) -> Transaction {
    let make = |script: &[u8]| {
        Transaction::test_v5(
            upgrade,
            vec![Input::PrevOut {
                outpoint: point,
                unlock_script: Script::new(script),
                sequence: if lock == 0 { u32::MAX } else { 0xfffffffe },
            }],
            outputs.clone(),
            LockTime::Height(Height(lock)),
            Height(0),
        )
    };
    let unsigned = make(&[]);
    let digest = unsigned
        .sighash(
            upgrade,
            HashType::ALL,
            Arc::new(vec![previous.clone()]),
            Some((0, code.to_vec())),
        )
        .expect("Zebra ZIP-244 sighash");
    let mut signature = secp256k1::ecdsa::sign(Message::from_digest(digest.0), key)
        .serialize_der()
        .to_vec();
    signature.push(1); // SIGHASH_ALL
    let mut script = vec![];
    push(&mut script, &signature);
    unlock(&mut script);
    let tx = make(&script);
    assert!(
        accepts(&tx, previous),
        "signed transaction refused by Zebra script engine"
    );
    tx
}

fn print_tx(name: &str, tx: &Transaction) {
    let raw = tx.zcash_serialize_to_vec().expect("serialize fixture");
    println!("{name} {} {}", Hash::from(tx), hex::encode(raw));
}

fn make_fixture(request: impl BufRead, transition: bool) {
    let miner = key();
    let miner_address = receiver(&miner);
    let miner_script = miner_address.script();
    println!("miner {miner_address} {miner_script}");

    let line = request
        .lines()
        .next()
        .expect("coinbase request")
        .expect("read coinbase");
    let fields: Vec<_> = line.split_whitespace().collect();
    let ["regtest", coin, index, value] = fields.as_slice() else {
        panic!("expected one Regtest coinbase outpoint");
    };
    let point = OutPoint {
        hash: Hash::from_str(coin).expect("coinbase txid"),
        index: index.parse().expect("coinbase output index"),
    };
    let value: u64 = value.parse().expect("coinbase value");
    assert!(value > CONTRACT + 2 * FEE && value <= 1_000_000_000);
    let coinbase = output(value, miner_script.clone());
    let claim_key = key();
    let refund_key = key();
    let claim_dest = receiver(&key()).script();
    let refund_dest = receiver(&key()).script();
    let preimage = rand::random::<[u8; 32]>();
    let leaf = redeem(&preimage, &claim_key, &refund_key);
    let escrow = output(CONTRACT, contract_script(&leaf));
    let change = output(value - CONTRACT - FEE, miner_script.clone());
    let funding = signed(
        if transition { BEFORE } else { NU },
        point,
        &coinbase,
        vec![escrow.clone(), change.clone()],
        0,
        miner_script.as_raw_bytes(),
        &miner,
        |script| push(script, &PublicKey::from_secret_key(&miner).serialize()),
    );
    let point = OutPoint {
        hash: Hash::from(&funding),
        index: 0,
    };
    let refund = |upgrade, fee| {
        signed(
            upgrade,
            point,
            &escrow,
            vec![output(CONTRACT - fee, refund_dest.clone())],
            LOCK,
            &leaf,
            &refund_key,
            |script| {
                script.push(0); // OP_FALSE
                push(script, &leaf);
            },
        )
    };
    println!("terms {} {claim_dest} {refund_dest}", escrow.lock_script);
    print_tx("funding", &funding);
    if transition {
        let old = refund(BEFORE, FEE);
        let exact = refund(NU, CONVENTIONAL);
        let underpaid = refund(NU, CONVENTIONAL - 1);
        for tx in [&exact, &underpaid] {
            assert_eq!(
                u64::from(zebra_chain::transaction::zip317::conventional_fee(tx)),
                CONVENTIONAL
            );
        }
        let traffic = signed(
            NU,
            OutPoint {
                hash: point.hash,
                index: 1,
            },
            &change,
            vec![output(u64::from(change.value) - FEE, miner_script.clone())],
            0,
            miner_script.as_raw_bytes(),
            &miner,
            |script| push(script, &PublicKey::from_secret_key(&miner).serialize()),
        );
        print_tx("old_refund", &old);
        print_tx("refund", &exact);
        print_tx("underpaid", &underpaid);
        print_tx("traffic", &traffic);
    } else {
        let claim = signed(
            NU,
            point,
            &escrow,
            vec![output(CONTRACT - FEE, claim_dest.clone())],
            0,
            &leaf,
            &claim_key,
            |script| {
                push(script, &preimage);
                script.push(0x51); // OP_TRUE
                push(script, &leaf);
            },
        );
        print_tx("claim", &claim);
        print_tx("refund", &refund(NU, FEE));
    }
}

fn verify_refund(request: impl BufRead, upgrade: NetworkUpgrade, fee: u64) {
    let line = request
        .lines()
        .next()
        .expect("public refund request")
        .expect("read refund");
    let fields: Vec<_> = line.split_whitespace().collect();
    let ["regtest", funding, previous, destination, refund] = fields.as_slice() else {
        panic!("expected the public Regtest refund and its terms");
    };
    let raw = hex::decode(refund).expect("refund bytes");
    let tx = Transaction::zcash_deserialize(&raw[..]).expect("public refund parses");
    assert_eq!(tx.zcash_serialize_to_vec().expect("serialize refund"), raw);
    assert_eq!(
        (
            tx.version(),
            tx.network_upgrade(),
            tx.raw_lock_time(),
            tx.expiry_height()
        ),
        (5, Some(upgrade), LOCK, None)
    );
    assert!(!tx.has_shielded_inputs() && !tx.has_shielded_outputs());
    let inputs = tx.inputs();
    let [Input::PrevOut {
        outpoint, sequence, ..
    }] = inputs.as_slice()
    else {
        panic!("expected exactly one transparent funding input");
    };
    assert_eq!(
        (outpoint.hash, outpoint.index, *sequence),
        (
            Hash::from_str(funding).expect("funding txid"),
            0,
            0xfffffffe
        )
    );
    let previous = output(
        CONTRACT,
        Script::new(&hex::decode(previous).expect("previous script")),
    );
    let destination = Script::new(&hex::decode(destination).expect("destination script"));
    assert_eq!(
        tx.outputs(),
        vec![output(CONTRACT - fee, destination.clone())]
    );
    assert!(
        accepts(&tx, &previous),
        "public refund refused by Zebra script engine"
    );
    let id = Hash::from(&tx);
    let altered = tx.with_transparent_outputs(vec![output(CONTRACT - fee - 1, destination)]);
    assert!(
        !accepts(&altered, &previous),
        "altered refund amount retained its signature"
    );
    println!("verified {id}");
}

fn main() {
    let stdin = io::stdin();
    match std::env::args().nth(1).as_deref() {
        Some("fixture") => make_fixture(stdin.lock(), false),
        Some("transition") => make_fixture(stdin.lock(), true),
        Some("verify") => verify_refund(stdin.lock(), NU, FEE),
        Some("verify-before") => verify_refund(stdin.lock(), BEFORE, FEE),
        Some("verify-upgrade") => verify_refund(stdin.lock(), NU, CONVENTIONAL),
        Some("verify-underpaid") => verify_refund(stdin.lock(), NU, CONVENTIONAL - 1),
        _ => panic!("unsupported private fixture command"),
    }
}
