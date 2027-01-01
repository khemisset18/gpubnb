//! What the owner's own pool says about their address: unpaid balance, payments, next payment.
//!
//! The questions go from this computer straight to the pool the owner chose, which already knows
//! the address. GPUbnb's website is never involved, and no price service is used: the free ones
//! refuse projects like this one, so the owner types the price.

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use crate::mining_pool_probe::MiningPoolEndpoint;
use serde::Serialize;
use serde_json::Value;
use std::collections::HashMap;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

const ACCOUNT_AGE: Duration = Duration::from_secs(55);
const NETWORK_AGE: Duration = Duration::from_secs(600);
const SECONDS_PER_DAY: f64 = 86_400.0;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Pool {
    WoolyPooly,
    TwoMiners,
    HeroMiners,
    SupportXmr,
    MoneroOcean,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Payment {
    pub amount: f64,
    /// Seconds since 1970, or the text the pool gives.
    pub at: Value,
}

/// Every amount is in coins. `None` means the pool does not say, never zero.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MinerAccount {
    /// False when GPUbnb cannot read this pool: the owner looks at the pool's own page.
    pub recognised: bool,
    pub pool_name: String,
    pub unpaid: Option<f64>,
    pub maturing: Option<f64>,
    pub paid: Option<f64>,
    pub minimum_payout: Option<f64>,
    pub earned_day: Option<f64>,
    pub earned_week: Option<f64>,
    /// Speed the pool really receives, in hashes per second.
    pub pool_hashrate: Option<f64>,
    pub workers_online: Option<f64>,
    pub last_share_unix: Option<f64>,
    pub pool_fee_percent: Option<f64>,
    pub payments: Vec<Payment>,
    /// Coins one hash per second finds in a day, on average, before fees.
    pub coins_per_hash_day: Option<f64>,
}

pub fn read(pool_url: &str, symbol: &str, wallet: &str) -> Result<MinerAccount, &'static str> {
    let host = MiningPoolEndpoint::parse(pool_url)?
        .host
        .to_ascii_lowercase();
    let mut account = MinerAccount {
        pool_name: host.clone(),
        ..MinerAccount::default()
    };
    let Some((pool, slug)) = recognise(&host, symbol) else {
        return Ok(account);
    };
    let Some(address) = url_part(wallet) else {
        return Ok(account);
    };
    account.recognised = true;
    match pool {
        Pool::WoolyPooly => {
            let base = "https://api.woolypooly.com/api";
            let network = fetch(&format!("{base}/{slug}/stats"), NETWORK_AGE)?;
            let miner = fetch(&format!("{base}/{slug}/accounts/{address}"), ACCOUNT_AGE)?;
            woolypooly(&mut account, symbol, &network, &miner);
        }
        Pool::TwoMiners => {
            let Some(unit) = two_miners_unit(symbol) else {
                account.recognised = false;
                return Ok(account);
            };
            let miner = fetch(
                &format!("https://{slug}.2miners.com/api/accounts/{address}"),
                ACCOUNT_AGE,
            )?;
            two_miners(&mut account, unit, &miner);
        }
        Pool::HeroMiners => {
            let base = format!("https://{slug}.herominers.com/api");
            let network = fetch(&format!("{base}/stats"), NETWORK_AGE)?;
            let miner = fetch(
                &format!("{base}/stats_address?address={address}"),
                ACCOUNT_AGE,
            )?;
            hero_miners(&mut account, &network, &miner);
        }
        Pool::SupportXmr | Pool::MoneroOcean => {
            let base = if pool == Pool::SupportXmr {
                "https://www.supportxmr.com/api"
            } else {
                "https://api.moneroocean.stream"
            };
            let network = fetch(&format!("{base}/network/stats"), NETWORK_AGE)?;
            let miner = fetch(&format!("{base}/miner/{address}/stats"), ACCOUNT_AGE)?;
            monero(&mut account, &network, &miner);
        }
    }
    Ok(account)
}

/// Exact domains only: another site cannot pass for a pool by having its name somewhere.
fn recognise(host: &str, symbol: &str) -> Option<(Pool, String)> {
    let symbol = symbol.to_ascii_lowercase();
    if !symbol.bytes().all(|byte| byte.is_ascii_alphanumeric()) {
        return None;
    }
    let under = |domain: &str| {
        host.strip_suffix(domain)
            .and_then(|rest| rest.strip_suffix('.'))
    };
    // `de.alephium` and `eu-etc` both name the coin last.
    let coin = |name: &str| {
        name.rsplit(['.', '-'])
            .next()
            .filter(|part| !part.is_empty() && part.bytes().all(|b| b.is_ascii_alphanumeric()))
            .map(str::to_owned)
    };
    if under("woolypooly.com").is_some() {
        let slug = match symbol.as_str() {
            "rvn" => "raven",
            "erg" => "ergo",
            "ae" => "aeternity",
            other => other,
        };
        return Some((Pool::WoolyPooly, format!("{slug}-1")));
    }
    if let Some(name) = under("2miners.com") {
        return Some((Pool::TwoMiners, coin(name)?));
    }
    if let Some(name) = under("herominers.com") {
        return Some((Pool::HeroMiners, coin(name)?));
    }
    if symbol == "xmr" && (under("supportxmr.com").is_some() || host == "supportxmr.com") {
        return Some((Pool::SupportXmr, symbol));
    }
    if symbol == "xmr" && under("moneroocean.stream").is_some() {
        return Some((Pool::MoneroOcean, symbol));
    }
    None
}

fn url_part(wallet: &str) -> Option<String> {
    (!wallet.is_empty()
        && wallet
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b':' | b'_')))
    .then(|| wallet.replace(':', "%3A"))
}

fn number(value: &Value) -> Option<f64> {
    match value {
        Value::Number(number) => number.as_f64(),
        Value::String(text) => text.parse().ok(),
        _ => None,
    }
    .filter(|value: &f64| value.is_finite() && *value >= 0.0)
}

fn positive(value: Option<f64>) -> Option<f64> {
    value.filter(|value| *value > 0.0)
}

fn payments(list: &Value, unit: f64) -> Vec<Payment> {
    let first = |entry: &Value, names: &[&str]| {
        names
            .iter()
            .map(|name| entry[*name].clone())
            .find(|value| !value.is_null())
            .unwrap_or_default()
    };
    list.as_array()
        .into_iter()
        .flatten()
        .filter_map(|entry| {
            Some(Payment {
                amount: number(&first(entry, &["amount", "value"]))? / unit,
                at: first(entry, &["timestamp", "created", "date", "time"]),
            })
        })
        .take(5)
        .collect()
}

fn woolypooly(account: &mut MinerAccount, symbol: &str, network: &Value, miner: &Value) {
    let stats = &miner["stats"];
    account.unpaid = number(&stats["balance"]);
    account.maturing = number(&stats["immature_balance"]);
    account.paid = number(&stats["paid"]);
    account.earned_day = number(&stats["income"]["income_Day"]);
    account.earned_week = number(&stats["income"]["income_Week"]);
    account.workers_online = number(&miner["workersOnline"]);
    account.pool_hashrate = number(&miner["perfomance"]["pplns"][0]["hashrate"]);
    account.payments = payments(&miner["payments"], 1.0);
    account.minimum_payout = number(&network["minPay"]);
    account.pool_fee_percent = number(&network["fee"]);
    // Hashes needed for one block. Difficulty has another unit on several coins, so the speed of
    // the network is used; Alephium is the reverse, its many chains make the block time misleading.
    let work = if symbol.eq_ignore_ascii_case("ALPH") {
        number(&network["difficulty"])
    } else {
        number(&network["netHashrate"])
            .zip(number(&network["blockTime"]))
            .map(|(speed, time)| speed * time)
    };
    account.coins_per_hash_day = per_hash_day(number(&network["blockReward"]), work);
}

fn per_hash_day(reward: Option<f64>, work: Option<f64>) -> Option<f64> {
    Some(positive(reward)? * SECONDS_PER_DAY / positive(work)?)
}

/// Checked on 31 December 2026 against the smallest payment each pool accepts.
fn two_miners_unit(symbol: &str) -> Option<f64> {
    match symbol {
        "ETC" => Some(1e9),
        "NEXA" => Some(1e2),
        _ => None,
    }
}

fn two_miners(account: &mut MinerAccount, unit: f64, miner: &Value) {
    let coins = |value: &Value| number(value).map(|value| value / unit);
    let stats = &miner["stats"];
    account.unpaid = coins(&stats["balance"]);
    account.maturing = coins(&stats["immature"]);
    account.paid = coins(&stats["paid"]);
    account.last_share_unix = positive(number(&stats["lastShare"]));
    account.minimum_payout = coins(&miner["config"]["minPayout"]);
    account.earned_day = coins(&miner["24hreward"]);
    account.earned_week = miner["sumrewards"]
        .as_array()
        .into_iter()
        .flatten()
        .find(|entry| entry["inverval"] == 604_800)
        .and_then(|entry| coins(&entry["reward"]));
    account.workers_online = number(&miner["workersOnline"]);
    account.pool_hashrate = number(&miner["currentHashrate"]);
    account.payments = payments(&miner["payments"], unit);
}

fn hero_miners(account: &mut MinerAccount, network: &Value, miner: &Value) {
    let Some(unit) = positive(number(&network["config"]["coinUnits"])) else {
        account.recognised = false;
        return;
    };
    let coins = |value: &Value| number(value).map(|value| value / unit);
    let stats = &miner["stats"];
    account.unpaid = coins(&stats["balance"]);
    account.paid = coins(&stats["paid"]);
    account.earned_week = None;
    account.last_share_unix = positive(number(&stats["lastShare"]));
    account.minimum_payout = coins(&stats["minPayoutEffective"])
        .or_else(|| coins(&network["config"]["minPaymentThreshold"]));
    account.pool_hashrate = number(&stats["hashrate"]);
    account.pool_fee_percent = number(&network["config"]["fee"]);
    account.coins_per_hash_day = per_hash_day(
        coins(&network["lastblock"]["reward"]),
        number(&network["network"]["difficulty"]),
    );
}

fn monero(account: &mut MinerAccount, network: &Value, miner: &Value) {
    let coins = |value: &Value| number(value).map(|value| value / 1e12);
    account.unpaid = coins(&miner["amtDue"]);
    account.paid = coins(&miner["amtPaid"]);
    account.pool_hashrate = number(&miner["hash"]);
    account.last_share_unix = positive(number(&miner["lastHash"]));
    // MoneroOcean mines several coins: its Monero figures are under the port of Monero.
    let chain = if network["18081"].is_object() {
        &network["18081"]
    } else {
        network
    };
    account.coins_per_hash_day = per_hash_day(coins(&chain["value"]), number(&chain["difficulty"]));
}

static CACHE: Mutex<Option<HashMap<String, (Instant, Value)>>> = Mutex::new(None);

/// Pools ask not to be questioned too often: an answer is kept for a while.
fn fetch(url: &str, age: Duration) -> Result<Value, &'static str> {
    if let Ok(cache) = CACHE.lock() {
        if let Some((at, value)) = cache.as_ref().and_then(|cache| cache.get(url)) {
            if at.elapsed() < age {
                return Ok(value.clone());
            }
        }
    }
    let value = download(url)?;
    if let Ok(mut cache) = CACHE.lock() {
        let cache = cache.get_or_insert_with(HashMap::new);
        cache.retain(|_, (at, _)| at.elapsed() < NETWORK_AGE);
        cache.insert(url.to_owned(), (Instant::now(), value.clone()));
    }
    Ok(value)
}

/// `curl` comes with Windows, macOS and nearly every Linux. HTTPS only, small and short answers.
fn download(url: &str) -> Result<Value, &'static str> {
    let unavailable = "mining_account_unavailable";
    #[cfg(target_os = "windows")]
    let program = std::path::PathBuf::from(
        std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into()),
    )
    .join(r"System32\curl.exe");
    #[cfg(not(target_os = "windows"))]
    let program = "curl";
    let mut command = Command::new(program);
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    let output = command
        .args([
            "--disable",
            "--silent",
            "--fail",
            "--proto",
            "=https",
            "--max-time",
            "12",
            "--max-filesize",
            "6000000",
            "--user-agent",
            "miner-dashboard",
            "--",
            url,
        ])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .map_err(|_| unavailable)?;
    if !output.status.success() {
        return Err(unavailable);
    }
    serde_json::from_slice(&output.stdout).map_err(|_| unavailable)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn only_the_real_domain_of_a_pool_is_recognised() {
        let slug = |host, symbol| recognise(host, symbol).map(|(_, slug)| slug);
        assert_eq!(slug("pool.eu.woolypooly.com", "ALPH").unwrap(), "alph-1");
        assert_eq!(slug("pool.woolypooly.com", "RVN").unwrap(), "raven-1");
        assert_eq!(slug("eu-etc.2miners.com", "ETC").unwrap(), "etc");
        assert_eq!(
            slug("de.alephium.herominers.com", "ALPH").unwrap(),
            "alephium"
        );
        assert_eq!(slug("pool.supportxmr.com", "XMR").unwrap(), "xmr");
        for host in [
            "woolypooly.com.example.org",
            "fakewoolypooly.com",
            "example.org",
        ] {
            assert!(recognise(host, "ALPH").is_none(), "{host}");
        }
        assert!(recognise("pool.supportxmr.com", "ETC").is_none());
    }

    #[test]
    fn an_address_can_never_change_the_question() {
        assert_eq!(url_part("nexa:abc").unwrap(), "nexa%3Aabc");
        for bad in ["", "a/b", "a?x=1", "a&b", "a b", "../x", "dans-la-commande"] {
            assert!(url_part(bad).is_none(), "{bad}");
        }
    }

    #[test]
    fn reads_the_account_given_by_each_pool() {
        let mut account = MinerAccount::default();
        woolypooly(
            &mut account,
            "ALPH",
            &json!({"minPay":1,"fee":0.9,"difficulty":2.0e15,"netHashrate":2.0e15,"blockTime":4,"blockReward":0.14}),
            &json!({"stats":{"balance":0.25,"immature_balance":0,"paid":3,"income":{"income_Day":0.1,"income_Week":0.5}},
                "payments":[{"amount":1.5,"timestamp":"2026-12-30T10:00:00"}],"workersOnline":1,
                "perfomance":{"pplns":[{"hashrate":150_000_000}]}}),
        );
        assert_eq!(account.unpaid, Some(0.25));
        assert_eq!(account.minimum_payout, Some(1.0));
        assert_eq!(account.payments[0].amount, 1.5);
        let day = account.coins_per_hash_day.unwrap() * 150e6;
        assert!((day - 0.000_907).abs() < 0.000_001, "{day}");

        let mut account = MinerAccount::default();
        two_miners(
            &mut account,
            two_miners_unit("ETC").unwrap(),
            &json!({"24hreward":2_000_000_000_u64,"config":{"minPayout":100_000_000},"currentHashrate":5,"workersOnline":1,
                "stats":{"balance":50_000_000,"immature":0,"paid":0,"lastShare":0},
                "sumrewards":[{"inverval":604_800,"reward":7_000_000_000_u64}],"payments":[]}),
        );
        assert_eq!(account.unpaid, Some(0.05));
        assert_eq!(account.minimum_payout, Some(0.1));
        assert_eq!(account.earned_day, Some(2.0));
        assert_eq!(account.earned_week, Some(7.0));
        assert_eq!(account.last_share_unix, None);
        assert_eq!(account.coins_per_hash_day, None);

        let mut account = MinerAccount::default();
        hero_miners(
            &mut account,
            &json!({"config":{"coinUnits":1e18,"minPaymentThreshold":"100000000000000000","fee":0.9},
                "lastblock":{"reward":"143000000000000000"},"network":{"difficulty":2.0e15}}),
            &json!({"stats":{"balance":"117825221066985761","hashrate":0}}),
        );
        assert!((account.unpaid.unwrap() - 0.1178).abs() < 0.001);
        assert_eq!(account.minimum_payout, Some(0.1));
        assert_eq!(account.paid, None);

        let mut account = MinerAccount::default();
        monero(
            &mut account,
            &json!({"18081":{"value":604_000_000_000_u64,"difficulty":8.0e11}}),
            &json!({"amtDue":4_939_389_084_u64,"amtPaid":0,"hash":1000,"lastHash":1_798_743_316}),
        );
        assert!((account.unpaid.unwrap() - 0.004_939).abs() < 0.000_001);
        assert!((account.coins_per_hash_day.unwrap() * 1000.0 - 0.000_065).abs() < 0.000_001);
    }

    #[test]
    fn an_unknown_answer_is_never_shown_as_zero() {
        let mut account = MinerAccount::default();
        woolypooly(&mut account, "ALPH", &json!({}), &json!({"error":"x"}));
        assert_eq!(account, MinerAccount::default());
    }
}
