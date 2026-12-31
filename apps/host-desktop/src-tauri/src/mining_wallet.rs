//! Checks a payout address before it is saved: a typing mistake would send the owner's coins to
//! nobody. The checksum is verified for every coin that has one. ALPH addresses carry none, and
//! the format of a coin added by the owner is unknown: the pool remains the final judge there.

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use sha2::{Digest, Sha256};

const BASE58: &str = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
const CASHADDR: &str = "qpzry9x8gf2tvdw0s3jn54khce6mua7l";
const CONFLUX: &str = "abcdefghjkmnprstuvwxyz0123456789";

const FORMAT: &str = "mining_wallet_wrong_format";
const CHECKSUM: &str = "mining_wallet_bad_checksum";

pub fn check(cryptocurrency: &str, address: &str) -> Result<(), &'static str> {
    match cryptocurrency {
        "XMR" => monero(address),
        "ETC" => ethereum(address),
        "RXD" => base58_check(address, &[0, 5]),
        "NEXA" => base32_check(address, "nexa", CASHADDR),
        "CFX" => conflux(address),
        "XTM" => tari(address),
        "ALPH" => (matches!(address.len(), 40..=120) && base58(address).is_some())
            .then_some(())
            .ok_or(FORMAT),
        _ => Ok(()),
    }
}

fn base58(value: &str) -> Option<Vec<u8>> {
    let mut bytes: Vec<u8> = Vec::new();
    for character in value.chars() {
        let mut carry = BASE58.find(character)?;
        for byte in &mut bytes {
            carry += usize::from(*byte) * 58;
            *byte = (carry & 0xff) as u8;
            carry >>= 8;
        }
        while carry > 0 {
            bytes.push((carry & 0xff) as u8);
            carry >>= 8;
        }
    }
    let zeros = value.chars().take_while(|character| *character == '1');
    bytes.extend(zeros.map(|_| 0));
    bytes.reverse();
    Some(bytes)
}

fn base58_check(address: &str, versions: &[u8]) -> Result<(), &'static str> {
    let bytes = base58(address)
        .filter(|bytes| bytes.len() == 25)
        .ok_or(FORMAT)?;
    let (payload, checksum) = bytes.split_at(21);
    if Sha256::digest(Sha256::digest(payload))[..4] != *checksum {
        return Err(CHECKSUM);
    }
    versions.contains(&payload[0]).then_some(()).ok_or(FORMAT)
}

/// Monero encodes blocks of eight bytes separately (eleven characters each).
fn monero(address: &str) -> Result<(), &'static str> {
    if !address.is_ascii() || !matches!(address.len(), 95 | 106) {
        return Err(FORMAT);
    }
    let mut bytes = Vec::new();
    for start in (0..address.len()).step_by(11) {
        let block = &address[start..address.len().min(start + 11)];
        let size = if block.len() == 11 { 8 } else { 5 };
        let decoded = base58(block.trim_start_matches('1')).ok_or(FORMAT)?;
        if decoded.len() > size {
            return Err(FORMAT);
        }
        bytes.resize(bytes.len() + size - decoded.len(), 0);
        bytes.extend(decoded);
    }
    let (payload, checksum) = bytes.split_at(bytes.len() - 4);
    if !matches!((payload[0], address.len()), (18 | 42, 95) | (19, 106)) {
        return Err(FORMAT);
    }
    (keccak256(payload)[..4] == *checksum)
        .then_some(())
        .ok_or(CHECKSUM)
}

fn ethereum(address: &str) -> Result<(), &'static str> {
    let digits = address
        .strip_prefix("0x")
        .filter(|digits| digits.len() == 40 && digits.bytes().all(|b| b.is_ascii_hexdigit()))
        .ok_or(FORMAT)?;
    let lower = digits.to_ascii_lowercase();
    if digits == lower || digits == digits.to_ascii_uppercase() {
        return Ok(()); // written without the optional checksum
    }
    let hash = keccak256(lower.as_bytes());
    let valid = digits.bytes().enumerate().all(|(index, digit)| {
        let nibble = hash[index / 2] >> (if index % 2 == 0 { 4 } else { 0 }) & 0x0f;
        !digit.is_ascii_alphabetic() || digit.is_ascii_uppercase() == (nibble >= 8)
    });
    valid.then_some(()).ok_or(CHECKSUM)
}

fn conflux(address: &str) -> Result<(), &'static str> {
    let address = address.to_ascii_lowercase();
    let payload = address
        .strip_prefix("cfx:")
        .and_then(|rest| rest.rsplit(':').next())
        .filter(|payload| payload.len() == 42)
        .ok_or(FORMAT)?;
    base32_check(&format!("cfx:{payload}"), "cfx", CONFLUX)
}

/// CashAddr checksum (forty bits), shared by Nexa and Conflux.
fn base32_check(address: &str, prefix: &str, alphabet: &str) -> Result<(), &'static str> {
    let payload = address
        .strip_prefix(prefix)
        .and_then(|rest| rest.strip_prefix(':'))
        .filter(|payload| payload.len() >= 40)
        .ok_or(FORMAT)?;
    let digits = payload
        .chars()
        .map(|character| alphabet.find(character).map(|digit| digit as u64))
        .collect::<Option<Vec<_>>>()
        .ok_or(FORMAT)?;
    let mut sum = 1_u64;
    for digit in prefix
        .bytes()
        .map(|byte| u64::from(byte & 0x1f))
        .chain([0])
        .chain(digits)
    {
        let top = sum >> 35;
        sum = ((sum & 0x07_ffff_ffff) << 5) ^ digit;
        for (bit, generator) in [
            0x98_f2bc_8e61_u64,
            0x79_b76d_99e2,
            0xf3_3e5f_b3c4,
            0xae_2eab_e2a8,
            0x1e_4f43_e470,
        ]
        .into_iter()
        .enumerate()
        {
            if top >> bit & 1 == 1 {
                sum ^= generator;
            }
        }
    }
    (sum == 1).then_some(()).ok_or(CHECKSUM)
}

fn tari(address: &str) -> Result<(), &'static str> {
    if !address.is_ascii() || !matches!(address.len(), 45..=443) {
        return Err(FORMAT);
    }
    let bytes = tari_bytes(address).ok_or(FORMAT)?;
    if bytes[0] != 0 {
        return Err(FORMAT); // an address of a Tari test network
    }
    (damm(&bytes) == 0).then_some(()).ok_or(CHECKSUM)
}

fn tari_bytes(address: &str) -> Option<Vec<u8>> {
    let bytes = [
        base58(&address[..1])?,
        base58(&address[1..2])?,
        base58(&address[2..])?,
    ]
    .concat();
    (bytes.len() == 35 || bytes.len() >= 67).then_some(bytes)
}

fn damm(bytes: &[u8]) -> u8 {
    bytes.iter().fold(0, |sum, byte| {
        let sum = sum ^ byte;
        sum << 1 ^ if sum & 0x80 == 0 { 0 } else { 0x1b }
    })
}

/// Keccak-256 as Monero and Ethereum use it (before the SHA-3 padding change).
fn keccak256(input: &[u8]) -> [u8; 32] {
    const RATE: usize = 136;
    let mut padded = input.to_vec();
    padded.resize((input.len() / RATE + 1) * RATE, 0);
    padded[input.len()] = 0x01;
    *padded.last_mut().expect("at least one block") |= 0x80;

    let mut state = [0_u64; 25];
    for block in padded.chunks_exact(RATE) {
        for (lane, bytes) in state.iter_mut().zip(block.chunks_exact(8)) {
            *lane ^= u64::from_le_bytes(bytes.try_into().expect("eight bytes"));
        }
        keccak_permutation(&mut state);
    }
    let mut output = [0; 32];
    for (bytes, lane) in output.chunks_exact_mut(8).zip(state) {
        bytes.copy_from_slice(&lane.to_le_bytes());
    }
    output
}

fn keccak_permutation(state: &mut [u64; 25]) {
    let mut register = 1_u8;
    for _ in 0..24 {
        let mut column = [0; 5];
        for (index, lane) in state.iter().enumerate() {
            column[index % 5] ^= lane;
        }
        for (index, lane) in state.iter_mut().enumerate() {
            *lane ^= column[(index + 4) % 5] ^ column[(index + 1) % 5].rotate_left(1);
        }
        let (mut x, mut y) = (1, 0);
        let mut moved = state[1];
        for step in 0..24_u32 {
            (x, y) = (y, (2 * x + 3 * y) % 5);
            let rotated = moved.rotate_left((step + 1) * (step + 2) / 2 % 64);
            moved = std::mem::replace(&mut state[x + 5 * y], rotated);
        }
        for row in state.chunks_exact_mut(5) {
            let copy = [row[0], row[1], row[2], row[3], row[4]];
            for (index, lane) in row.iter_mut().enumerate() {
                *lane ^= !copy[(index + 1) % 5] & copy[(index + 2) % 5];
            }
        }
        for bit in 0..7 {
            if register & 1 == 1 {
                state[0] ^= 1 << ((1_u32 << bit) - 1);
            }
            register = register << 1 ^ if register & 0x80 == 0 { 0 } else { 0x71 };
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Public addresses only: Monero project donations, EIP-55 and CIP-37 examples, first Bitcoin
    // block (Radiant kept the Bitcoin format).
    const GOOD: [(&str, &str); 5] = [
        ("XMR", "44AFFq5kSiGBoZ4NMDwYtN18obc8AemS33DBLWs3H7otXft3XjrpDtQGv7SqSsaBYBb98uNbr2VBBEt7f2wfn3RVGQBEP3A"),
        ("ETC", "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"),
        ("CFX", "cfx:aarc9abycue0hhzgyrr53m6cxedgccrmmyybjgh4xg"),
        ("CFX", "CFX:TYPE.USER:AARC9ABYCUE0HHZGYRR53M6CXEDGCCRMMYYBJGH4XG"),
        ("RXD", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"),
    ];

    #[test]
    fn keccak_matches_its_published_value() {
        assert_eq!(keccak256(b"")[..4], [0xc5, 0xd2, 0x46, 0x01]);
    }

    #[test]
    fn real_addresses_pass_and_one_wrong_character_is_refused() {
        for (coin, address) in GOOD {
            assert_eq!(check(coin, address), Ok(()), "{coin}");
            let mut typo: Vec<char> = address.chars().collect();
            let index = typo.len() - 9;
            typo[index] = if typo[index].is_ascii_lowercase() {
                'e'
            } else {
                'E'
            };
            let typo: String = typo.into_iter().collect();
            assert_ne!(typo, address);
            assert!(check(coin, &typo).is_err(), "{coin} {typo}");
        }
    }

    #[test]
    fn an_address_of_another_coin_is_refused() {
        for (coin, _) in GOOD {
            for (other, address) in GOOD {
                assert_eq!(
                    check(coin, address).is_ok(),
                    coin == other,
                    "{coin} {other}"
                );
            }
        }
        for (_, address) in GOOD {
            assert!(check("NEXA", address).is_err());
            assert!(check("XTM", address).is_err());
        }
        assert!(check("XMR", "é").is_err());
        assert!(check("XTM", &"é".repeat(40)).is_err());
    }

    #[test]
    fn cash_address_checksum_matches_the_published_example() {
        let address = "bitcoincash:qr95sy3j9xwd2ap32xkykttr4cvcu7as4y0qverfuy";
        assert_eq!(base32_check(address, "bitcoincash", CASHADDR), Ok(()));
        let typo = address.replace("qr95", "qr93");
        assert_eq!(base32_check(&typo, "bitcoincash", CASHADDR), Err(CHECKSUM));
    }

    #[test]
    fn tari_checksum_matches_an_address_of_its_own_tests_and_test_networks_are_refused() {
        let address = "f23KSMumnDPez4mX9Lxxr1tFDvnkt6aJbsxYLps6sp53PSEHeFXggaGdL3vA4sCHjjbX9Q9KxqyYKUqmeyiWqgUuwFz";
        assert_eq!(damm(&tari_bytes(address).unwrap()), 0);
        assert_ne!(
            damm(&tari_bytes(&address.replace("KSM", "KSN")).unwrap()),
            0
        );
        assert_eq!(check("XTM", address), Err(FORMAT));
    }
}
