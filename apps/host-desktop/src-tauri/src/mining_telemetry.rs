use crate::miner_paths;
use serde::Serialize;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

const MAX_TELEMETRY_TAIL_BYTES: u64 = 256 * 1024;

#[derive(Clone, Debug, Default, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MiningTelemetry {
    pub available: bool,
    pub device_name: Option<String>,
    pub hashrate: Option<f64>,
    pub hashrate_unit: Option<String>,
    /// Mean of the last ten minutes or so, heat pauses included.
    pub average_hashrate: Option<f64>,
    /// Work per watt, in `hashrate_unit` per watt.
    pub efficiency: Option<f64>,
    pub fan_percent: Option<f64>,
    pub rejected_shares: Option<u64>,
    pub pool_latency_ms: Option<u64>,
    pub accepted_shares: Option<u64>,
    pub stale_shares: Option<u64>,
    pub hardware_errors: Option<u64>,
    pub temperature_celsius: Option<f64>,
    pub power_watts: Option<f64>,
    pub uptime_seconds: Option<u64>,
    pub pool_connected: bool,
}

pub fn read(profile_id: &str) -> Result<MiningTelemetry, &'static str> {
    let root = miner_paths::approved_miner_root()?;
    let log = read_tail(&root.join("logs").join("miner-stdout.log"))?;
    // An owner's own program may be one of the two miners understood here.
    let personal = profile_id == "personal_miner";
    Ok(
        if profile_id.starts_with("xmrig_") || (personal && log.contains("* ABOUT")) {
            parse_xmrig(&log)
        } else if profile_id.starts_with("lolminer_")
            || (personal && log.contains("Setup Miner..."))
        {
            parse_lolminer(&log)
        } else {
            MiningTelemetry::default()
        },
    )
}

fn read_tail(path: &Path) -> Result<String, &'static str> {
    let mut file = File::open(path).map_err(|_| "miner_telemetry_log_unavailable")?;
    let len = file
        .metadata()
        .map_err(|_| "miner_telemetry_log_unavailable")?
        .len();
    let start = len.saturating_sub(MAX_TELEMETRY_TAIL_BYTES);
    file.seek(SeekFrom::Start(start))
        .map_err(|_| "miner_telemetry_log_unavailable")?;
    let mut bytes = Vec::with_capacity((len - start) as usize);
    file.read_to_end(&mut bytes)
        .map_err(|_| "miner_telemetry_log_unavailable")?;
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}

fn latest_session<'a>(log: &'a str, marker: &str) -> &'a str {
    log.rsplit_once(marker)
        .map(|(_, session)| session)
        .unwrap_or(log)
}

fn parse_lolminer(log: &str) -> MiningTelemetry {
    let session = latest_session(log, "Setup Miner...");
    let mut telemetry = MiningTelemetry {
        pool_connected: session.contains("Authorized worker:") || session.contains("Connected to:"),
        ..MiningTelemetry::default()
    };
    let mut unit = "MH/s".to_owned();
    let mut averages = Vec::new();
    for line in session.lines() {
        let clean = strip_ansi(line);
        if let Some(value) = clean.trim().strip_prefix("Average speed (15s):") {
            averages.extend(
                value
                    .split_whitespace()
                    .next()
                    .and_then(|v| v.parse::<f64>().ok()),
            );
        }
        if clean.contains("A/S/Hw") {
            if let Some(name) = clean.split_whitespace().next() {
                unit = name.replace("h/s", "H/s");
            }
        }
        // With several cards the line `Total` replaces what the first card alone gave.
        let total: Vec<&str> = clean.split_whitespace().collect();
        if let ["Total", speed, _, shares, _, _, power, ..] = total.as_slice() {
            telemetry.hashrate = speed.parse().ok().or(telemetry.hashrate);
            telemetry.power_watts = power.parse().ok().or(telemetry.power_watts);
            if let Some((accepted, stale, hardware)) = parse_shares(shares) {
                telemetry.accepted_shares = Some(accepted);
                telemetry.stale_shares = Some(stale);
                telemetry.hardware_errors = Some(hardware);
            }
        }
        if let Some(value) = clean.strip_prefix("Statistics (") {
            if let Some((_, uptime)) = value.split_once("Uptime:") {
                telemetry.uptime_seconds = parse_uptime(uptime.trim());
            }
        }
        if total.len() < 2 || total[0] != "GPU" || total[1].parse::<u8>().is_err() {
            continue;
        }
        let fields: Vec<&str> = clean.split_whitespace().collect();
        let Some(share_index) = fields
            .iter()
            .position(|field| parse_shares(field).is_some())
        else {
            continue;
        };
        if share_index < 4 || fields.len() <= share_index + 6 {
            continue;
        }
        telemetry.device_name = Some(fields[2..share_index - 2].join(" "));
        telemetry.hashrate = fields[share_index - 2].parse().ok();
        telemetry.hashrate_unit = Some(unit.clone());
        if let Some((accepted, stale, hardware)) = parse_shares(fields[share_index]) {
            telemetry.accepted_shares = Some(accepted);
            telemetry.stale_shares = Some(stale);
            telemetry.hardware_errors = Some(hardware);
        }
        telemetry.power_watts = fields[share_index + 3].parse().ok();
        // The hottest card decides.
        telemetry.temperature_celsius = fields[share_index + 6]
            .parse()
            .ok()
            .into_iter()
            .chain(telemetry.temperature_celsius.filter(|_| fields[1] != "0"))
            .reduce(f64::max);
        telemetry.fan_percent = fields.get(share_index + 7).and_then(|fan| fan.parse().ok());
        telemetry.available = telemetry.hashrate.is_some();
    }
    let recent = &averages[averages.len().saturating_sub(40)..];
    if !recent.is_empty() {
        telemetry.average_hashrate = Some(recent.iter().sum::<f64>() / recent.len() as f64);
    }
    telemetry.efficiency = telemetry
        .hashrate
        .zip(telemetry.power_watts.filter(|watts| *watts > 0.0))
        .map(|(speed, watts)| speed / watts);
    telemetry
}

fn parse_xmrig(log: &str) -> MiningTelemetry {
    let session = latest_session(log, "* ABOUT");
    let mut telemetry = MiningTelemetry {
        pool_connected: session.contains("new job from"),
        ..MiningTelemetry::default()
    };
    for line in session.lines() {
        let clean = strip_ansi(line);
        if let Some(cpu) = clean.trim().strip_prefix("* CPU") {
            telemetry.device_name = cpu.split(" (1)").next().map(str::trim).map(str::to_owned);
        }
        if clean.contains("accepted (") {
            if let Some((accepted, rest)) = clean
                .split("accepted (")
                .nth(1)
                .and_then(|part| part.split_once('/'))
            {
                telemetry.accepted_shares = accepted.parse().ok();
                telemetry.rejected_shares =
                    rest.split(')').next().and_then(|value| value.parse().ok());
            }
            telemetry.pool_latency_ms = clean
                .rsplit_once('(')
                .and_then(|(_, part)| part.split_once(" ms"))
                .and_then(|(value, _)| value.trim().parse().ok());
        }
        if let Some(speed) = clean.split("speed 10s/60s/15m").nth(1) {
            let speeds: Vec<Option<f64>> = speed
                .split_whitespace()
                .take(3)
                .map(|value| value.parse().ok())
                .collect();
            telemetry.hashrate = speeds.first().copied().flatten();
            // The longest mean available: fifteen minutes, then one.
            telemetry.average_hashrate = speeds.iter().skip(1).rev().find_map(|speed| *speed);
            telemetry.hashrate_unit = Some("H/s".into());
            telemetry.available = telemetry.hashrate.is_some();
        }
    }
    telemetry
}

fn parse_shares(value: &str) -> Option<(u64, u64, u64)> {
    let values: Vec<u64> = value
        .split('/')
        .map(str::parse)
        .collect::<Result<_, _>>()
        .ok()?;
    (values.len() == 3).then(|| (values[0], values[1], values[2]))
}

fn parse_uptime(value: &str) -> Option<u64> {
    let mut seconds = 0_u64;
    for field in value.split_whitespace() {
        let (number, multiplier) = match field.as_bytes().last().copied()? {
            b'h' => (&field[..field.len() - 1], 3600),
            b'm' => (&field[..field.len() - 1], 60),
            b's' => (&field[..field.len() - 1], 1),
            _ => continue,
        };
        seconds = seconds.checked_add(number.parse::<u64>().ok()?.checked_mul(multiplier)?)?;
    }
    Some(seconds)
}

fn strip_ansi(value: &str) -> String {
    let mut output = String::with_capacity(value.len());
    let mut characters = value.chars().peekable();
    while let Some(character) = characters.next() {
        if character == '\u{1b}' && characters.peek() == Some(&'[') {
            characters.next();
            for escaped in characters.by_ref() {
                if escaped.is_ascii_alphabetic() {
                    break;
                }
            }
        } else if character != '\r' {
            output.push(character);
        }
    }
    output
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_lolminer_statistics_without_guessing_revenue() {
        let log = "Setup Miner...\nAuthorized worker: wallet\nStatistics (01:51:00); Uptime: 0h 7m 0s\nGPU 0 GTX 1650 113.87 333.33 2/0/0 45.6G 5.771 19.7 495 6000 93 err\n";
        let telemetry = parse_lolminer(log);
        assert_eq!(telemetry.device_name.as_deref(), Some("GTX 1650"));
        assert_eq!(telemetry.hashrate, Some(113.87));
        assert_eq!(telemetry.accepted_shares, Some(2));
        assert_eq!(telemetry.stale_shares, Some(0));
        assert_eq!(telemetry.hardware_errors, Some(0));
        assert_eq!(telemetry.temperature_celsius, Some(93.0));
        assert_eq!(telemetry.power_watts, Some(19.7));
        assert_eq!(telemetry.uptime_seconds, Some(420));
        assert!(telemetry.pool_connected);
    }

    #[test]
    fn reads_units_totals_and_means_of_several_cards() {
        let log = "Setup Miner...\nAverage speed (15s): 10.0 Sol/s\nAverage speed (15s): 20.0 Sol/s\n      Name  Speed  Pool  Shares   Best    Eff.  Power  CCLK  MCLK  Core  Fan\n      Sol/s  Sol/s  A/S/Hw  Share  Sol/s/W      W   MHz   MHz  Temp  Pct\nGPU 0 A 10.0 0.00 1/0/0 0.0 1.0 10.0 300 6000 60 40\nGPU 1 B 30.0 0.00 2/1/0 0.0 1.0 30.0 300 6000 70 50\nTotal 40.0 0.00 3/1/0 0.0 1.0 40.0\n";
        let telemetry = parse_lolminer(log);
        assert_eq!(telemetry.hashrate_unit.as_deref(), Some("Sol/s"));
        assert_eq!(telemetry.hashrate, Some(40.0));
        assert_eq!(telemetry.accepted_shares, Some(3));
        assert_eq!(telemetry.power_watts, Some(40.0));
        assert_eq!(telemetry.average_hashrate, Some(15.0));
        assert_eq!(telemetry.efficiency, Some(1.0));
        assert_eq!(telemetry.fan_percent, Some(50.0));
    }

    #[test]
    fn reads_rejected_shares_and_delay_of_xmrig() {
        let log = "* ABOUT XMRig\ncpu accepted (9/1) diff 20000 (85 ms)\nminer speed 10s/60s/15m 716.0 651.5 640.0 H/s max 800 H/s\n";
        let telemetry = parse_xmrig(log);
        assert_eq!(
            (telemetry.accepted_shares, telemetry.rejected_shares),
            (Some(9), Some(1))
        );
        assert_eq!(telemetry.pool_latency_ms, Some(85));
        assert_eq!(telemetry.average_hashrate, Some(640.0));
    }

    #[test]
    fn only_reads_the_latest_lolminer_session() {
        let log = "Setup Miner...\nGPU 0 OLD 999.0 0 9/9/9 1G 1 99 1 1 99 err\nSetup Miner...\nGPU 0 GTX 1650 80.0 90.0 1/0/0 2G 4 20 1 1 70 ok\n";
        let telemetry = parse_lolminer(log);
        assert_eq!(telemetry.device_name.as_deref(), Some("GTX 1650"));
        assert_eq!(telemetry.hashrate, Some(80.0));
        assert_eq!(telemetry.temperature_celsius, Some(70.0));
    }

    #[test]
    fn parses_xmrig_cpu_hashrate_and_accepted_shares() {
        let log = "* ABOUT XMRig\n * CPU Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz (1) 64-bit\nnet new job from pool\ncpu accepted (2/0) diff 20000\nminer speed 10s/60s/15m 716.0 651.5 n/a H/s\n";
        let telemetry = parse_xmrig(log);
        assert_eq!(telemetry.hashrate, Some(716.0));
        assert_eq!(telemetry.accepted_shares, Some(2));
        assert!(telemetry.pool_connected);
    }
}
