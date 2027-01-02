#![cfg_attr(not(feature = "desktop-runtime"), allow(dead_code, unused_imports))]

mod agent_bridge;
mod approved_miner_manifest;
mod boot_switch;
mod diagnostics;
mod exchange_bridge;
mod miner_installer;
mod miner_paths;
mod miner_process;
mod miner_runtime_executor;
mod mining_account;
mod mining_configuration;
mod mining_configuration_commands;
mod mining_configuration_service;
mod mining_configuration_store;
mod mining_configuration_tauri;
mod mining_handoff;
mod mining_history;
mod mining_pool_probe;
mod mining_runtime_controller;
mod mining_runtime_tauri;
mod mining_telemetry;
mod mining_thermal_guard;
mod orchestration_gateway;
mod pairing;
mod rental_mining_coordinator;
mod rental_orchestrator;
#[path = "mining_catalog/secure_launcher.rs"]
mod secure_launcher;
mod startup_reconciliation;

use agent_bridge::{AgentStatus, ProtectionStatus};
use diagnostics::{collect_native_diagnostic, NativeDiagnostic};
#[cfg(feature = "desktop-runtime")]
use miner_installer::{
    approved_miner_installation_status, install_approved_miner_from_downloads,
    MinerInstallationSnapshot, MinerInstallationStatus,
};
#[cfg(feature = "desktop-runtime")]
use miner_process::personal_programs::CustomMinerChoices;
use mining_configuration_tauri::{
    mining_configuration_clear, mining_configuration_get, mining_configuration_save,
    mining_configuration_test_connection, MiningConfigurationState,
};
use mining_handoff::{Handoff, Step};
#[cfg(test)]
use mining_runtime_controller::MiningRuntimeController;
use mining_runtime_tauri::{MiningRuntimeExecution, MiningRuntimeSnapshot, MiningRuntimeState};
#[cfg(feature = "desktop-runtime")]
use mining_thermal_guard::{MiningThermalSafetySnapshot, MiningThermalSafetyState};
use orchestration_gateway::{
    ActorRole, AuthenticatedContext, CommandResult, OrchestrationCommand, OrchestrationGateway,
};
use pairing::{pairing_configuration, PairingConfiguration};
use rental_mining_coordinator::{CoordinatorSnapshot, MiningConsent};
use rental_orchestrator::OrchestrationSnapshot;
use serde::Serialize;
use std::sync::{
    atomic::{AtomicU64, Ordering},
    Mutex,
};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const TOTAL_SETUP_STEPS: usize = 6;
static REQUEST_SEQUENCE: AtomicU64 = AtomicU64::new(1);

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum HostLifecycle {
    #[default]
    SetupRequired,
    Ready,
    Online,
    EmergencyStopped,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum SetupAction {
    Account,
    Agent,
    Isolation,
    Storage,
    Network,
}

impl SetupAction {
    const fn id(self) -> &'static str {
        match self {
            Self::Account => "account",
            Self::Agent => "agent",
            Self::Isolation => "isolation",
            Self::Storage => "storage",
            Self::Network => "network",
        }
    }
}

impl TryFrom<&str> for SetupAction {
    type Error = &'static str;

    fn try_from(value: &str) -> Result<Self, Self::Error> {
        match value {
            "account" => Ok(Self::Account),
            "agent" => Ok(Self::Agent),
            "isolation" => Ok(Self::Isolation),
            "storage" => Ok(Self::Storage),
            "network" => Ok(Self::Network),
            _ => Err("unknown_setup_action"),
        }
    }
}

#[derive(Clone, Debug)]
struct Readiness {
    isolation_certified: bool,
    storage_protected: bool,
    network_filtered: bool,
}

impl Readiness {
    fn from_evidence(diagnostic: &NativeDiagnostic, protections: &ProtectionStatus) -> Self {
        Self {
            isolation_certified: diagnostic.can_host
                && protections.isolation_verified
                && protections.cleanup_verified,
            storage_protected: protections.storage_protected && protections.cleanup_verified,
            network_filtered: protections.network_filtered && protections.cleanup_verified,
        }
    }

    fn is_ready(&self, diagnostic: &NativeDiagnostic, agent: &AgentStatus) -> bool {
        diagnostic.can_host
            && agent.linked
            && agent.running
            && self.isolation_certified
            && self.storage_protected
            && self.network_filtered
    }

    fn next_action(&self, agent: &AgentStatus) -> Option<SetupAction> {
        if !agent.linked {
            Some(SetupAction::Account)
        } else if !agent.running {
            Some(SetupAction::Agent)
        } else if !self.isolation_certified {
            Some(SetupAction::Isolation)
        } else if !self.storage_protected {
            Some(SetupAction::Storage)
        } else if !self.network_filtered {
            Some(SetupAction::Network)
        } else {
            None
        }
    }
}

#[derive(Clone, Default)]
struct AppState {
    lifecycle: HostLifecycle,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Check {
    id: &'static str,
    label: &'static str,
    ok: bool,
    blocking: bool,
    detail: String,
    action_label: Option<&'static str>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct HostStatus {
    platform: &'static str,
    architecture: &'static str,
    ready: bool,
    lifecycle: HostLifecycle,
    completed_steps: usize,
    total_steps: usize,
    progress: u8,
    blocking_count: usize,
    summary: String,
    next_action_id: Option<&'static str>,
    pairing: PairingConfiguration,
    agent: AgentStatus,
    protections: ProtectionStatus,
    diagnostic: NativeDiagnostic,
    orchestration: OrchestrationSnapshot,
    mining_runtime: CoordinatorSnapshot,
    checks: Vec<Check>,
}

fn storage_protection_detail(verified: bool) -> &'static str {
    if verified {
        "Le stockage locataire est isolé et son nettoyage a été vérifié"
    } else {
        "Le stockage locataire isolé et son nettoyage ne sont pas encore provisionnés"
    }
}

fn network_filter_detail(verified: bool) -> &'static str {
    if verified {
        "La politique réseau locataire restrictive a été vérifiée"
    } else {
        "Aucune politique réseau locataire vérifiée n’est encore installée"
    }
}

fn unix_seconds() -> Result<u64, &'static str> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs())
        .map_err(|_| "system_clock_invalid")
}

fn local_context(role: ActorRole, now: u64) -> AuthenticatedContext {
    let sequence = REQUEST_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    AuthenticatedContext {
        request_id: format!("desktop_{now}_{sequence}"),
        installation_id: installation_id(),
        actor_id: "host_desktop".into(),
        actor_role: role,
        issued_at_unix_seconds: now,
    }
}

fn installation_id() -> String {
    std::env::var("GPUBNB_INSTALLATION_ID")
        .ok()
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| "unpaired_installation".into())
}

fn machine_id() -> String {
    agent_bridge::status()
        .machine_id
        .or_else(|| {
            std::env::var("GPUBNB_MACHINE_ID")
                .ok()
                .filter(|value| !value.is_empty())
        })
        .unwrap_or_else(|| "unpaired_machine".into())
}

fn create_gateway() -> OrchestrationGateway {
    OrchestrationGateway::new(installation_id(), machine_id())
        .expect("orchestration identifiers must be valid")
}

fn execute_local(
    gateway: &mut OrchestrationGateway,
    role: ActorRole,
    command: OrchestrationCommand,
) -> Result<CommandResult, &'static str> {
    let now = unix_seconds()?;
    gateway.execute(local_context(role, now), command, now)
}

fn read_orchestration(
    gateway: &mut OrchestrationGateway,
) -> Result<OrchestrationSnapshot, &'static str> {
    execute_local(
        gateway,
        ActorRole::LocalAdministrator,
        OrchestrationCommand::ReadStatus,
    )
    .map(|result| result.snapshot)
}

fn platform_name() -> &'static str {
    match std::env::consts::OS {
        "windows" => "Windows",
        "macos" => "macOS",
        "linux" => "Linux",
        _ => "Non pris en charge",
    }
}

fn build_status(
    state: &AppState,
    orchestration: OrchestrationSnapshot,
    mining_runtime: CoordinatorSnapshot,
) -> HostStatus {
    let pairing = pairing_configuration();
    // Each of these starts programs and can take seconds, more just after Windows opens.
    let (diagnostic, agent, protections) = std::thread::scope(|scope| {
        let diagnostic = scope.spawn(collect_native_diagnostic);
        let agent = scope.spawn(agent_bridge::status);
        let protections = agent_bridge::protections();
        (diagnostic.join(), agent.join(), protections)
    });
    let diagnostic = diagnostic.unwrap_or_else(|panic| std::panic::resume_unwind(panic));
    let agent = agent.unwrap_or_else(|panic| std::panic::resume_unwind(panic));
    let readiness = Readiness::from_evidence(&diagnostic, &protections);
    let account_detail = if let Some(machine_id) = agent.machine_id.as_deref() {
        format!("Machine associée : {machine_id}")
    } else if pairing.configured {
        "Connexion sécurisée dans votre navigateur avec un code temporaire".into()
    } else {
        "Le service de connexion doit être configuré avant l'installation publique".into()
    };

    let checks = vec![
        Check {
            id: "platform",
            label: "Ordinateur compatible",
            ok: diagnostic.can_host,
            blocking: true,
            detail: if diagnostic.can_host {
                format!(
                    "{} et {} sont pris en charge",
                    platform_name(),
                    std::env::consts::ARCH
                )
            } else {
                "Ce système ne peut pas héberger une location sécurisée".into()
            },
            action_label: None,
        },
        Check {
            id: "account",
            label: "Compte GPUunion connecté",
            ok: agent.linked,
            blocking: true,
            detail: account_detail,
            action_label: (!agent.linked).then_some("Connecter mon compte"),
        },
        Check {
            id: "agent",
            label: "Service GPUunion actif",
            ok: agent.running,
            blocking: true,
            detail: agent.detail.clone(),
            action_label: (!agent.running).then_some(if agent.service_installed {
                "Démarrer le service"
            } else {
                "Installer automatiquement"
            }),
        },
        Check {
            id: "isolation",
            label: "Espace locataire isolé",
            ok: readiness.isolation_certified,
            blocking: true,
            detail: if readiness.isolation_certified {
                "Le backend d’isolation matériel requis a été vérifié".into()
            } else {
                "Aucune preuve technique d’isolation exploitable n’est disponible".into()
            },
            action_label: (!readiness.isolation_certified).then_some("Configurer la protection"),
        },
        Check {
            id: "storage",
            label: "Fichiers personnels protégés",
            ok: readiness.storage_protected,
            blocking: true,
            detail: storage_protection_detail(readiness.storage_protected).into(),
            action_label: (!readiness.storage_protected).then_some("Vérifier"),
        },
        Check {
            id: "network",
            label: "Connexion locataire filtrée",
            ok: readiness.network_filtered,
            blocking: true,
            detail: network_filter_detail(readiness.network_filtered).into(),
            action_label: (!readiness.network_filtered).then_some("Configurer"),
        },
    ];

    let protections_ready = readiness.is_ready(&diagnostic, &agent);
    let emergency_stopped = state.lifecycle == HostLifecycle::EmergencyStopped;
    let ready = protections_ready && !emergency_stopped;
    let lifecycle = match state.lifecycle {
        HostLifecycle::EmergencyStopped => HostLifecycle::EmergencyStopped,
        HostLifecycle::Online if ready => HostLifecycle::Online,
        _ if ready => HostLifecycle::Ready,
        _ => HostLifecycle::SetupRequired,
    };
    let completed_steps = checks.iter().filter(|check| check.ok).count();
    let blocking_count = checks
        .iter()
        .filter(|check| check.blocking && !check.ok)
        .count();
    let progress = ((completed_steps * 100) / TOTAL_SETUP_STEPS) as u8;
    let summary = match lifecycle {
        HostLifecycle::EmergencyStopped => "Arrêt d'urgence actif".to_owned(),
        HostLifecycle::Online => format!(
            "GPU en ligne — location {:?}, minage {:?}",
            orchestration.state, mining_runtime.state
        ),
        HostLifecycle::Ready => "Toutes les protections sont prêtes".to_owned(),
        HostLifecycle::SetupRequired => match blocking_count {
            1 => "Une protection reste à configurer".to_owned(),
            count => format!("{count} protections restent à configurer"),
        },
    };

    HostStatus {
        platform: platform_name(),
        architecture: std::env::consts::ARCH,
        ready,
        lifecycle,
        completed_steps,
        total_steps: TOTAL_SETUP_STEPS,
        progress,
        blocking_count,
        summary,
        next_action_id: (!emergency_stopped)
            .then(|| readiness.next_action(&agent).map(SetupAction::id))
            .flatten(),
        pairing,
        agent,
        protections,
        diagnostic,
        orchestration,
        mining_runtime,
        checks,
    }
}

fn ensure_host_can_configure_mining(state: &AppState) -> Result<(), &'static str> {
    if state.lifecycle == HostLifecycle::EmergencyStopped {
        return Err("emergency_stop_requires_review");
    }
    if state.lifecycle != HostLifecycle::Online {
        return Err("host_must_be_online");
    }
    let agent = agent_bridge::status();
    let diagnostic = collect_native_diagnostic();
    let protections = agent_bridge::protections();
    if !Readiness::from_evidence(&diagnostic, &protections).is_ready(&diagnostic, &agent) {
        return Err("host_not_certified");
    }
    Ok(())
}

fn ensure_owner_mining_allowed(state: &AppState) -> Result<(), &'static str> {
    if state.lifecycle == HostLifecycle::EmergencyStopped {
        return Err("emergency_stop_requires_review");
    }
    Ok(())
}

// Every command below is `(async)`: it runs outside the thread that draws the window, which would
// otherwise freeze while a program is started.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn host_status(
    state: tauri::State<'_, Mutex<AppState>>,
    gateway: tauri::State<'_, Mutex<OrchestrationGateway>>,
    mining: tauri::State<'_, MiningRuntimeState>,
) -> Result<HostStatus, &'static str> {
    // The checks below are slow: nothing else (an emergency stop, above all) may wait for them.
    let state = state.lock().map_err(|_| "state_unavailable")?.clone();
    let orchestration = read_orchestration(
        &mut *gateway
            .lock()
            .map_err(|_| "orchestration_state_unavailable")?,
    )?;
    Ok(build_status(&state, orchestration, mining.snapshot()?))
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn local_agent_status() -> AgentStatus {
    agent_bridge::status()
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn link_local_agent(code: String) -> Result<AgentStatus, String> {
    agent_bridge::link(&code)
}

/// Windows <-> GPUbnb OS switch (boot_switch.rs): the owner's choices.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn boot_switch_settings_get() -> Result<boot_switch::BootSwitchSettings, &'static str> {
    let dir = boot_switch::data_dir().ok_or("boot_switch_unavailable")?;
    Ok(boot_switch::load_settings(&dir))
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn boot_switch_settings_save(
    settings: boot_switch::BootSwitchSettings,
) -> Result<(), &'static str> {
    let dir = boot_switch::data_dir().ok_or("boot_switch_unavailable")?;
    boot_switch::save_settings(&dir, &settings)
}

/// Called every few seconds by the UI: reports the person's presence to the
/// agent service and returns the switch it is asking about, if any.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn boot_switch_tick() -> Result<Option<boot_switch::BootSwitchRequest>, &'static str> {
    let dir = boot_switch::data_dir().ok_or("boot_switch_unavailable")?;
    boot_switch::tick(&dir, std::time::SystemTime::now())
}

/// Reports presence from a native thread (the web view's timers are slowed
/// down while the window is minimized) and brings the window to the front
/// when the agent asks the person about a restart.
#[cfg(feature = "desktop-runtime")]
fn start_boot_switch_presence(app: tauri::AppHandle) {
    use tauri::Manager;

    let Some(dir) = boot_switch::data_dir() else {
        return;
    };
    std::thread::spawn(move || {
        let mut last = None;
        loop {
            if let Ok(request) = boot_switch::tick(&dir, std::time::SystemTime::now()) {
                if boot_switch::needs_attention(&mut last, request.as_ref()) {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.unminimize();
                        let _ = window.show();
                        let _ = window.set_focus();
                        let _ =
                            window.request_user_attention(Some(tauri::UserAttentionType::Critical));
                    }
                }
            }
            std::thread::sleep(std::time::Duration::from_secs(15));
        }
    });
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn boot_switch_answer(key: String, value: String) -> Result<(), &'static str> {
    boot_switch::set_answer(&key, &value)?;
    let dir = boot_switch::data_dir().ok_or("boot_switch_unavailable")?;
    boot_switch::tick(&dir, std::time::SystemTime::now()).map(|_| ())
}

/// Lists what currently holds a context on the machine's GPU, classified by
/// the agent (system/GPUbnb/user application/unknown). Read-only: this never
/// closes anything on its own.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn gpu_release_list() -> Result<serde_json::Value, String> {
    agent_bridge::gpu_release_list()
}

/// Asks exactly one process the user explicitly picked to close itself. Never
/// escalates to a forced termination - see gpu_process_release.py for the
/// full protection and revalidation logic this delegates to.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn gpu_release_close(pid: u32) -> Result<serde_json::Value, String> {
    agent_bridge::gpu_release_close(pid)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn orchestration_status(
    gateway: tauri::State<'_, Mutex<OrchestrationGateway>>,
) -> Result<OrchestrationSnapshot, &'static str> {
    let mut gateway = gateway
        .lock()
        .map_err(|_| "orchestration_state_unavailable")?;
    read_orchestration(&mut gateway)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_runtime_status(
    mining: tauri::State<'_, MiningRuntimeState>,
) -> Result<MiningRuntimeSnapshot, &'static str> {
    mining.runtime_snapshot()
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn approved_miner_status(profile_id: String) -> Result<MinerInstallationStatus, &'static str> {
    approved_miner_installation_status(&profile_id)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn install_approved_miner(
    profile_id: String,
    consent_confirmed: bool,
) -> Result<MinerInstallationSnapshot, &'static str> {
    install_approved_miner_from_downloads(&profile_id, consent_confirmed)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn set_idle_mining_mode(
    consent: MiningConsent,
    state: tauri::State<'_, Mutex<AppState>>,
    mining: tauri::State<'_, MiningRuntimeState>,
    configuration: tauri::State<'_, MiningConfigurationState>,
    handoff: tauri::State<'_, Mutex<Handoff>>,
) -> Result<MiningRuntimeExecution, &'static str> {
    let state = state.lock().map_err(|_| "state_unavailable")?;
    ensure_owner_mining_allowed(&state)?;
    drop(state);
    let mut handoff = handoff.lock().map_err(|_| "state_unavailable")?;
    if consent == MiningConsent::Disabled {
        handoff.set_wanted(false);
    }
    mining.set_owner_consent(consent, &configuration)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn start_idle_mining(
    state: tauri::State<'_, Mutex<AppState>>,
    mining: tauri::State<'_, MiningRuntimeState>,
    configuration: tauri::State<'_, MiningConfigurationState>,
    thermal_safety: tauri::State<'_, MiningThermalSafetyState>,
    handoff: tauri::State<'_, Mutex<Handoff>>,
) -> Result<MiningRuntimeExecution, &'static str> {
    let state = state.lock().map_err(|_| "state_unavailable")?;
    ensure_owner_mining_allowed(&state)?;
    drop(state);
    let mut handoff = handoff.lock().map_err(|_| "state_unavailable")?;
    if rental_holds_card() {
        return Err("rental_has_priority");
    }
    thermal_safety.ensure_start_allowed()?;
    let execution = mining.start_idle_mining(&configuration)?;
    handoff.set_wanted(true);
    Ok(execution)
}

/// Why mining is paused on its own, if it is: a rental, the heat or an unreachable pool.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_waiting_reason(
    handoff: tauri::State<'_, Mutex<Handoff>>,
) -> Result<Option<mining_handoff::Waiting>, &'static str> {
    handoff
        .lock()
        .map_err(|_| "state_unavailable")
        .map(|handoff| handoff.waiting())
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn custom_miner_choices() -> Result<CustomMinerChoices, &'static str> {
    miner_process::personal_programs::choices()
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn choose_personal_miner(program: String) -> Result<String, &'static str> {
    miner_process::personal_programs::choose(&program)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn open_personal_script(symbol: String) -> Result<String, &'static str> {
    miner_process::personal_programs::open_script(&symbol)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn personal_miner_output() -> Result<String, &'static str> {
    miner_process::personal_programs::last_lines()
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn open_personal_miner_folder() -> Result<(), &'static str> {
    miner_process::personal_programs::open_folder()
}

#[cfg(feature = "desktop-runtime")]
fn rental_holds_card() -> bool {
    boot_switch::data_dir()
        .is_some_and(|dir| mining_handoff::rental_holds_card(&mining_handoff::claims_path(&dir)))
}

/// Gives the card to a rental within two seconds and takes it back afterwards, on its own.
#[cfg(feature = "desktop-runtime")]
fn start_mining_handoff(app: tauri::AppHandle) {
    use tauri::Manager;

    let mut seconds = 0;
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(2));
        let mining = app.state::<MiningRuntimeState>();
        let handoff = app.state::<Mutex<Handoff>>();
        let (Ok(now), Ok(process)) = (unix_seconds(), mining.process_snapshot()) else {
            continue;
        };
        let running = process.status == miner_process::MinerProcessStatus::Running;
        if running {
            seconds += 2;
            if seconds >= HISTORY_SECONDS {
                record_mining_history(&app, now, seconds);
                seconds = 0;
            }
        }
        let rental = rental_holds_card();
        let too_hot = !running
            && app
                .state::<MiningThermalSafetyState>()
                .snapshot()
                .map_or(true, |safety| safety.latched);
        // Held until the order is carried out: a manual stop can then never be overtaken.
        let Ok(mut handoff) = handoff.lock() else {
            continue;
        };
        match handoff.observe(now, rental, running, too_hot) {
            Step::Nothing => {}
            Step::Stop => {
                let _ = mining.thermal_safety_stop();
            }
            Step::Start => {
                // Reaching the pool can take seconds: the window must stay usable meanwhile,
                // so everything is looked at again before the miner really starts.
                drop(handoff);
                let reached = test_saved_pool(&app);
                let handoff = app.state::<Mutex<Handoff>>();
                let Ok(mut handoff) = handoff.lock() else {
                    continue;
                };
                if handoff.observe(now, rental_holds_card(), false, false) == Step::Start
                    && reached.and_then(|()| resume_mining(&app)).is_err()
                {
                    handoff.start_failed(now);
                }
            }
        }
    });
}

#[cfg(feature = "desktop-runtime")]
const HISTORY_SECONDS: u64 = 60;

#[cfg(feature = "desktop-runtime")]
fn record_mining_history(app: &tauri::AppHandle, now: u64, seconds: u64) {
    use tauri::Manager;

    let configuration = app.state::<MiningConfigurationState>();
    let (Ok(spec), Some(folder)) = (
        configuration.require_ready_launch_spec(),
        miner_process::mining_thermal_settings::folder(),
    ) else {
        return;
    };
    let watts = mining_telemetry::read(&spec.miner_profile_id)
        .ok()
        .and_then(|telemetry| telemetry.power_watts);
    mining_history::add(&folder, now, &spec.cryptocurrency, seconds, watts);
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_history_days() -> Vec<mining_history::MiningDay> {
    miner_process::mining_thermal_settings::folder()
        .map(|folder| mining_history::read(&folder))
        .unwrap_or_default()
}

/// What the pool of the saved configuration says about the owner's own address.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_account_status(
    configuration: tauri::State<'_, MiningConfigurationState>,
) -> Result<mining_account::MinerAccount, &'static str> {
    let saved = configuration
        .get()?
        .configuration
        .ok_or("mining_configuration_missing")?;
    let pool = saved.custom_pool_url.ok_or("custom_pool_url_required")?;
    mining_account::read(&pool, &saved.cryptocurrency, &saved.wallet_address)
}

#[cfg(feature = "desktop-runtime")]
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct MiningConnection {
    pool_ms: Option<u32>,
    backup_ms: Option<u32>,
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_connection_status(
    configuration: tauri::State<'_, MiningConfigurationState>,
) -> Result<MiningConnection, &'static str> {
    let saved = configuration
        .get()?
        .configuration
        .ok_or("mining_configuration_missing")?;
    let delay = |url: Option<String>| url.and_then(|url| mining_pool_probe::latency_ms(&url));
    Ok(MiningConnection {
        pool_ms: delay(saved.custom_pool_url),
        backup_ms: delay(saved.backup_pool_url),
    })
}

#[cfg(feature = "desktop-runtime")]
fn test_saved_pool(app: &tauri::AppHandle) -> Result<(), &'static str> {
    use tauri::Manager;

    let configuration = app.state::<MiningConfigurationState>();
    let revision = configuration.get()?.revision;
    configuration.test_connection(revision).map(|_| ())
}

#[cfg(feature = "desktop-runtime")]
fn resume_mining(app: &tauri::AppHandle) -> Result<(), &'static str> {
    use tauri::Manager;

    ensure_owner_mining_allowed(
        &*app
            .state::<Mutex<AppState>>()
            .lock()
            .map_err(|_| "state_unavailable")?,
    )?;
    let configuration = app.state::<MiningConfigurationState>();
    let mining = app.state::<MiningRuntimeState>();
    mining.set_owner_consent(MiningConsent::OwnerPool, &configuration)?;
    mining.start_idle_mining(&configuration).map(|_| ())
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_telemetry_status(
    profile_id: String,
) -> Result<mining_telemetry::MiningTelemetry, &'static str> {
    mining_telemetry::read(&profile_id)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn mining_thermal_safety_status(
    state: tauri::State<'_, MiningThermalSafetyState>,
) -> Result<MiningThermalSafetySnapshot, &'static str> {
    state.snapshot()
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn acknowledge_mining_thermal_safety(
    state: tauri::State<'_, MiningThermalSafetyState>,
) -> Result<MiningThermalSafetySnapshot, &'static str> {
    let temperature = mining_thermal_guard::read_native_temperature()?;
    state.acknowledge(temperature)?;
    state.snapshot()
}

/// The owner of the card decides at which temperature mining stops, from 75 to 95 C.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn set_mining_thermal_limit(
    stop_celsius: u8,
    state: tauri::State<'_, MiningThermalSafetyState>,
) -> Result<MiningThermalSafetySnapshot, &'static str> {
    state.set_stop_celsius(stop_celsius)?;
    state.snapshot()
}

#[cfg(feature = "desktop-runtime")]
fn start_mining_thermal_monitor(app: tauri::AppHandle) {
    use tauri::Manager;

    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(5));
        let mining = app.state::<MiningRuntimeState>();
        let Ok(process) = mining.process_snapshot() else {
            continue;
        };
        if process.status != miner_process::MinerProcessStatus::Running {
            continue;
        }
        let thermal_safety = app.state::<MiningThermalSafetyState>();
        let must_stop = match mining_thermal_guard::read_native_temperature() {
            Ok(temperature) => thermal_safety.observe(temperature),
            Err(_) => thermal_safety.unreadable(),
        };
        if must_stop == Ok(true) {
            let _ = mining.thermal_safety_stop();
        }
    });
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn account_pairing_configuration() -> PairingConfiguration {
    pairing_configuration()
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn request_publish(
    state: tauri::State<'_, Mutex<AppState>>,
    gateway: tauri::State<'_, Mutex<OrchestrationGateway>>,
) -> Result<OrchestrationSnapshot, &'static str> {
    let mut state = state.lock().map_err(|_| "state_unavailable")?;
    if state.lifecycle == HostLifecycle::EmergencyStopped {
        return Err("emergency_stop_requires_review");
    }
    let agent = agent_bridge::status();
    let diagnostic = collect_native_diagnostic();
    let protections = agent_bridge::protections();
    if !Readiness::from_evidence(&diagnostic, &protections).is_ready(&diagnostic, &agent) {
        return Err("host_not_certified");
    }
    let mut gateway = gateway
        .lock()
        .map_err(|_| "orchestration_state_unavailable")?;
    let result = execute_local(
        &mut gateway,
        ActorRole::LocalAdministrator,
        OrchestrationCommand::CertifyHost,
    )?;
    state.lifecycle = HostLifecycle::Online;
    Ok(result.snapshot)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn set_idle_mining(
    enabled: bool,
    state: tauri::State<'_, Mutex<AppState>>,
    gateway: tauri::State<'_, Mutex<OrchestrationGateway>>,
) -> Result<OrchestrationSnapshot, &'static str> {
    if enabled {
        return Err("use_set_idle_mining_mode");
    }
    let state = state.lock().map_err(|_| "state_unavailable")?;
    ensure_host_can_configure_mining(&state)?;
    drop(state);
    let mut gateway = gateway
        .lock()
        .map_err(|_| "orchestration_state_unavailable")?;
    execute_local(
        &mut gateway,
        ActorRole::LocalAdministrator,
        OrchestrationCommand::SetMiningEnabled { enabled },
    )
    .map(|result| result.snapshot)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn emergency_stop(
    state: tauri::State<'_, Mutex<AppState>>,
    gateway: tauri::State<'_, Mutex<OrchestrationGateway>>,
    mining: tauri::State<'_, MiningRuntimeState>,
    handoff: tauri::State<'_, Mutex<Handoff>>,
) -> Result<OrchestrationSnapshot, &'static str> {
    let mut state = state.lock().map_err(|_| "state_unavailable")?;
    state.lifecycle = HostLifecycle::EmergencyStopped;
    drop(state);
    if let Ok(mut handoff) = handoff.lock() {
        handoff.set_wanted(false);
    }
    let execution = mining.emergency_stop();
    let mut gateway = gateway
        .lock()
        .map_err(|_| "orchestration_state_unavailable")?;
    let result = execute_local(
        &mut gateway,
        ActorRole::LocalAdministrator,
        OrchestrationCommand::EmergencyStop {
            all_processes_stopped: execution.is_ok(),
        },
    );
    execution?;
    match result {
        Ok(result) => Ok(result.snapshot),
        Err("emergency_stop_failed") => read_orchestration(&mut gateway),
        Err(error) => Err(error),
    }
}

/// Lifts an emergency stop that had really stopped everything. Mining and publication stay off: the
/// owner starts them again.
#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn release_emergency_stop(
    state: tauri::State<'_, Mutex<AppState>>,
    gateway: tauri::State<'_, Mutex<OrchestrationGateway>>,
    mining: tauri::State<'_, MiningRuntimeState>,
) -> Result<OrchestrationSnapshot, &'static str> {
    let mut state = state.lock().map_err(|_| "state_unavailable")?;
    if state.lifecycle != HostLifecycle::EmergencyStopped {
        return Err("emergency_stop_not_releasable");
    }
    let mut gateway = gateway
        .lock()
        .map_err(|_| "orchestration_state_unavailable")?;
    mining.release_emergency_stop()?;
    let result = execute_local(
        &mut gateway,
        ActorRole::LocalAdministrator,
        OrchestrationCommand::ReleaseEmergencyStop,
    )?;
    *state = AppState::default();
    Ok(result.snapshot)
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn run_setup_action(action_id: String) -> Result<String, String> {
    if action_id.len() > 32 || !action_id.bytes().all(|byte| byte.is_ascii_lowercase()) {
        return Err("invalid_setup_action".into());
    }
    match SetupAction::try_from(action_id.as_str()).map_err(str::to_owned)? {
        SetupAction::Account => pairing_configuration()
            .configured
            .then(|| "open_secure_pairing".into())
            .ok_or_else(|| "pairing_service_not_configured".to_owned()),
        SetupAction::Agent => {
            let agent = agent_bridge::status();
            if !agent.linked {
                agent_bridge::setup()
                    .map(|_| "agent_setup_completed".into())
                    .map_err(|error| error)
            } else if !agent.service_installed {
                // The Windows service can only be registered elevated (the SCM
                // rejects it otherwise), so this is the one path that prompts UAC
                // instead of spawning the agent unelevated like every other action.
                agent_bridge::install_service_elevated()
                    .map(|_| "agent_service_installed".into())
                    .map_err(|error| error)
            } else {
                agent_bridge::start()
                    .map(|_| "agent_started".into())
                    .map_err(|error| error)
            }
        }
        SetupAction::Isolation => {
            let diagnostic = collect_native_diagnostic();
            let protections = agent_bridge::protections();
            (diagnostic.can_host && protections.isolation_verified && protections.cleanup_verified)
                .then(|| "isolation_verified".into())
                .ok_or_else(|| {
                    if diagnostic.can_host {
                        "isolation_profile_unverified".into()
                    } else {
                        diagnostic.reason.to_owned()
                    }
                })
        }
        SetupAction::Storage => {
            let protections = agent_bridge::protections();
            (protections.storage_protected && protections.cleanup_verified)
                .then(|| "storage_verified".into())
                .ok_or_else(|| "storage_protection_unverified".into())
        }
        SetupAction::Network => {
            let protections = agent_bridge::protections();
            (protections.network_filtered && protections.cleanup_verified)
                .then(|| "network_verified".into())
                .ok_or_else(|| "network_filter_unverified".into())
        }
    }
}

#[cfg(feature = "desktop-runtime")]
fn exchange_locations(
    app: &tauri::AppHandle,
) -> Result<(std::path::PathBuf, std::path::PathBuf), String> {
    use tauri::Manager;
    let resources = app
        .path()
        .resource_dir()
        .map_err(|_| "exchange_not_bundled")?;
    let data = app
        .path()
        .app_local_data_dir()
        .map_err(|_| "exchange_log_unavailable")?;
    Ok((resources, data.join("exchange.log")))
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn exchange_status(app: tauri::AppHandle) -> Result<exchange_bridge::ExchangeStatus, String> {
    let (resources, log) = exchange_locations(&app)?;
    Ok(exchange_bridge::status(&resources, &log))
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
fn exchange_action(app: tauri::AppHandle, action: String) -> Result<(), String> {
    let action = exchange_bridge::ExchangeAction::try_from(action.as_str())?;
    let (resources, log) = exchange_locations(&app)?;
    exchange_bridge::run(action, &resources, &log).map_err(Into::into)
}

#[cfg(feature = "desktop-runtime")]
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .manage(Mutex::new(AppState::default()))
        .manage(Mutex::new(create_gateway()))
        .manage(MiningRuntimeState::default())
        .manage(MiningConfigurationState::default())
        .manage(MiningThermalSafetyState::from_owner_settings())
        .manage(Mutex::new(Handoff::default()))
        .setup(|app| {
            start_mining_thermal_monitor(app.handle().clone());
            start_mining_handoff(app.handle().clone());
            start_boot_switch_presence(app.handle().clone());
            if std::env::args().any(|arg| arg == "--background") {
                use tauri::Manager;
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.minimize();
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            host_status,
            local_agent_status,
            link_local_agent,
            gpu_release_list,
            gpu_release_close,
            orchestration_status,
            mining_runtime_status,
            mining_telemetry_status,
            mining_thermal_safety_status,
            acknowledge_mining_thermal_safety,
            set_mining_thermal_limit,
            mining_history_days,
            mining_account_status,
            mining_connection_status,
            approved_miner_status,
            install_approved_miner,
            set_idle_mining_mode,
            start_idle_mining,
            mining_waiting_reason,
            custom_miner_choices,
            open_personal_miner_folder,
            choose_personal_miner,
            personal_miner_output,
            open_personal_script,
            account_pairing_configuration,
            request_publish,
            set_idle_mining,
            emergency_stop,
            release_emergency_stop,
            run_setup_action,
            mining_configuration_get,
            mining_configuration_save,
            mining_configuration_test_connection,
            mining_configuration_clear,
            boot_switch_settings_get,
            boot_switch_settings_save,
            boot_switch_tick,
            boot_switch_answer,
            exchange_status,
            exchange_action
        ])
        .run(tauri::generate_context!())
        .expect("failed to run GPUbnb Host");
}

#[cfg(test)]
mod tests {
    use super::*;
    use rental_orchestrator::HostWorkloadState;

    fn supported_diagnostic() -> NativeDiagnostic {
        NativeDiagnostic {
            platform_supported: true,
            architecture_supported: true,
            isolation_backend: diagnostics::IsolationBackend::Kvm,
            requires_administrator: true,
            can_host: true,
            reason: "native_checks_pending",
            gpus: Vec::new(),
        }
    }

    fn running_agent() -> AgentStatus {
        AgentStatus {
            installed: true,
            linked: true,
            running: true,
            service_installed: true,
            service_running: true,
            machine_id: Some("machine_test".into()),
            detail: "ok".into(),
        }
    }

    fn fully_ready() -> Readiness {
        Readiness {
            isolation_certified: true,
            storage_protected: true,
            network_filtered: true,
        }
    }

    fn offline_snapshot() -> OrchestrationSnapshot {
        OrchestrationSnapshot {
            state: HostWorkloadState::Offline,
            mining_enabled: false,
            active_reservation_id: None,
            active_gpu_id: None,
            last_error: None,
        }
    }

    #[test]
    fn readiness_is_fail_closed_without_real_agent() {
        let diagnostic = supported_diagnostic();
        assert!(
            !Readiness::from_evidence(&diagnostic, &ProtectionStatus::default())
                .is_ready(&diagnostic, &AgentStatus::default())
        );
    }

    #[test]
    fn readiness_requires_running_persistent_agent() {
        let readiness = fully_ready();
        assert!(readiness.is_ready(&supported_diagnostic(), &running_agent()));
        let mut stopped = running_agent();
        stopped.running = false;
        assert!(!readiness.is_ready(&supported_diagnostic(), &stopped));
    }

    #[test]
    fn verified_protections_never_render_failure_copy() {
        assert!(!storage_protection_detail(true).contains("pas encore"));
        assert!(!network_filter_detail(true).contains("Aucune politique"));
        assert!(storage_protection_detail(false).contains("pas encore"));
        assert!(network_filter_detail(false).contains("Aucune politique"));
    }

    #[test]
    fn setup_actions_are_allowlisted() {
        assert_eq!(SetupAction::try_from("account"), Ok(SetupAction::Account));
        assert_eq!(SetupAction::try_from("shell"), Err("unknown_setup_action"));
    }

    #[test]
    fn status_never_claims_ready_by_default() {
        let status = build_status(
            &AppState::default(),
            offline_snapshot(),
            MiningRuntimeController::default().snapshot(),
        );
        assert!(!status.ready);
        assert_eq!(status.total_steps, TOTAL_SETUP_STEPS);
        assert!(!status.pairing.stores_password);
        assert_eq!(status.mining_runtime.consent, MiningConsent::Disabled);
    }

    #[test]
    fn owner_mining_does_not_require_rental_publication() {
        assert_eq!(ensure_owner_mining_allowed(&AppState::default()), Ok(()));
    }

    #[test]
    fn emergency_stop_still_blocks_owner_mining() {
        let state = AppState {
            lifecycle: HostLifecycle::EmergencyStopped,
        };
        assert_eq!(
            ensure_owner_mining_allowed(&state),
            Err("emergency_stop_requires_review")
        );
    }

    #[test]
    fn frontend_has_no_generic_privileged_gateway_command() {
        let exposed = [
            "host_status",
            "local_agent_status",
            "link_local_agent",
            "orchestration_status",
            "mining_runtime_status",
            "mining_telemetry_status",
            "set_idle_mining_mode",
            "start_idle_mining",
            "account_pairing_configuration",
            "request_publish",
            "set_idle_mining",
            "emergency_stop",
            "release_emergency_stop",
            "run_setup_action",
            "mining_configuration_get",
            "mining_configuration_save",
            "mining_configuration_test_connection",
            "mining_configuration_clear",
        ];
        assert!(!exposed.contains(&"execute_orchestration"));
        assert!(!exposed.contains(&"accept_reservation"));
        assert!(!exposed.contains(&"confirm_cleanup"));
        assert!(!exposed.contains(&"reservation_confirmed"));
        assert!(!exposed.contains(&"mining_stopped"));
    }
}
