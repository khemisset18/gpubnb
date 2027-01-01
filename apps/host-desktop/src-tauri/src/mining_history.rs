//! Time and electricity really used for mining, day by day, kept on this computer.

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use serde::{Deserialize, Serialize};
use std::path::Path;

const DAYS_KEPT: u64 = 31;
const FILE_NAME: &str = "mining-history.json";

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct MiningDay {
    /// Days since 1970 (UTC).
    pub day: u64,
    pub coin: String,
    pub seconds: u64,
    /// Seconds for which the miner gave its power.
    pub measured_seconds: u64,
    pub watt_hours: f64,
}

pub fn read(folder: &Path) -> Vec<MiningDay> {
    std::fs::read(folder.join(FILE_NAME))
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default()
}

pub fn add(folder: &Path, now: u64, coin: &str, seconds: u64, watts: Option<f64>) {
    let mut days = read(folder);
    record(&mut days, now, coin, seconds, watts);
    let path = folder.join(FILE_NAME);
    let temporary = path.with_extension("tmp");
    // Losing a minute of history must never disturb mining.
    if let Ok(content) = serde_json::to_vec(&days) {
        if std::fs::write(&temporary, content).is_ok() {
            let _ = std::fs::rename(&temporary, &path);
        }
    }
}

fn record(days: &mut Vec<MiningDay>, now: u64, coin: &str, seconds: u64, watts: Option<f64>) {
    let day = now / 86_400;
    days.retain(|entry| entry.day + DAYS_KEPT > day);
    let index = days
        .iter()
        .position(|entry| entry.day == day && entry.coin == coin)
        .unwrap_or_else(|| {
            days.push(MiningDay {
                day,
                coin: coin.to_owned(),
                ..MiningDay::default()
            });
            days.len() - 1
        });
    let entry = &mut days[index];
    entry.seconds += seconds;
    if let Some(watts) = watts.filter(|watts| watts.is_finite() && *watts >= 0.0) {
        entry.measured_seconds += seconds;
        entry.watt_hours += watts * seconds as f64 / 3600.0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adds_time_and_electricity_per_day_and_per_coin() {
        let mut days = Vec::new();
        let now = 100 * 86_400;
        for minute in 0..60 {
            record(&mut days, now + minute * 60, "ALPH", 60, Some(30.0));
        }
        record(&mut days, now, "XMR", 60, None);
        assert_eq!(days[0].seconds, 3600);
        assert!((days[0].watt_hours - 30.0).abs() < 1e-9);
        assert_eq!((days[1].seconds, days[1].measured_seconds), (60, 0));
        record(&mut days, now + 31 * 86_400, "ALPH", 60, None);
        assert_eq!(days.len(), 1);
    }
}
