//! ZEC transparent HTLC leg for cross-chain swaps (Regtest laboratory only).
//!
//! Built as an example of the pinned zebra-script crate, like fixture.rs.
//! Unlike fixture.rs, the secret hash comes from the OTHER chain's leg, so the
//! same preimage unlocks both legs. Line protocol on stdin/stdout:
//!   (start)                         -> miner <address> <script>
//!   fund <txid> <i> <value> <sha256> <lock>
//!                                   -> escrow <script>, funding <txid> <raw>,
//!                                      refund <txid> <raw> (pre-signed, lock)
//!   claim <preimage> [fee]          -> claim <txid> <raw> (default fee: ZIP 317 conventional)
//!   extract <raw block> <txid> <sha256>
//!                                   -> preimage <hex> (read from the public block)
//!   quit
//! Keys are random per process and never printed. Every signed transaction is
//! checked by Zebra's script engine before it is printed.
use std::{
    io::{self, BufRead, Write},
    str::FromStr,
    sync::Arc,
};

use ripemd::Ripemd160;
use secp256k1::{Message, PublicKey, SecretKey};
use sha2::{Digest, Sha256};
use zebra_chain::{
    block::{Block, Height},
    parameters::{NetworkKind, NetworkUpgrade},
    serialization::{ZcashDeserialize, ZcashSerialize},
    transaction::{Hash, HashType, LockTime, Transaction},
    transparent::{Address, Input, OutPoint, Output, Script},
};
use zebra_script::CachedFfiTransaction;

const NU: NetworkUpgrade = NetworkUpgrade::Nu7;
const CONTRACT: u64 = 1_000_000;
const FEE: u64 = 10_000;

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
        script.push(0x4c);
    }
    script.push(bytes.len() as u8);
    script.extend_from_slice(bytes);
}

fn height_push(script: &mut Vec<u8>, height: u32) {
    assert!(height > 16 && height < 500_000_000);
    let mut bytes = height.to_le_bytes().to_vec();
    while bytes.len() > 1 && *bytes.last().unwrap() == 0 {
        bytes.pop();
    }
    if bytes.last().unwrap() & 0x80 != 0 {
        bytes.push(0);
    }
    push(script, &bytes);
}

fn redeem(secret_hash: &[u8; 32], claim: &SecretKey, refund: &SecretKey, lock: u32) -> Vec<u8> {
    // The size check is what makes both legs accept the same secrets: without it the claimer of this
    // leg could use a 33-byte secret that LTC, BTC and DOGE refuse (pairs/preimage_size.py).
    let mut script = vec![0x63, 0x82, 0x01, 0x20, 0x88, 0xa8]; // OP_IF OP_SIZE 32 OP_EQUALVERIFY OP_SHA256
    push(&mut script, secret_hash);
    script.push(0x88); // OP_EQUALVERIFY
    push(&mut script, &PublicKey::from_secret_key(claim).serialize());
    script.extend_from_slice(&[0xac, 0x67]); // OP_CHECKSIG OP_ELSE
    height_push(&mut script, lock);
    script.extend_from_slice(&[0xb1, 0x75]); // OP_CHECKLOCKTIMEVERIFY OP_DROP
    push(&mut script, &PublicKey::from_secret_key(refund).serialize());
    script.extend_from_slice(&[0xac, 0x68]); // OP_CHECKSIG OP_ENDIF
    script
}

fn p2sh(leaf: &[u8]) -> Script {
    let mut script = vec![0xa9, 0x14];
    script.extend_from_slice(&hash160(leaf));
    script.push(0x87);
    Script::new(&script)
}

fn accepts(tx: &Transaction, previous: &Output) -> bool {
    CachedFfiTransaction::new(Arc::new(tx.clone()), Arc::new(vec![previous.clone()]), NU)
        .and_then(|checked| checked.is_valid(0))
        .is_ok()
}

#[allow(clippy::too_many_arguments)]
fn signed(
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
            NU,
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
    let digest = make(&[])
        .sighash(NU, HashType::ALL, Arc::new(vec![previous.clone()]), Some((0, code.to_vec())))
        .expect("Zebra ZIP-244 sighash");
    let mut signature = secp256k1::ecdsa::sign(Message::from_digest(digest.0), key)
        .serialize_der()
        .to_vec();
    signature.push(1);
    let mut script = vec![];
    push(&mut script, &signature);
    unlock(&mut script);
    let tx = make(&script);
    assert!(accepts(&tx, previous), "signed transaction refused by Zebra script engine");
    tx
}

fn line(out: &mut impl Write, name: &str, tx: &Transaction) {
    let raw = tx.zcash_serialize_to_vec().expect("serialize");
    writeln!(out, "{name} {} {}", Hash::from(tx), hex::encode(raw)).unwrap();
}

fn pushes(script: &[u8]) -> Vec<&[u8]> {
    let mut items = vec![];
    let mut i = 0;
    while i < script.len() {
        let op = script[i] as usize;
        i += 1;
        let len = match op {
            1..=75 => op,
            0x4c if i < script.len() => {
                i += 1;
                script[i - 1] as usize
            }
            _ => continue,
        };
        if i + len > script.len() {
            break;
        }
        items.push(&script[i..i + len]);
        i += len;
    }
    items
}

struct Leg {
    hash: [u8; 32],
    leaf: Vec<u8>,
    escrow: Output,
    point: OutPoint,
}

fn main() {
    let miner = key();
    let miner_address = receiver(&miner);
    let miner_script = miner_address.script();
    let claim_key = key(); // the claimer of this ZEC leg
    let refund_key = key(); // the funder of this ZEC leg
    let claim_dest = receiver(&key()).script();
    let refund_dest = receiver(&key()).script();
    let stdout = io::stdout();
    let mut out = stdout.lock();
    writeln!(out, "miner {miner_address} {miner_script}").unwrap();
    out.flush().unwrap();
    let mut leg: Option<Leg> = None;

    for request in io::stdin().lock().lines() {
        let request = request.expect("read request");
        let fields: Vec<_> = request.split_whitespace().collect();
        match fields.as_slice() {
            ["fund", coin, index, value, hash, lock] => {
                let point = OutPoint {
                    hash: Hash::from_str(coin).expect("coinbase txid"),
                    index: index.parse().expect("index"),
                };
                let value: u64 = value.parse().expect("value");
                assert!(value > CONTRACT + 2 * FEE && value <= 1_000_000_000);
                let hash: [u8; 32] = hex::decode(hash).expect("hash").try_into().expect("32 bytes");
                let lock: u32 = lock.parse().expect("lock");
                let coinbase = output(value, miner_script.clone());
                let leaf = redeem(&hash, &claim_key, &refund_key, lock);
                let escrow = output(CONTRACT, p2sh(&leaf));
                let change = output(value - CONTRACT - FEE, miner_script.clone());
                let funding = signed(point, &coinbase, vec![escrow.clone(), change], 0,
                    miner_script.as_raw_bytes(), &miner,
                    |s| push(s, &PublicKey::from_secret_key(&miner).serialize()));
                let point = OutPoint { hash: Hash::from(&funding), index: 0 };
                let refund = signed(point, &escrow, vec![output(CONTRACT - FEE, refund_dest.clone())],
                    lock, &leaf, &refund_key, |s| {
                        s.push(0); // OP_FALSE: refund branch
                        push(s, &leaf);
                    });
                writeln!(out, "escrow {} {}", escrow.lock_script, claim_dest).unwrap();
                line(&mut out, "funding", &funding);
                line(&mut out, "refund", &refund);
                leg = Some(Leg { hash, leaf, escrow, point });
            }
            ["claim", preimage, rest @ ..] if rest.len() <= 1 => {
                let l = leg.as_ref().expect("fund first");
                let preimage = hex::decode(preimage).expect("preimage");
                assert_eq!(Sha256::digest(&preimage).as_slice(), &l.hash, "wrong preimage");
                // Optional fee (zatoshis) to probe Zebra's ZIP 317 mempool policy.
                let fee: u64 = rest.first().map_or(FEE, |f| f.parse().expect("fee"));
                assert!(fee < CONTRACT, "fee too large");
                let claim = signed(l.point, &l.escrow, vec![output(CONTRACT - fee, claim_dest.clone())],
                    0, &l.leaf, &claim_key, |s| {
                        push(s, &preimage);
                        s.push(0x51); // OP_TRUE: claim branch
                        push(s, &l.leaf);
                    });
                line(&mut out, "claim", &claim);
            }
            ["extract", block, txid, hash] => {
                let raw = hex::decode(block).expect("block bytes");
                let block = Block::zcash_deserialize(&raw[..]).expect("public block parses");
                let wanted = Hash::from_str(txid).expect("txid");
                let hash = hex::decode(hash).expect("hash");
                let tx = block.transactions.iter().find(|t| t.hash() == wanted).expect("tx in block");
                let mut found = None;
                for input in tx.inputs() {
                    if let Input::PrevOut { unlock_script, .. } = input {
                        for item in pushes(unlock_script.as_raw_bytes()) {
                            if item.len() == 32 && Sha256::digest(item).as_slice() == hash.as_slice() {
                                found = Some(hex::encode(item));
                            }
                        }
                    }
                }
                writeln!(out, "preimage {}", found.expect("preimage not in public claim")).unwrap();
            }
            ["quit"] => break,
            _ => panic!("unsupported request"),
        }
        out.flush().unwrap();
    }
}
