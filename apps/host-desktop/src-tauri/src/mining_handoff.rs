//! A rental always takes the card from the miner, and the miner takes it back afterwards.
//!
//! The agent service writes `gpu-resource-rental-v1.json` the moment a rental claims the card
//! and removes the claim once the renter's space is cleaned. This module only reads that file:
//! mining stops while a claim exists, and starts again on its own when it is gone. The website
//! is never asked anything.

use serde::Serialize;
use std::path::{Path, PathBuf};

const CLAIMS_FILE: &str = "gpu-resource-rental-v1.json";
/// The card must stay free this long before mining takes it back.
const FREE_SECONDS: u64 = 15;
/// Wait before trying again when the pool cannot be reached.
const RETRY_SECONDS: u64 = 60;
/// A miner that stopped by itself is started again, but not for ever: a wrong command would loop.
const RESTART_SECONDS: u64 = 15;
const RESTARTS_PER_HOUR: usize = 5;

pub fn claims_path(agent_data: &Path) -> PathBuf {
    agent_data.join(CLAIMS_FILE)
}

/// True while a rental holds the card, and also when the file cannot be understood: in doubt the
/// renter keeps priority.
pub fn rental_holds_card(claims: &Path) -> bool {
    let content = match std::fs::read(claims) {
        Ok(content) => content,
        Err(error) => return error.kind() != std::io::ErrorKind::NotFound,
    };
    serde_json::from_slice::<serde_json::Value>(&content)
        .ok()
        .as_ref()
        .and_then(|value| value.get("resources")?.as_object())
        .map_or(true, |resources| !resources.is_empty())
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Waiting {
    Rental,
    Heat,
    Pool,
    Restart,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    Nothing,
    Stop,
    Start,
}

#[derive(Debug, Default)]
pub struct Handoff {
    /// The owner pressed start and has not pressed stop since.
    wanted: bool,
    waiting: Option<Waiting>,
    free_since: Option<u64>,
    retry_at: u64,
    restarts: Vec<u64>,
}

impl Handoff {
    pub fn set_wanted(&mut self, wanted: bool) {
        *self = Self {
            wanted,
            ..Self::default()
        };
    }

    pub fn waiting(&self) -> Option<Waiting> {
        self.waiting
    }

    pub fn start_failed(&mut self, now: u64) {
        self.waiting = Some(Waiting::Pool);
        self.retry_at = now + RETRY_SECONDS;
    }

    /// One look at the machine, every two seconds.
    pub fn observe(&mut self, now: u64, rental: bool, running: bool, too_hot: bool) -> Step {
        if rental {
            self.free_since = None;
            if self.wanted {
                self.waiting = Some(Waiting::Rental);
            }
            return if running { Step::Stop } else { Step::Nothing };
        }
        let free_since = *self.free_since.get_or_insert(now);
        if !self.wanted || running {
            self.waiting = None;
            return Step::Nothing;
        }
        if too_hot {
            self.waiting = Some(Waiting::Heat);
            return Step::Nothing;
        }
        if self.waiting.is_none() {
            self.restarts.retain(|at| at + 3600 > now);
            if self.restarts.len() < RESTARTS_PER_HOUR {
                self.restarts.push(now);
                self.waiting = Some(Waiting::Restart);
                self.retry_at = now + RESTART_SECONDS;
            }
            return Step::Nothing;
        }
        if now < free_since + FREE_SECONDS || now < self.retry_at {
            return Step::Nothing;
        }
        Step::Start
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mining_gives_the_card_to_a_rental_and_takes_it_back() {
        let mut handoff = Handoff::default();
        handoff.set_wanted(true);
        assert_eq!(handoff.observe(0, false, true, false), Step::Nothing);
        assert_eq!(handoff.observe(2, true, true, false), Step::Stop);
        assert_eq!(handoff.waiting(), Some(Waiting::Rental));
        assert_eq!(handoff.observe(4, true, false, false), Step::Nothing);
        assert_eq!(handoff.observe(100, false, false, false), Step::Nothing);
        assert_eq!(handoff.observe(114, false, false, false), Step::Nothing);
        assert_eq!(handoff.observe(115, false, false, false), Step::Start);
        assert_eq!(handoff.observe(117, false, true, false), Step::Nothing);
        assert_eq!(handoff.waiting(), None);
    }

    #[test]
    fn a_second_rental_restarts_the_wait() {
        let mut handoff = Handoff::default();
        handoff.set_wanted(true);
        handoff.observe(0, true, true, false);
        handoff.observe(10, false, false, false);
        handoff.observe(20, true, false, false);
        assert_eq!(handoff.observe(30, false, false, false), Step::Nothing);
        assert_eq!(handoff.observe(44, false, false, false), Step::Nothing);
        assert_eq!(handoff.observe(45, false, false, false), Step::Start);
    }

    #[test]
    fn a_manual_stop_is_never_undone_and_a_crash_is_restarted_five_times_an_hour() {
        let mut handoff = Handoff::default();
        handoff.set_wanted(true);
        handoff.observe(0, true, true, false);
        handoff.set_wanted(false);
        assert_eq!(handoff.observe(100, false, false, false), Step::Nothing);
        assert_eq!(handoff.observe(200, false, false, false), Step::Nothing);

        handoff.set_wanted(true);
        for crash in 0..5 {
            let now = 300 + crash * 100;
            assert_eq!(handoff.observe(now, false, true, false), Step::Nothing);
            assert_eq!(handoff.observe(now + 2, false, false, false), Step::Nothing);
            assert_eq!(handoff.waiting(), Some(Waiting::Restart));
            assert_eq!(handoff.observe(now + 17, false, false, false), Step::Start);
        }
        handoff.observe(800, false, true, false);
        assert_eq!(handoff.observe(802, false, false, false), Step::Nothing);
        assert_eq!(handoff.waiting(), None);
        assert_eq!(handoff.observe(900, false, false, false), Step::Nothing);
        // An hour later it may try again.
        handoff.observe(4000, false, false, false);
        assert_eq!(handoff.waiting(), Some(Waiting::Restart));
    }

    #[test]
    fn heat_and_an_unreachable_pool_only_delay_the_return() {
        let mut handoff = Handoff::default();
        handoff.set_wanted(true);
        assert_eq!(handoff.observe(0, false, false, true), Step::Nothing);
        assert_eq!(handoff.waiting(), Some(Waiting::Heat));
        assert_eq!(handoff.observe(20, false, false, false), Step::Start);
        handoff.start_failed(20);
        assert_eq!(handoff.waiting(), Some(Waiting::Pool));
        assert_eq!(handoff.observe(79, false, false, false), Step::Nothing);
        assert_eq!(handoff.observe(80, false, false, false), Step::Start);
    }

    #[test]
    fn the_claim_file_of_the_agent_is_understood_and_doubt_favours_the_renter() {
        let file = std::env::temp_dir().join(format!("gpubnb-claims-{}.json", std::process::id()));
        let _ = std::fs::remove_file(&file);
        assert!(!rental_holds_card(&file));
        std::fs::write(&file, r#"{"resources":{},"schemaVersion":1}"#).unwrap();
        assert!(!rental_holds_card(&file));
        let claim = r#"{"resources":{"r":{"state":"PREEMPTING"}},"schemaVersion":1}"#;
        std::fs::write(&file, claim).unwrap();
        assert!(rental_holds_card(&file));
        std::fs::write(&file, "{").unwrap();
        assert!(rental_holds_card(&file));
        std::fs::remove_file(&file).unwrap();
    }
}
