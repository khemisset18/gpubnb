#[path = "../src/approved_miner_manifest.rs"]
mod approved_miner_manifest;
#[path = "../src/miner_paths.rs"]
mod miner_paths;
#[path = "../src/miner_process.rs"]
#[allow(dead_code)]
mod miner_process;
#[path = "../src/mining_catalog.rs"]
mod mining_catalog;
#[path = "../src/mining_configuration.rs"]
#[allow(dead_code)]
mod mining_configuration;
#[path = "../src/mining_fee_policy.rs"]
mod mining_fee_policy;
#[path = "../src/mining_runtime_controller.rs"]
mod mining_runtime_controller;
#[path = "../src/mining_supervisor.rs"]
mod mining_supervisor;
#[path = "../src/rental_mining_coordinator.rs"]
mod rental_mining_coordinator;
#[path = "../src/startup_reconciliation.rs"]
mod startup_reconciliation;
use mining_catalog::secure_launcher;

use mining_catalog::{approved_for_vendor, GpuVendor};
use mining_fee_policy::{calculate_reward_split, MiningFeeMode};
use mining_supervisor::{ApprovedMiningConfig, MiningSupervisor};
use rental_mining_coordinator::{CoordinatedGpuState, MiningConsent, RentalMiningCoordinator};

fn approved_config() -> ApprovedMiningConfig {
    ApprovedMiningConfig {
        asset_id: "ravencoin".into(),
        miner_id: "gpubnb-approved-miner".into(),
        miner_version: "0.1.0".into(),
        wallet_address: "RExamplePublicAddressOnly123".into(),
        worker_name: "host-gpu-0".into(),
        gpu_id: "gpu-0".into(),
        maximum_temperature_c: 80,
        maximum_power_watts: 350,
    }
}

#[test]
fn managed_pool_takes_no_gpubnb_commission_and_owner_receives_all() {
    let split = calculate_reward_split(1_000_000, MiningFeeMode::ManagedGpuBnbPool);
    assert_eq!(split.platform_atomic_units, 0);
    assert_eq!(split.owner_atomic_units, 1_000_000);
    assert_eq!(
        split.owner_atomic_units + split.platform_atomic_units,
        1_000_000
    );
}

#[test]
fn custom_pool_has_zero_gpubnb_fee() {
    let split = calculate_reward_split(1_000_000, MiningFeeMode::ExternalPool);
    assert_eq!(split.platform_atomic_units, 0);
    assert_eq!(split.owner_atomic_units, 1_000_000);
}

#[test]
fn rental_always_preempts_mining_and_failed_stop_quarantines_gpu() {
    let mut supervisor = MiningSupervisor::default();
    supervisor
        .record_verified_start(&approved_config(), true, false, true, true, true)
        .unwrap();
    assert_eq!(
        supervisor.stop_for_rental(false),
        Err("miner_process_still_running")
    );
    assert!(!supervisor.is_gpu_released());
}

#[test]
fn emergency_stop_is_fail_closed_until_all_workloads_are_confirmed_stopped() {
    let mut coordinator = RentalMiningCoordinator::default();
    coordinator
        .set_owner_consent(MiningConsent::OwnerPool)
        .unwrap();
    coordinator.request_idle_mining_start().unwrap();
    coordinator.confirm_mining_started().unwrap();

    assert_eq!(
        coordinator.emergency_stop(false),
        Err("emergency_stop_failed")
    );
    assert_eq!(
        coordinator.snapshot().state,
        CoordinatedGpuState::Quarantined
    );

    let mut recovered = RentalMiningCoordinator::default();
    recovered
        .set_owner_consent(MiningConsent::OwnerPool)
        .unwrap();
    recovered.request_idle_mining_start().unwrap();
    recovered.confirm_mining_started().unwrap();
    recovered.emergency_stop(true).unwrap();
    assert_eq!(
        recovered.snapshot().state,
        CoordinatedGpuState::EmergencyStopped
    );
    assert!(!recovered.snapshot().should_start_mining);
    assert!(!recovered.snapshot().rental_may_start);
}

#[test]
fn catalog_rejects_unpinned_or_disabled_profiles() {
    assert!(approved_for_vendor("lolminer_etchash", GpuVendor::Nvidia));
    assert!(approved_for_vendor("lolminer_etchash", GpuVendor::Amd));
    assert!(!approved_for_vendor("trex_rvn_kawpow", GpuVendor::Nvidia));
    assert!(!approved_for_vendor("trex_rvn_kawpow", GpuVendor::Amd));
    assert!(!approved_for_vendor(
        "lolminer_beam_beamhashiii",
        GpuVendor::Nvidia
    ));
}
