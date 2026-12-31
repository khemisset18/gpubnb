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
const MAX_OPTIONS_LEN: usize = 512;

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
    /// Options of the owner's program, with `{pool}`, `{serveur}`, `{wallet}` and `{worker}`.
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
                let has = |word: &str| self.options.contains(word);
                (has("{wallet}") && (has("{pool}") || has("{serveur}")))
                    .then_some(())
                    .ok_or("custom_options_incomplete")
            }
            _ => Err("mining_profile_not_approved"),
        }
    }

    /// Options of the owner's program. It is started directly, never through a command prompt,
    /// so a character of the address can never become a command.
    pub fn personal_arguments(&self, pool: &str, wallet: &str, worker: &str) -> Vec<String> {
        let server = pool.split_once("://").map_or(pool, |(_, server)| server);
        self.options
            .split_whitespace()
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

pub fn validate_program_name(name: &str) -> Result<(), &'static str> {
    let right_kind = !cfg!(target_os = "windows") || name.to_ascii_lowercase().ends_with(".exe");
    if name.is_empty()
        || name.len() > 128
        || name.starts_with('.')
        || name.contains(['/', '\\', ':'])
        || name.chars().any(char::is_control)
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
        for name in ["", "..", "../x.exe", r"..\x.exe", "C:x.exe", ".x.exe"] {
            let custom = personal(name, &hash, "{pool} {wallet}");
            assert!(custom.validate(PERSONAL_PROFILE).is_err(), "{name}");
        }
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
        let missing = personal("m.exe", &"a".repeat(64), "-o {pool}");
        assert_eq!(
            missing.validate(PERSONAL_PROFILE),
            Err("custom_options_incomplete")
        );
    }
}
