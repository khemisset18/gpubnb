//! The folder where the owner puts their own mining programs (see `custom_miner.rs`).

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use crate::miner_paths;
use crate::mining_configuration::custom_miner::{
    validate_program_name, CustomMiner, LOLMINER_ALGORITHMS, MAX_FOLDER_DEPTH, PERSONAL_PROFILE,
    XMRIG_ALGORITHMS,
};
use crate::secure_launcher;
use serde::Serialize;
use std::path::{Path, PathBuf};

const MAX_PROGRAMS: usize = 200;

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
    let path = locate(root, &custom.program)?;
    let hash = secure_launcher::sha256_file(&path).map_err(|_| "custom_program_missing")?;
    secure_launcher::constant_time_hex_eq(&hash, &custom.program_sha256)
        .then_some(path)
        .ok_or("custom_program_changed")
}

fn locate(root: &Path, program: &str) -> Result<PathBuf, &'static str> {
    validate_program_name(program)?;
    let path = program
        .split(['/', '\\'])
        .fold(root.to_path_buf(), |path, part| path.join(part))
        .canonicalize()
        .map_err(|_| "custom_program_missing")?;
    // A shortcut to another place is not a program of this folder.
    (path.starts_with(root) && path.is_file())
        .then_some(path)
        .ok_or("custom_program_missing")
}

/// Fingerprint of the program at the moment the owner chooses it.
pub fn choose(program: &str) -> Result<String, &'static str> {
    let root = personal_root(&miner_paths::approved_miner_root()?)?;
    secure_launcher::sha256_file(&locate(&root, program)?).map_err(|_| "custom_program_missing")
}

const SCRIPT_TEMPLATE: &str = "\u{feff}# Votre script de minage. Enregistrez-le (Ctrl + S) avant de revenir dans GPUunion.\r\n\
    # Tout ce qui s'\u{e9}crit dans PowerShell marche ici. GPUunion arr\u{ea}te tout quand une location arrive.\r\n\
    #\r\n\
    # Un seul mineur :\r\n\
    # .\\mineur.exe -a algorithme -o votre-pool:port -u votre-portefeuille\r\n\
    #\r\n\
    # Carte graphique et processeur en m\u{ea}me temps :\r\n\
    # Start-Process -NoNewWindow .\\mineur-carte.exe '-a algorithme -o votre-pool:port -u votre-portefeuille'\r\n\
    # .\\mineur-processeur.exe -a algorithme -o votre-pool:port -u votre-portefeuille\r\n";

/// Creates the owner's script and opens it in Notepad. The text is typed there, by the owner: the
/// page of the application never writes a program itself.
pub fn open_script(symbol: &str) -> Result<String, &'static str> {
    if symbol.is_empty() || symbol.len() > 12 || !symbol.bytes().all(|b| b.is_ascii_alphanumeric())
    {
        return Err("custom_program_not_chosen");
    }
    let root = personal_root(&miner_paths::approved_miner_root()?)?;
    let name = format!("script-{symbol}.ps1");
    let path = root.join(&name);
    if !path.exists() {
        std::fs::write(&path, SCRIPT_TEMPLATE).map_err(|_| "custom_program_folder_unavailable")?;
    }
    let editor = if cfg!(target_os = "windows") {
        "notepad.exe"
    } else {
        "xdg-open"
    };
    std::process::Command::new(editor)
        .arg(plain_path(&path))
        .spawn()
        .map_err(|_| "custom_program_folder_unavailable")?;
    Ok(name)
}

/// Opens the folder on the owner's screen.
pub fn open_folder() -> Result<(), &'static str> {
    let root = personal_root(&miner_paths::approved_miner_root()?)?;
    let opener = if cfg!(target_os = "windows") {
        "explorer.exe"
    } else {
        "xdg-open"
    };
    std::process::Command::new(opener)
        .arg(plain_path(&root))
        .spawn()
        .map(|_| ())
        .map_err(|_| "custom_program_folder_unavailable")
}

/// Without the `\\\\?\\` prefix that Explorer and PowerShell do not accept.
pub fn plain_path(path: &Path) -> String {
    path.to_string_lossy()
        .trim_start_matches(r"\\?\")
        .to_owned()
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CustomMinerChoices {
    pub lolminer_algorithms: &'static [&'static str],
    pub xmrig_algorithms: &'static [&'static str],
    pub folder: String,
    pub programs: Vec<String>,
}

/// Every program of the folder, including in the folder a miner is published in.
pub fn programs_in(root: &Path) -> Vec<PathBuf> {
    let mut programs = Vec::new();
    collect_programs(root, root, MAX_FOLDER_DEPTH, &mut programs);
    programs.sort();
    programs
}

fn collect_programs(root: &Path, folder: &Path, depth: usize, programs: &mut Vec<PathBuf>) {
    let Ok(entries) = std::fs::read_dir(folder) else {
        return;
    };
    for path in entries.filter_map(|entry| entry.ok()?.path().canonicalize().ok()) {
        if programs.len() >= MAX_PROGRAMS || !path.starts_with(root) {
            continue;
        }
        if path.is_dir() && depth > 1 {
            collect_programs(root, &path, depth - 1, programs);
        } else if path.is_file() && relative_name(root, &path).is_some() {
            programs.push(path);
        }
    }
}

fn relative_name(root: &Path, path: &Path) -> Option<String> {
    let name = path.strip_prefix(root).ok()?.to_str()?.replace('\\', "/");
    validate_program_name(&name).ok().map(|()| name)
}

/// What the owner's miner wrote last, as a PowerShell window would show it.
pub fn last_lines() -> Result<String, &'static str> {
    let logs = miner_paths::approved_miner_root()?.join("logs");
    let mut text = String::new();
    for name in ["miner-stderr.log", "miner-stdout.log"] {
        text.push_str(&readable(&tail(&logs.join(name)).unwrap_or_default()));
    }
    let lines: Vec<&str> = text
        .lines()
        .filter(|line| !line.trim().is_empty())
        .collect();
    Ok(lines[lines.len().saturating_sub(14)..].join("\n"))
}

fn tail(path: &Path) -> std::io::Result<String> {
    use std::io::{Read, Seek, SeekFrom};
    let mut file = std::fs::File::open(path)?;
    let start = file.metadata()?.len().saturating_sub(6 * 1024);
    file.seek(SeekFrom::Start(start))?;
    let mut bytes = Vec::new();
    file.take(6 * 1024).read_to_end(&mut bytes)?;
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}

/// Without the colour codes miners write between the words.
fn readable(text: &str) -> String {
    let mut clean = String::with_capacity(text.len());
    let mut characters = text.chars();
    while let Some(character) = characters.next() {
        match character {
            '\u{1b}' => {
                characters.by_ref().skip(1).find(char::is_ascii_alphabetic);
            }
            '\n' | '\t' => clean.push(character),
            _ if character.is_control() => {}
            _ => clean.push(character),
        }
    }
    clean.push('\n');
    clean
}

pub fn choices() -> Result<CustomMinerChoices, &'static str> {
    let root = personal_root(&miner_paths::approved_miner_root()?)?;
    Ok(CustomMinerChoices {
        lolminer_algorithms: LOLMINER_ALGORITHMS,
        xmrig_algorithms: XMRIG_ALGORITHMS,
        folder: plain_path(&root),
        programs: programs_in(&root)
            .iter()
            .filter_map(|path| relative_name(&root, path))
            .collect(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn colour_codes_of_a_miner_are_not_shown() {
        assert_eq!(
            readable("\u{1b}[1;32mok\u{1b}[0m 5 MH/s\r\n"),
            "ok 5 MH/s\n\n"
        );
    }

    #[test]
    fn a_program_changed_after_the_choice_is_refused() {
        let root = std::env::temp_dir().join(format!("gpubnb-personal-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let root = root.canonicalize().unwrap();
        std::fs::create_dir_all(root.join("mineur-1.0")).unwrap();
        let file = root.join("mineur-1.0").join("mineur.exe");
        std::fs::write(&file, b"one").unwrap();
        let hash = secure_launcher::sha256_file(&file).unwrap();
        let custom = CustomMiner {
            program: "mineur-1.0/mineur.exe".into(),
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
