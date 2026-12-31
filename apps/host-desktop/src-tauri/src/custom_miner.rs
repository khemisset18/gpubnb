//! A coin the owner adds on their own machine. Two ways:
//!
//! * the coin uses an algorithm that lolMiner or XMRig, already verified by GPUbnb, can mine;
//! * it does not: the owner puts their own mining program in the `personnel` folder. GPUbnb only
//!   starts programs of that folder, and only while the file is the one the owner chose.

#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]

use serde::{Deserialize, Serialize};

pub const LOLMINER_PROFILE: &str = "lolminer_custom";
pub const XMRIG_PROFILE: &str = "xmrig_custom";
pub const PERSONAL_PROFILE: &str = "personal_miner";
const MAX_OPTIONS_LEN: usize = 2048;
/// `personnel/rigel-1.23/rigel.exe`: miners are published as a folder.
pub const MAX_FOLDER_DEPTH: usize = 4;

/// `lolMiner --list-algos`, version 1.98a.
pub const LOLMINER_ALGORITHMS: &[&str] = &[
    "ALEPH",
    "AUTOLYKOS2",
    "BEAM-III",
    "C29AE",
    "C30CTX",
    "C31",
    "C32",
    "CR29",
    "EQUI144_5",
    "EQUI144_5_EXCC",
    "EQUI192_7",
    "EQUI210_9",
    "ETCHASH",
    "ETHASH",
    "ETHASHB3",
    "FISHHASH",
    "FLUX",
    "GRAM",
    "KARLSENV2",
    "NEXA",
    "OCTOPUS",
    "PYRIN",
    "PYRINV2",
    "RADIANT",
    "SHA3X",
    "UBQHASH",
];
/// Processor algorithms of XMRig 6.26.0.
pub const XMRIG_ALGORITHMS: &[&str] = &[
    "rx/0",
    "rx/wow",
    "rx/arq",
    "rx/graft",
    "rx/sfx",
    "rx/yada",
    "cn/r",
    "cn/half",
    "cn/upx2",
    "cn-lite/1",
    "cn-heavy/0",
    "cn-heavy/tube",
    "cn-heavy/xhv",
    "cn-pico",
    "cn-pico/tlo",
    "ghostrider",
    "argon2/chukwa",
    "argon2/chukwav2",
    "argon2/ninja",
];

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct CustomMiner {
    #[serde(default)]
    pub algorithm: String,
    /// Equihash coins need their own word, for example `BgoldPoW`.
    #[serde(default)]
    pub personalization: String,
    #[serde(default)]
    pub program: String,
    #[serde(default)]
    pub program_sha256: String,
    /// Options of the owner's program, as typed. `{pool}`, `{serveur}`, `{wallet}` and `{worker}`
    /// are replaced when present.
    #[serde(default)]
    pub options: String,
}

impl CustomMiner {
    pub fn validate(&self, profile_id: &str) -> Result<(), &'static str> {
        match profile_id {
            LOLMINER_PROFILE => {
                if !LOLMINER_ALGORITHMS.contains(&self.algorithm.as_str()) {
                    return Err("custom_algorithm_unknown");
                }
                let needed = matches!(self.algorithm.as_str(), "EQUI144_5" | "EQUI192_7");
                let word = &self.personalization;
                if needed != !word.is_empty()
                    || word.len() > 16
                    || !word
                        .bytes()
                        .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_')
                {
                    return Err("custom_personalization_invalid");
                }
                Ok(())
            }
            XMRIG_PROFILE => XMRIG_ALGORITHMS
                .contains(&self.algorithm.as_str())
                .then_some(())
                .ok_or("custom_algorithm_unknown"),
            PERSONAL_PROFILE => {
                validate_program_name(&self.program)?;
                if self.program_sha256.len() != 64
                    || !self
                        .program_sha256
                        .bytes()
                        .all(|byte| byte.is_ascii_digit() || matches!(byte, b'a'..=b'f'))
                {
                    return Err("custom_program_not_chosen");
                }
                if self.options.len() > MAX_OPTIONS_LEN
                    || self.options.bytes().any(|byte| byte.is_ascii_control())
                {
                    return Err("custom_options_invalid");
                }
                split_options(&self.options).map(|_| ())
            }
            _ => Err("mining_profile_not_approved"),
        }
    }

    /// Options of the owner's program. It is started directly, never through a command prompt,
    /// so a character of the address can never become a command.
    pub fn personal_arguments(&self, pool: &str, wallet: &str, worker: &str) -> Vec<String> {
        let server = pool.split_once("://").map_or(pool, |(_, server)| server);
        split_options(&self.options)
            .unwrap_or_default()
            .into_iter()
            .map(|option| {
                option
                    .replace("{pool}", pool)
                    .replace("{serveur}", server)
                    .replace("{wallet}", wallet)
                    .replace("{worker}", worker)
            })
            .collect()
    }
}

/// Cuts a command line as PowerShell does for simple commands: spaces separate, quotes group.
/// Pipes and chained commands are refused, since no command prompt runs here: a script does that.
fn split_options(options: &str) -> Result<Vec<String>, &'static str> {
    let mut words = Vec::new();
    let mut word: Option<String> = None;
    let mut quote = None;
    for character in options.chars() {
        match (quote, character) {
            (Some(open), _) if open == character => quote = None,
            (None, '"' | '\'') => {
                quote = Some(character);
                word.get_or_insert_with(String::new);
            }
            (None, '|' | '&' | '>' | '<' | '`') => return Err("custom_options_need_a_script"),
            (None, _) if character.is_whitespace() => words.extend(word.take()),
            _ => word.get_or_insert_with(String::new).push(character),
        }
    }
    if quote.is_some() {
        return Err("custom_options_invalid");
    }
    words.extend(word);
    Ok(words)
}

pub fn is_powershell_script(name: &str) -> bool {
    cfg!(target_os = "windows") && name.to_ascii_lowercase().ends_with(".ps1")
}

pub fn validate_program_name(name: &str) -> Result<(), &'static str> {
    let right_kind = !cfg!(target_os = "windows")
        || name.to_ascii_lowercase().ends_with(".exe")
        || is_powershell_script(name);
    let mut parts = name.split(['/', '\\']);
    if name.len() > 200
        || name.contains(':')
        || name.chars().any(char::is_control)
        || parts.clone().count() > MAX_FOLDER_DEPTH
        || parts.any(|part| part.is_empty() || part.starts_with('.'))
        || !right_kind
    {
        return Err("custom_program_not_chosen");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn personal(program: &str, hash: &str, options: &str) -> CustomMiner {
        CustomMiner {
            program: program.into(),
            program_sha256: hash.into(),
            options: options.into(),
            ..CustomMiner::default()
        }
    }

    #[test]
    fn known_algorithms_only_and_equihash_needs_its_word() {
        let coin = |algorithm: &str, word: &str| CustomMiner {
            algorithm: algorithm.into(),
            personalization: word.into(),
            ..CustomMiner::default()
        };
        assert!(coin("KARLSENV2", "").validate(LOLMINER_PROFILE).is_ok());
        assert!(coin("rx/wow", "").validate(XMRIG_PROFILE).is_ok());
        assert!(coin("rx/wow", "").validate(LOLMINER_PROFILE).is_err());
        assert!(coin("--pool", "").validate(LOLMINER_PROFILE).is_err());
        assert!(coin("EQUI144_5", "").validate(LOLMINER_PROFILE).is_err());
        assert!(coin("EQUI144_5", "BgoldPoW")
            .validate(LOLMINER_PROFILE)
            .is_ok());
        assert!(coin("EQUI144_5", "a b").validate(LOLMINER_PROFILE).is_err());
        assert!(coin("ALEPH", "").validate("powershell").is_err());
    }

    #[test]
    fn a_personal_program_cannot_leave_its_folder() {
        let hash = "a".repeat(64);
        for name in [
            "",
            "..",
            "../x.exe",
            r"..\x.exe",
            "C:x.exe",
            ".x.exe",
            r"a\..\..\x.exe",
            r"\\s\x.exe",
            "/x.exe",
        ] {
            let custom = personal(name, &hash, "{pool} {wallet}");
            assert!(custom.validate(PERSONAL_PROFILE).is_err(), "{name}");
        }
        let inside = personal("rigel-1.2/rigel.exe", &hash, "");
        assert!(inside.validate(PERSONAL_PROFILE).is_ok());
    }

    #[test]
    fn options_are_filled_without_any_command_prompt() {
        let custom = personal(
            "m.exe",
            &"a".repeat(64),
            "-o {pool} -s {serveur} -u {wallet}.{worker}",
        );
        assert!(custom.validate(PERSONAL_PROFILE).is_ok());
        assert_eq!(
            custom.personal_arguments("stratum+tcp://p.example:1", "w&calc", "pc"),
            [
                "-o",
                "stratum+tcp://p.example:1",
                "-s",
                "p.example:1",
                "-u",
                "w&calc.pc"
            ]
        );
        let typed = personal(
            "m.exe",
            &"a".repeat(64),
            r#"-u abc.pc --name "my pc" -p '' ;x"#,
        );
        assert_eq!(
            typed.personal_arguments("", "", ""),
            ["-u", "abc.pc", "--name", "my pc", "-p", "", ";x"]
        );
        for options in ["-a x | more", "-a x && calc", "-a x > file", "-a \"x"] {
            let custom = personal("m.exe", &"a".repeat(64), options);
            assert!(custom.validate(PERSONAL_PROFILE).is_err(), "{options}");
        }
    }
}
