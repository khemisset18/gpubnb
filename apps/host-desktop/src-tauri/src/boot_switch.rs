//! Host app side of the Windows <-> GPUbnb OS switch (agent/gpubnb_agent/boot_switch_agent.py).
//!
//! The agent's Windows service runs in session 0 and cannot see the person at the
//! PC. This module, running in the person's session, shares three small files with
//! it in the agent's data directory (`%ProgramData%\GPUbnb`):
//!
//! * `boot-switch.json` (written here): the owner's choices, automatic switch and
//!   availability windows;
//! * `user-presence.json` (written here every few seconds): keyboard/mouse idle
//!   time and the person's answer to a pending switch;
//! * `boot-switch-request.json` (written by the service, read here): a rental
//!   needs the PC, the question to show, or the countdown in progress.

use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

pub const SETTINGS_FILE: &str = "boot-switch.json";
pub const PRESENCE_FILE: &str = "user-presence.json";
pub const REQUEST_FILE: &str = "boot-switch-request.json";
const MAX_FILE_BYTES: u64 = 16 * 1024;
const MAX_WINDOWS: usize = 14;

#[derive(Clone, Debug, Default, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AvailabilityWindow {
    pub days: Vec<u8>,
    pub start: String,
    pub end: String,
}

#[derive(Clone, Debug, Default, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BootSwitchSettings {
    pub auto_switch: bool,
    #[serde(default)]
    pub availability: Vec<AvailabilityWindow>,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BootSwitchRequest {
    pub key: String,
    pub state: String,
    #[serde(default)]
    pub booking_id: Option<String>,
    #[serde(default)]
    pub starts_at: Option<String>,
    #[serde(default)]
    pub asked_at: Option<String>,
    #[serde(default)]
    pub timeout_seconds: Option<u32>,
    #[serde(default)]
    pub countdown_seconds: Option<u32>,
    #[serde(default)]
    pub reason: Option<String>,
    #[serde(default)]
    pub at: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
struct PresenceAnswer {
    key: String,
    value: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct Presence<'a> {
    idle_seconds: Option<u64>,
    at: String,
    answer: Option<&'a PresenceAnswer>,
}

static ANSWER: Mutex<Option<PresenceAnswer>> = Mutex::new(None);

pub fn data_dir() -> Option<PathBuf> {
    if let Some(dir) = std::env::var_os("GPUBNB_CONFIG_DIR") {
        return Some(PathBuf::from(dir));
    }
    if cfg!(target_os = "windows") {
        return std::env::var_os("PROGRAMDATA").map(|p| PathBuf::from(p).join("GPUbnb"));
    }
    None
}

fn valid_hhmm(value: &str) -> Option<u32> {
    let (h, m) = value.split_once(':')?;
    if h.len() != 2 || m.len() != 2 {
        return None;
    }
    let (h, m): (u32, u32) = (h.parse().ok()?, m.parse().ok()?);
    if m > 59 || h > 24 || (h == 24 && m != 0) {
        return None;
    }
    Some(h * 60 + m)
}

pub fn validate(settings: &BootSwitchSettings) -> Result<(), &'static str> {
    if settings.availability.len() > MAX_WINDOWS {
        return Err("too_many_availability_windows");
    }
    for window in &settings.availability {
        if window.days.is_empty() || window.days.iter().any(|d| *d > 6) {
            return Err("invalid_availability_days");
        }
        let (Some(start), Some(end)) = (valid_hhmm(&window.start), valid_hhmm(&window.end)) else {
            return Err("invalid_availability_time");
        };
        if start >= end {
            return Err("invalid_availability_range");
        }
    }
    Ok(())
}

fn read_bounded(path: &Path) -> Option<String> {
    let meta = std::fs::metadata(path).ok()?;
    if meta.len() > MAX_FILE_BYTES {
        return None;
    }
    std::fs::read_to_string(path).ok()
}

fn write_atomic(path: &Path, contents: &str) -> Result<(), &'static str> {
    let tmp = path.with_extension("tmp");
    std::fs::write(&tmp, contents).map_err(|_| "boot_switch_write_failed")?;
    std::fs::rename(&tmp, path).map_err(|_| "boot_switch_write_failed")
}

pub fn load_settings(dir: &Path) -> BootSwitchSettings {
    read_bounded(&dir.join(SETTINGS_FILE))
        .and_then(|text| serde_json::from_str::<BootSwitchSettings>(&text).ok())
        .filter(|s| validate(s).is_ok())
        .unwrap_or_default()
}

pub fn save_settings(dir: &Path, settings: &BootSwitchSettings) -> Result<(), &'static str> {
    validate(settings)?;
    let text = serde_json::to_string(settings).map_err(|_| "boot_switch_write_failed")?;
    write_atomic(&dir.join(SETTINGS_FILE), &text)
}

pub fn read_request(dir: &Path) -> Option<BootSwitchRequest> {
    let request: BootSwitchRequest =
        serde_json::from_str(&read_bounded(&dir.join(REQUEST_FILE))?).ok()?;
    let bounded = request.key.len() <= 128 && request.state.len() <= 32;
    let known = matches!(request.state.as_str(), "asking" | "switching" | "refused");
    (bounded && known).then_some(request)
}

pub fn set_answer(key: &str, value: &str) -> Result<(), &'static str> {
    if key.is_empty()
        || key.len() > 128
        || !matches!(value, "accept" | "refuse" | "postpone" | "cancel")
    {
        return Err("invalid_boot_switch_answer");
    }
    let mut answer = ANSWER.lock().map_err(|_| "boot_switch_state_unavailable")?;
    *answer = Some(PresenceAnswer {
        key: key.to_owned(),
        value: value.to_owned(),
    });
    Ok(())
}

/// RFC 3339 UTC timestamp, without a date-time dependency.
pub fn rfc3339_utc(time: SystemTime) -> String {
    let secs = time
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let (days, rem) = (secs / 86_400, secs % 86_400);
    // Civil date from days since 1970-01-01 (Howard Hinnant's algorithm).
    let z = days as i64 + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        rem / 3600,
        (rem % 3600) / 60,
        rem % 60
    )
}

#[cfg(target_os = "windows")]
#[allow(unsafe_code)]
pub fn idle_seconds() -> Option<u64> {
    #[repr(C)]
    struct LastInputInfo {
        cb_size: u32,
        dw_time: u32,
    }
    #[link(name = "user32")]
    extern "system" {
        fn GetLastInputInfo(plii: *mut LastInputInfo) -> i32;
    }
    #[link(name = "kernel32")]
    extern "system" {
        fn GetTickCount() -> u32;
    }
    let mut info = LastInputInfo {
        cb_size: std::mem::size_of::<LastInputInfo>() as u32,
        dw_time: 0,
    };
    // SAFETY: `info` is a properly sized, initialised LASTINPUTINFO owned by this
    // frame; both functions only read/write it and have no other preconditions.
    let ok = unsafe { GetLastInputInfo(&mut info) };
    if ok == 0 {
        return None;
    }
    // SAFETY: no arguments, no preconditions.
    let now = unsafe { GetTickCount() };
    Some(u64::from(now.wrapping_sub(info.dw_time)) / 1000)
}

#[cfg(not(target_os = "windows"))]
pub fn idle_seconds() -> Option<u64> {
    None
}

/// Writes the presence file and returns the service's pending request, if any.
pub fn tick(dir: &Path, now: SystemTime) -> Result<Option<BootSwitchRequest>, &'static str> {
    let answer = ANSWER
        .lock()
        .map_err(|_| "boot_switch_state_unavailable")?
        .clone();
    let request = read_request(dir);
    // An answer only matters for the request it was given to.
    let answer = answer.filter(|a| request.as_ref().is_some_and(|r| r.key == a.key));
    let presence = Presence {
        idle_seconds: idle_seconds(),
        at: rfc3339_utc(now),
        answer: answer.as_ref(),
    };
    let text = serde_json::to_string(&presence).map_err(|_| "boot_switch_write_failed")?;
    write_atomic(&dir.join(PRESENCE_FILE), &text)?;
    Ok(request)
}

/// True the first time a given request (key and state) needs the person:
/// the window is then brought to the front once, never repeatedly.
pub fn needs_attention(
    last: &mut Option<(String, String)>,
    request: Option<&BootSwitchRequest>,
) -> bool {
    let Some(request) = request.filter(|r| r.state == "asking" || r.state == "switching") else {
        return false;
    };
    let current = (request.key.clone(), request.state.clone());
    if last.as_ref() == Some(&current) {
        return false;
    }
    *last = Some(current);
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    fn temp_dir() -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "gpubnb-boot-switch-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn rfc3339_matches_known_instants() {
        assert_eq!(rfc3339_utc(UNIX_EPOCH), "1970-01-01T00:00:00Z");
        assert_eq!(
            rfc3339_utc(UNIX_EPOCH + Duration::from_secs(1_798_000_000)),
            "2026-12-23T04:26:40Z"
        );
        assert_eq!(
            rfc3339_utc(UNIX_EPOCH + Duration::from_secs(951_782_400)),
            "2000-02-29T00:00:00Z"
        );
    }

    #[test]
    fn settings_are_validated_and_round_trip() {
        let dir = temp_dir();
        assert_eq!(load_settings(&dir), BootSwitchSettings::default());
        let good = BootSwitchSettings {
            auto_switch: true,
            availability: vec![AvailabilityWindow {
                days: vec![0, 1, 2, 3, 4],
                start: "08:30".into(),
                end: "24:00".into(),
            }],
        };
        save_settings(&dir, &good).unwrap();
        assert_eq!(load_settings(&dir), good);
        for (days, start, end) in [
            (vec![7], "08:00", "09:00"),
            (vec![], "08:00", "09:00"),
            (vec![1], "9:00", "10:00"),
            (vec![1], "10:00", "09:00"),
            (vec![1], "24:30", "24:30"),
        ] {
            let bad = BootSwitchSettings {
                auto_switch: true,
                availability: vec![AvailabilityWindow {
                    days,
                    start: start.into(),
                    end: end.into(),
                }],
            };
            assert!(save_settings(&dir, &bad).is_err());
        }
        assert_eq!(load_settings(&dir), good);
    }

    #[test]
    fn answers_are_bounded_and_only_sent_for_the_matching_request() {
        let dir = temp_dir();
        assert!(set_answer("k", "format c:").is_err());
        assert!(set_answer("", "accept").is_err());
        set_answer("booking-1", "accept").unwrap();
        // No request: the answer is not written.
        assert!(tick(&dir, UNIX_EPOCH).unwrap().is_none());
        let presence: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(dir.join(PRESENCE_FILE)).unwrap())
                .unwrap();
        assert!(presence["answer"].is_null());
        assert_eq!(presence["at"], "1970-01-01T00:00:00Z");
        std::fs::write(dir.join(REQUEST_FILE), r#"{"key":"booking-1","state":"asking","askedAt":"2026-12-18T12:00:00Z","timeoutSeconds":120}"#).unwrap();
        let request = tick(&dir, UNIX_EPOCH).unwrap().unwrap();
        assert_eq!(request.state, "asking");
        let presence: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(dir.join(PRESENCE_FILE)).unwrap())
                .unwrap();
        assert_eq!(presence["answer"]["value"], "accept");
        std::fs::write(
            dir.join(REQUEST_FILE),
            r#"{"key":"booking-1","state":"rm -rf"}"#,
        )
        .unwrap();
        assert!(read_request(&dir).is_none());
    }

    #[test]
    fn attention_is_requested_once_per_request_state() {
        let mut last = None;
        let mut request = BootSwitchRequest {
            key: "b1".into(),
            state: "asking".into(),
            booking_id: None,
            starts_at: None,
            asked_at: None,
            timeout_seconds: Some(120),
            countdown_seconds: None,
            reason: None,
            at: None,
        };
        assert!(needs_attention(&mut last, Some(&request)));
        assert!(!needs_attention(&mut last, Some(&request)));
        request.state = "switching".into();
        assert!(needs_attention(&mut last, Some(&request)));
        request.state = "refused".into();
        assert!(!needs_attention(&mut last, Some(&request)));
        assert!(!needs_attention(&mut last, None));
    }
}
