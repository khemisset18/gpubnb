//! The folder where the owner puts their own mining programs (see `custom_miner.rs`).

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use crate::miner_paths;
use crate::mining_configuration::custom_miner::{
    validate_program_name, CustomMiner, LOLMINER_ALGORITHMS, PERSONAL_PROFILE, XMRIG_ALGORITHMS,
};
use crate::secure_launcher;
use serde::Serialize;
use std::path::{Path, PathBuf};

pub fn personal_root(approved_root: &Path) -> Result<PathBuf, &'static str> {
    let root = approved_root
        .parent()
        .ok_or("custom_program_folder_unavailable")?
        .join("personnel");
    std::fs::create_dir_all(&root).map_err(|_| "custom_program_folder_unavailable")?;
    root.canonicalize()
        .map_err(|_| "custom_program_folder_unavailable")
}

/// The program the owner chose, refused if the file changed since.
pub fn personal_program(root: &Path, custom: &CustomMiner) -> Result<PathBuf, &'static str> {
    custom.validate(PERSONAL_PROFILE)?;
    let path = root
        .join(&custom.program)
        .canonicalize()
        .map_err(|_| "custom_program_missing")?;
    if path.parent() != Some(root) || !path.is_file() {
        return Err("custom_program_missing");
    }
    let hash = secure_launcher::sha256_file(&path).map_err(|_| "custom_program_missing")?;
    secure_launcher::constant_time_hex_eq(&hash, &custom.program_sha256)
        .then_some(path)
        .ok_or("custom_program_changed")
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PersonalProgram {
    pub name: String,
    pub sha256: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CustomMinerChoices {
    pub lolminer_algorithms: &'static [&'static str],
    pub xmrig_algorithms: &'static [&'static str],
    pub folder: String,
    pub programs: Vec<PersonalProgram>,
}

pub fn programs_in(root: &Path) -> Vec<PathBuf> {
    let Ok(entries) = std::fs::read_dir(root) else {
        return Vec::new();
    };
    let mut programs: Vec<PathBuf> = entries
        .filter_map(|entry| entry.ok()?.path().canonicalize().ok())
        .filter(|path| {
            path.is_file()
                && path
                    .file_name()
                    .and_then(|name| name.to_str())
                    .is_some_and(|name| validate_program_name(name).is_ok())
        })
        .collect();
    programs.sort();
    programs.truncate(32);
    programs
}

pub fn choices() -> Result<CustomMinerChoices, &'static str> {
    let root = personal_root(&miner_paths::approved_miner_root()?)?;
    let programs = programs_in(&root)
        .into_iter()
        .filter_map(|path| {
            Some(PersonalProgram {
                name: path.file_name()?.to_str()?.to_owned(),
                sha256: secure_launcher::sha256_file(&path).ok()?,
            })
        })
        .collect();
    let folder = root.to_string_lossy();
    Ok(CustomMinerChoices {
        lolminer_algorithms: LOLMINER_ALGORITHMS,
        xmrig_algorithms: XMRIG_ALGORITHMS,
        folder: folder.trim_start_matches(r"\\?\").to_owned(),
        programs,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_program_changed_after_the_choice_is_refused() {
        let root = std::env::temp_dir().join(format!("gpubnb-personal-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let root = root.canonicalize().unwrap();
        let file = root.join("mineur.exe");
        std::fs::write(&file, b"one").unwrap();
        let hash = secure_launcher::sha256_file(&file).unwrap();
        let custom = CustomMiner {
            program: "mineur.exe".into(),
            program_sha256: hash,
            options: "{pool} {wallet}".into(),
            ..CustomMiner::default()
        };
        assert_eq!(programs_in(&root), [file.canonicalize().unwrap()]);
        assert!(personal_program(&root, &custom).is_ok());
        std::fs::write(&file, b"two").unwrap();
        assert_eq!(
            personal_program(&root, &custom),
            Err("custom_program_changed")
        );
        std::fs::remove_dir_all(&root).unwrap();
        assert_eq!(
            personal_program(&root, &custom),
            Err("custom_program_missing")
        );
    }
}
