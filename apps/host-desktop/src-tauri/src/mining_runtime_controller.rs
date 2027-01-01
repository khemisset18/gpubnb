use serde::{Deserialize, Serialize};

use crate::rental_mining_coordinator::{
    CoordinatedGpuState, CoordinatorSnapshot, MiningConsent, RentalCleanupProof,
    RentalMiningCoordinator, StopProof,
};

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RuntimeOrder {
    StartApprovedMiner,
    StopMinerForRental,
    PrepareRentalWorkspace,
    StartRentalWorkspace,
    DestroyRentalWorkspace,
    Noop,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeDecision {
    pub sequence: u64,
    pub order: RuntimeOrder,
    pub reservation_id: Option<String>,
    pub consent: MiningConsent,
    pub reason: &'static str,
}

#[derive(Clone, Debug, Default)]
pub struct MiningRuntimeController {
    coordinator: RentalMiningCoordinator,
    sequence: u64,
    last_emitted: Option<RuntimeOrder>,
}

impl MiningRuntimeController {
    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    fn from_coordinator(coordinator: RentalMiningCoordinator) -> Self {
        Self {
            coordinator,
            sequence: 0,
            last_emitted: None,
        }
    }

    /// Builds a controller whose starting state reflects what is actually running on
    /// the machine right now, instead of trusting the in-memory default of `Idle`. See
    /// `startup_reconciliation` for why: a crash mid-mining or mid-rental leaves no
    /// memory of it, and a real orphaned miner or rental container can still be alive.
    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn reconciled_at_startup() -> Self {
        use crate::miner_paths;
        use crate::startup_reconciliation::{
            approved_binary_paths, reconcile, RealSystemInspector,
        };

        // Not knowing where our own approved binaries live is itself an inspection
        // failure: without it we could not tell a real orphaned miner apart from an
        // unrelated process, so we cannot claim a Clean boot either.
        let Ok(approved_root) = miner_paths::approved_miner_root() else {
            let mut coordinator = RentalMiningCoordinator::default();
            coordinator.quarantine_from_reconciliation("reconciliation_approved_root_unavailable");
            return Self::from_coordinator(coordinator);
        };
        let approved_binaries = approved_binary_paths(&approved_root);
        let inspector = RealSystemInspector;
        let (coordinator, _outcome) = reconcile(&inspector, &approved_binaries);
        Self::from_coordinator(coordinator)
    }

    /// True when mining was locked because of what was found, or could not be checked, when the
    /// application opened: worth looking again before telling the owner to restart it.
    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn locked_at_startup(&self) -> bool {
        let snapshot = self.coordinator.snapshot();
        snapshot.state == CoordinatedGpuState::Quarantined
            && snapshot
                .last_error
                .is_some_and(|error| error.starts_with("reconciliation_"))
    }

    pub fn set_owner_consent(
        &mut self,
        consent: MiningConsent,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.set_owner_consent(consent)?;
        Ok(self.reconcile("owner_consent_changed"))
    }

    pub fn set_auto_resume_after_rental(
        &mut self,
        enabled: bool,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.set_auto_resume_after_rental(enabled)?;
        Ok(self.reconcile("auto_resume_policy_changed"))
    }

    pub fn request_idle_mining_start(&mut self) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.request_idle_mining_start()?;
        Ok(self.reconcile("manual_mining_start_requested"))
    }

    pub fn reservation_confirmed(
        &mut self,
        reservation_id: String,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.reservation_requested(reservation_id)?;
        Ok(self.reconcile("reservation_confirmed"))
    }

    pub fn mining_started(&mut self) -> Result<RuntimeDecision, &'static str> {
        let snapshot = self.coordinator.snapshot();
        if snapshot.state == CoordinatedGpuState::Idle && snapshot.should_start_mining {
            self.coordinator.request_idle_mining_start()?;
        }
        self.coordinator.confirm_mining_started()?;
        Ok(self.reconcile("mining_started"))
    }

    pub fn mining_stopped(&mut self, proof: StopProof) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.confirm_mining_stopped(proof)?;
        Ok(self.reconcile("mining_stopped_and_verified"))
    }

    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn owner_mining_stopped(
        &mut self,
        process_exited: bool,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator
            .confirm_owner_mining_stopped(process_exited)?;
        Ok(self.reconcile("owner_mining_stopped_and_verified"))
    }

    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn recover_after_miner_exit(&mut self) {
        self.coordinator.recover_after_miner_exit();
        // The stopped miner's order must not hide the new one.
        self.last_emitted = None;
    }

    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn unexpected_miner_exit(&mut self) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.record_unexpected_miner_exit()?;
        Ok(self.reconcile("unexpected_miner_exit_quarantined"))
    }

    pub fn rental_ready(
        &mut self,
        exclusive_gpu_access: bool,
        isolation_verified: bool,
        temporary_credentials_issued: bool,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.confirm_rental_ready(
            exclusive_gpu_access,
            isolation_verified,
            temporary_credentials_issued,
        )?;
        Ok(self.reconcile("rental_ready_verified"))
    }

    pub fn rental_started(&mut self) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.start_rental()?;
        Ok(self.reconcile("rental_started"))
    }

    pub fn rental_finished(&mut self) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.finish_rental()?;
        Ok(self.reconcile("rental_finished"))
    }

    pub fn rental_cleanup_verified(
        &mut self,
        proof: RentalCleanupProof,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.confirm_rental_cleanup(proof)?;
        Ok(self.reconcile("rental_cleanup_verified"))
    }

    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn emergency_stop(
        &mut self,
        all_workloads_stopped: bool,
    ) -> Result<RuntimeDecision, &'static str> {
        self.coordinator.emergency_stop(all_workloads_stopped)?;
        Ok(self.reconcile("emergency_stop_verified"))
    }

    #[cfg_attr(not(feature = "desktop-runtime"), allow(dead_code))]
    pub fn release_emergency_stop(&mut self) -> Result<(), &'static str> {
        self.coordinator.release_emergency_stop()?;
        // The stopped miner's order must not hide the next one.
        self.last_emitted = None;
        Ok(())
    }

    pub fn snapshot(&self) -> CoordinatorSnapshot {
        self.coordinator.snapshot()
    }

    pub fn reconcile(&mut self, reason: &'static str) -> RuntimeDecision {
        let snapshot = self.coordinator.snapshot();
        let order = if snapshot.should_stop_mining {
            RuntimeOrder::StopMinerForRental
        } else if snapshot.rental_may_start {
            RuntimeOrder::StartRentalWorkspace
        } else if snapshot.should_start_mining {
            RuntimeOrder::StartApprovedMiner
        } else {
            match snapshot.state {
                CoordinatedGpuState::VerifyingRentalReadiness => {
                    RuntimeOrder::PrepareRentalWorkspace
                }
                CoordinatedGpuState::CleaningRental => RuntimeOrder::DestroyRentalWorkspace,
                _ => RuntimeOrder::Noop,
            }
        };

        // Only real side-effecting orders participate in duplicate suppression.
        // A Noop is an observation, not an emitted process command, and must not
        // overwrite the last command or suppress a later legitimate transition.
        let order = if order != RuntimeOrder::Noop && self.last_emitted.as_ref() != Some(&order) {
            self.last_emitted = Some(order.clone());
            order
        } else {
            RuntimeOrder::Noop
        };

        self.sequence = self.sequence.saturating_add(1);
        RuntimeDecision {
            sequence: self.sequence,
            order,
            reservation_id: snapshot.reservation_id,
            consent: snapshot.consent,
            reason,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_lifted_emergency_stop_starts_nothing_but_lets_the_owner_mine_again() {
        let mut runtime =
            MiningRuntimeController::from_coordinator(RentalMiningCoordinator::default());
        runtime.set_owner_consent(MiningConsent::OwnerPool).unwrap();
        assert_eq!(
            runtime.request_idle_mining_start().unwrap().order,
            RuntimeOrder::StartApprovedMiner
        );
        runtime.mining_started().unwrap();
        assert!(runtime.release_emergency_stop().is_err());

        runtime.emergency_stop(true).unwrap();
        runtime.set_owner_consent(MiningConsent::OwnerPool).unwrap();
        assert!(runtime.request_idle_mining_start().is_err());

        runtime.release_emergency_stop().unwrap();
        assert_eq!(runtime.snapshot().consent, MiningConsent::Disabled);
        assert_eq!(runtime.reconcile("check").order, RuntimeOrder::Noop);
        runtime.set_owner_consent(MiningConsent::OwnerPool).unwrap();
        assert_eq!(
            runtime.request_idle_mining_start().unwrap().order,
            RuntimeOrder::StartApprovedMiner
        );
    }

    #[test]
    fn an_emergency_stop_that_failed_cannot_be_lifted() {
        let mut runtime =
            MiningRuntimeController::from_coordinator(RentalMiningCoordinator::default());
        assert!(runtime.emergency_stop(false).is_err());
        assert!(runtime.release_emergency_stop().is_err());
    }
}
