//! The temperature at which mining stops, chosen by the owner of the card and kept on this computer.

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};

pub const DEFAULT_STOP_CELSIUS: u8 = 85;
pub const MIN_STOP_CELSIUS: u8 = 75;
/// Under the 98 C at which the platform sets a machine aside.
pub const MAX_STOP_CELSIUS: u8 = 95;
/// Same file as the Host of September 2026, so an owner finds their choice again.
const FILE_NAME: &str = "mining-thermal-settings.json";

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Settings {
    stop_celsius: u8,
}

/// Where this computer keeps what its owner chose.
pub fn folder() -> Option<PathBuf> {
    let folder = std::env::var_os("GPUBNB_DATA_DIR")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from);
    #[cfg(target_os = "windows")]
    let base = std::env::var_os("LOCALAPPDATA").map(PathBuf::from);
    #[cfg(target_os = "macos")]
    let base = std::env::var_os("HOME")
        .map(|home| PathBuf::from(home).join("Library/Application Support"));
    #[cfg(all(unix, not(target_os = "macos")))]
    let base = std::env::var_os("XDG_STATE_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/state")));
    folder.or_else(|| base.map(|base| base.join("GPUbnb").join("Host")))
}

fn path() -> Option<PathBuf> {
    folder().map(|folder| folder.join(FILE_NAME))
}

/// The owner's limit, or 85 C when there is none or the file is damaged.
pub fn stop_celsius() -> u8 {
    path().map_or(DEFAULT_STOP_CELSIUS, |path| read(&path))
}

fn read(path: &Path) -> u8 {
    std::fs::read(path)
        .ok()
        .and_then(|bytes| serde_json::from_slice::<Settings>(&bytes).ok())
        .filter(|settings| settings.stop_celsius >= MIN_STOP_CELSIUS)
        .map_or(DEFAULT_STOP_CELSIUS, |settings| {
            settings.stop_celsius.min(MAX_STOP_CELSIUS)
        })
}

pub fn save(stop_celsius: u8) -> Result<(), &'static str> {
    write(
        &path().ok_or("mining_thermal_settings_write_failed")?,
        stop_celsius,
    )
}

fn write(path: &Path, stop_celsius: u8) -> Result<(), &'static str> {
    if !(MIN_STOP_CELSIUS..=MAX_STOP_CELSIUS).contains(&stop_celsius) {
        return Err("mining_thermal_stop_out_of_range");
    }
    let failed = "mining_thermal_settings_write_failed";
    let folder = path.parent().ok_or(failed)?;
    std::fs::create_dir_all(folder).map_err(|_| failed)?;
    let content = serde_json::to_vec_pretty(&Settings { stop_celsius }).map_err(|_| failed)?;
    let temporary = path.with_extension("tmp");
    std::fs::write(&temporary, content).map_err(|_| failed)?;
    std::fs::rename(&temporary, path).map_err(|_| failed)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_owner_chooses_between_75_and_95() {
        let folder = std::env::temp_dir().join(format!("gpubnb-thermal-{}", std::process::id()));
        let path = folder.join(FILE_NAME);
        assert_eq!(read(&path), 85);
        for limit in [75, 95] {
            write(&path, limit).unwrap();
            assert_eq!(read(&path), limit);
        }
        for refused in [0, 74, 96, 255] {
            assert!(write(&path, refused).is_err());
        }
        assert_eq!(read(&path), 95);
        // The Host of September allowed 98.
        std::fs::write(&path, r#"{"stopCelsius": 98}"#).unwrap();
        assert_eq!(read(&path), 95);
        for damaged in [r#"{"stopCelsius": 20}"#, r#"{"stopCelsius": 900}"#, "x"] {
            std::fs::write(&path, damaged).unwrap();
            assert_eq!(read(&path), 85);
        }
        std::fs::remove_dir_all(&folder).unwrap();
    }
}
