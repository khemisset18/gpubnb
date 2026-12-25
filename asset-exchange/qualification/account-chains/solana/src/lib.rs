//! Hash time-locked contract for native SOL. Laboratory and test networks only: not audited.
//!
//! One account per swap, derived from every term of the swap. No administrator, no fee, no upgrade path in the
//! program itself (deploy it without an upgrade authority). Same rules as the script used on the other chains:
//!
//!   lock    the refunder deposits `amount`, before `deadline`
//!   claim   whoever shows the 32-byte secret sends `amount` to the claimer; never blocked by the deadline
//!   refund  from `deadline` on (unix time of the cluster), anyone sends `amount` back to the refunder
//!
//! `deadline` is a time and not a slot number: the length of a slot is a parameter of the network and may change.
//! The account is never closed. It keeps the outcome and the revealed secret, so that the other party can read them
//! without any transaction history, and it makes a second deposit for the same swap impossible. Its rent stays there.
use solana_program::{
    account_info::{next_account_info, AccountInfo},
    clock::Clock,
    entrypoint,
    entrypoint::ProgramResult,
    hash::hash,
    program::{invoke, invoke_signed},
    program_error::ProgramError,
    pubkey::Pubkey,
    rent::Rent,
    system_instruction, system_program,
    sysvar::Sysvar,
};

const SEED: &[u8] = b"gpubnb-htlc-v1";
const LOCKED: u8 = 1;
const CLAIMED: u8 = 2;
const REFUNDED: u8 = 3;
/// status 1 | hash 32 | claimer 32 | refunder 32 | amount 8 | deadline 8 | locked at 8 | closed at 8 | secret 32
const SIZE: usize = 161;

#[repr(u32)]
enum Refused {
    Terms = 1,
    WrongAccount = 2,
    AlreadyUsed = 3,
    NotLocked = 4,
    WrongSecret = 5,
    TooEarly = 6,
}

impl From<Refused> for ProgramError {
    fn from(e: Refused) -> Self {
        ProgramError::Custom(e as u32)
    }
}

fn check(ok: bool, error: Refused) -> ProgramResult {
    if ok {
        Ok(())
    } else {
        Err(error.into())
    }
}

fn take<const N: usize>(data: &[u8], at: usize) -> Result<[u8; N], ProgramError> {
    data.get(at..at + N)
        .and_then(|x| x.try_into().ok())
        .ok_or(ProgramError::InvalidInstructionData)
}

entrypoint!(process);

fn process(program: &Pubkey, accounts: &[AccountInfo], data: &[u8]) -> ProgramResult {
    match (data.first(), data.len()) {
        (Some(0), 81) => lock(program, accounts, &data[1..]),
        (Some(1), 33) => close(program, accounts, Some(take(data, 1)?)),
        (Some(2), 1) => close(program, accounts, None),
        _ => Err(ProgramError::InvalidInstructionData),
    }
}

/// data: hash 32 | claimer 32 | amount 8 | deadline 8. accounts: refunder (signer), swap, system program.
fn lock(program: &Pubkey, accounts: &[AccountInfo], data: &[u8]) -> ProgramResult {
    let iter = &mut accounts.iter();
    let (refunder, swap, system) = (
        next_account_info(iter)?,
        next_account_info(iter)?,
        next_account_info(iter)?,
    );
    let (secret_hash, claimer): ([u8; 32], [u8; 32]) = (take(data, 0)?, take(data, 32)?);
    let (amount_raw, deadline_raw): ([u8; 8], [u8; 8]) = (take(data, 64)?, take(data, 72)?);
    let (amount, deadline) = (u64::from_le_bytes(amount_raw), i64::from_le_bytes(deadline_raw));
    let (now, rent) = (Clock::get()?.unix_timestamp, Rent::get()?);

    check(refunder.is_signer && *system.key == system_program::ID, Refused::WrongAccount)?;
    // Below the rent-exempt minimum, a payment to an empty account would fail: the coins could be stuck.
    check(
        deadline > now && amount >= rent.minimum_balance(0) && claimer != refunder.key.to_bytes(),
        Refused::Terms,
    )?;
    let seeds: [&[u8]; 6] = [SEED, &secret_hash, &claimer, refunder.key.as_ref(), &amount_raw, &deadline_raw];
    let (expected, bump) = Pubkey::find_program_address(&seeds, program);
    check(*swap.key == expected, Refused::WrongAccount)?;
    check(*swap.owner == system_program::ID && swap.data_is_empty(), Refused::AlreadyUsed)?;

    // Not create_account: it fails if a stranger sent one lamport to this address beforehand.
    let total = amount
        .checked_add(rent.minimum_balance(SIZE))
        .ok_or(ProgramError::ArithmeticOverflow)?;
    let missing = total.saturating_sub(swap.lamports());
    if missing > 0 {
        invoke(
            &system_instruction::transfer(refunder.key, swap.key, missing),
            &[refunder.clone(), swap.clone(), system.clone()],
        )?;
    }
    let bump = [bump];
    let signed: [&[u8]; 7] = [SEED, &secret_hash, &claimer, refunder.key.as_ref(), &amount_raw, &deadline_raw, &bump];
    invoke_signed(
        &system_instruction::allocate(swap.key, SIZE as u64),
        &[swap.clone(), system.clone()],
        &[&signed],
    )?;
    invoke_signed(
        &system_instruction::assign(swap.key, program),
        &[swap.clone(), system.clone()],
        &[&signed],
    )?;

    let mut state = swap.try_borrow_mut_data()?;
    state[0] = LOCKED;
    state[1..33].copy_from_slice(&secret_hash);
    state[33..65].copy_from_slice(&claimer);
    state[65..97].copy_from_slice(refunder.key.as_ref());
    state[97..105].copy_from_slice(&amount_raw);
    state[105..113].copy_from_slice(&deadline_raw);
    state[113..121].copy_from_slice(&now.to_le_bytes());
    Ok(())
}

/// accounts: swap, destination (the claimer with a secret, the refunder without). Nobody has to sign: the
/// destination is fixed by the terms.
fn close(program: &Pubkey, accounts: &[AccountInfo], secret: Option<[u8; 32]>) -> ProgramResult {
    let iter = &mut accounts.iter();
    let (swap, destination) = (next_account_info(iter)?, next_account_info(iter)?);
    // Only this program can write 161 bytes in an account it owns, and it only does so at the derived address.
    check(swap.owner == program && swap.data_len() == SIZE, Refused::WrongAccount)?;
    let now = Clock::get()?.unix_timestamp;
    let mut state = swap.try_borrow_mut_data()?;
    check(state[0] == LOCKED, Refused::NotLocked)?;
    let payee: [u8; 32] = match secret {
        Some(secret) => {
            check(hash(&secret).to_bytes() == state[1..33], Refused::WrongSecret)?;
            state[0] = CLAIMED;
            state[129..161].copy_from_slice(&secret);
            take(&state, 33)?
        }
        None => {
            check(now >= i64::from_le_bytes(take(&state, 105)?), Refused::TooEarly)?;
            state[0] = REFUNDED;
            take(&state, 65)?
        }
    };
    state[121..129].copy_from_slice(&now.to_le_bytes());
    check(destination.key.to_bytes() == payee, Refused::WrongAccount)?;
    let amount = u64::from_le_bytes(take(&state, 97)?);
    let (mut from, mut to) = (swap.try_borrow_mut_lamports()?, destination.try_borrow_mut_lamports()?);
    **from = from.checked_sub(amount).ok_or(ProgramError::ArithmeticOverflow)?;
    **to = to.checked_add(amount).ok_or(ProgramError::ArithmeticOverflow)?;
    Ok(())
}
