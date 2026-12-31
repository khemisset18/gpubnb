#[cfg(target_os = "windows")]
#[path = "miner_job.rs"]
mod miner_job;
#[path = "mining_thermal_settings.rs"]
pub mod mining_thermal_settings;
#[path = "personal_programs.rs"]
pub mod personal_programs;

use crate::approved_miner_manifest::{approved_miner_release, validate_release_metadata};
use crate::miner_paths;
use crate::mining_configuration::custom_miner::{self, PERSONAL_PROFILE};
use crate::mining_configuration::{MiningLaunchSpec, MiningPerformanceMode};
use crate::secure_launcher;
use serde::Serialize;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

#[cfg(unix)]
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};

const MAX_ARGUMENT_LEN: usize = 512;
const MAX_LOG_BYTES: u64 = 5 * 1024 * 1024;
const STOP_TIMEOUT: Duration = Duration::from_secs(10);
const STOP_POLL_INTERVAL: Duration = Duration::from_millis(25);
const STDOUT_LOG_NAME: &str = "miner-stdout.log";
const STDERR_LOG_NAME: &str = "miner-stderr.log";
#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn background_command<S: AsRef<std::ffi::OsStr>>(program: S) -> Command {
    #[cfg(target_os = "windows")]
    {
        let mut command = Command::new(program);
        command.creation_flags(CREATE_NO_WINDOW);
        command
    }
    #[cfg(not(target_os = "windows"))]
    {
        Command::new(program)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum MinerProcessStatus {
    Stopped,
    Running,
    Exited,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MinerProcessSnapshot {
    pub status: MinerProcessStatus,
    pub pid: Option<u32>,
    pub profile_id: Option<String>,
    pub last_exit_code: Option<i32>,
}

#[derive(Debug)]
pub struct MinerProcessManager {
    approved_root: PathBuf,
    child: Option<Child>,
    #[cfg(target_os = "windows")]
    job: Option<miner_job::MinerJob>,
    log_threads: Vec<JoinHandle<()>>,
    profile_id: Option<String>,
    last_exit_code: Option<i32>,
}

impl MinerProcessManager {
    pub fn from_environment() -> Result<Self, &'static str> {
        Self::from_approved_root(miner_paths::approved_miner_root()?)
    }

    pub fn from_approved_root(root: PathBuf) -> Result<Self, &'static str> {
        let root = root
            .canonicalize()
            .map_err(|_| "approved_miner_directory_unavailable")?;
        if !root.is_dir() {
            return Err("approved_miner_directory_invalid");
        }
        Ok(Self {
            approved_root: root,
            child: None,
            #[cfg(target_os = "windows")]
            job: None,
            log_threads: Vec::new(),
            profile_id: None,
            last_exit_code: None,
        })
    }

    pub fn start(&mut self, spec: &MiningLaunchSpec) -> Result<MinerProcessSnapshot, &'static str> {
        self.refresh()?;
        if self.child.is_some() {
            return Err("miner_already_running");
        }

        let executable = self.resolve_executable(spec)?;
        let mut arguments =
            build_approved_arguments(spec, mining_thermal_settings::stop_celsius())?;
        append_gpu_power_limit(&mut arguments, spec)?;
        let (stdout_log, stderr_log) = self.prepare_logs()?;
        // This workload is managed entirely through process handles and captured
        // logs. A Windows console is neither an operator interface nor part of
        // the stop protocol, so keep it detached from the provider desktop.
        let (program, script) = if custom_miner::is_powershell_script(&executable.to_string_lossy())
        {
            powershell_script(&executable)
        } else {
            (executable.clone(), Vec::new())
        };
        let mut child = background_command(&program)
            .args(&script)
            .args(&arguments)
            .current_dir(executable.parent().unwrap_or(&self.approved_root))
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|_| "miner_process_spawn_failed")?;
        #[cfg(target_os = "windows")]
        {
            self.job = miner_job::MinerJob::holding(&child);
        }

        let Some(stdout) = child.stdout.take() else {
            let _ = child.kill();
            let _ = child.wait();
            return Err("miner_stdout_capture_failed");
        };
        let Some(stderr) = child.stderr.take() else {
            let _ = child.kill();
            let _ = child.wait();
            return Err("miner_stderr_capture_failed");
        };
        self.log_threads = vec![
            spawn_log_drain(stdout, stdout_log),
            spawn_log_drain(stderr, stderr_log),
        ];

        self.profile_id = Some(spec.miner_profile_id.clone());
        self.last_exit_code = None;
        self.child = Some(child);
        Ok(self.snapshot())
    }

    pub fn stop(&mut self) -> Result<MinerProcessSnapshot, &'static str> {
        let Some(mut child) = self.child.take() else {
            return Ok(self.snapshot());
        };

        match child.try_wait() {
            Ok(Some(status)) => {
                self.finish_log_threads();
                self.last_exit_code = status.code();
                self.profile_id = None;
                return Ok(self.snapshot());
            }
            Ok(None) => {}
            Err(_) => {
                self.child = Some(child);
                return Err("miner_process_wait_failed");
            }
        }

        // Some mining programs start a second one that would keep holding the card.
        #[cfg(target_os = "windows")]
        let _ = background_command("taskkill")
            .args(["/PID", &child.id().to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
        if let (Ok(None), Err(error)) = (child.try_wait(), child.kill()) {
            self.child = Some(child);
            return Err(if error.kind() == io::ErrorKind::InvalidInput {
                "miner_process_stop_invalid"
            } else {
                "miner_process_stop_failed"
            });
        }
        let status = match wait_for_exit(&mut child, STOP_TIMEOUT) {
            Ok(Some(status)) => status,
            Ok(None) => {
                self.child = Some(child);
                return Err("miner_process_stop_timeout");
            }
            Err(error) => {
                self.child = Some(child);
                return Err(error);
            }
        };
        self.finish_log_threads();
        self.last_exit_code = status.code();
        self.profile_id = None;
        Ok(self.snapshot())
    }

    pub fn refresh(&mut self) -> Result<MinerProcessSnapshot, &'static str> {
        let Some(child) = self.child.as_mut() else {
            return Ok(self.snapshot());
        };
        if let Some(status) = child
            .try_wait()
            .map_err(|_| "miner_process_status_failed")?
        {
            self.last_exit_code = status.code();
            self.child = None;
            self.profile_id = None;
            self.finish_log_threads();
        }
        Ok(self.snapshot())
    }

    pub fn snapshot(&self) -> MinerProcessSnapshot {
        MinerProcessSnapshot {
            status: if self.child.is_some() {
                MinerProcessStatus::Running
            } else if self.last_exit_code.is_some() {
                MinerProcessStatus::Exited
            } else {
                MinerProcessStatus::Stopped
            },
            pid: self.child.as_ref().map(Child::id),
            profile_id: self.profile_id.clone(),
            last_exit_code: self.last_exit_code,
        }
    }

    fn resolve_executable(&self, spec: &MiningLaunchSpec) -> Result<PathBuf, &'static str> {
        if spec.miner_profile_id != PERSONAL_PROFILE {
            return self.resolve_approved_executable(&spec.miner_profile_id);
        }
        let custom = spec.custom.as_ref().ok_or("mining_profile_not_approved")?;
        let root = personal_programs::personal_root(&self.approved_root)?;
        personal_programs::personal_program(&root, custom)
    }

    fn resolve_approved_executable(&self, profile_id: &str) -> Result<PathBuf, &'static str> {
        let release = approved_miner_release(profile_id)?;
        validate_release_metadata(&release)?;
        secure_launcher::verify_miner_binary(&self.approved_root, &release.binary_manifest())
            .map(|verified| verified.canonical_path)
    }

    fn prepare_logs(&self) -> Result<(File, File), &'static str> {
        let log_root = self.approved_root.join("logs");
        fs::create_dir_all(&log_root).map_err(|_| "miner_log_directory_failed")?;
        let stdout_path = log_root.join(STDOUT_LOG_NAME);
        let stderr_path = log_root.join(STDERR_LOG_NAME);
        rotate_log(&stdout_path, MAX_LOG_BYTES)?;
        rotate_log(&stderr_path, MAX_LOG_BYTES)?;
        Ok((
            open_private_log(&stdout_path)?,
            open_private_log(&stderr_path)?,
        ))
    }

    fn finish_log_threads(&mut self) {
        // Whatever the miner started still holds the card and the logs: end it first.
        #[cfg(target_os = "windows")]
        drop(self.job.take());
        for thread in self.log_threads.drain(..) {
            let _ = thread.join();
        }
    }
}

impl Drop for MinerProcessManager {
    fn drop(&mut self) {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        self.finish_log_threads();
    }
}

fn open_private_log(path: &Path) -> Result<File, &'static str> {
    let mut options = OpenOptions::new();
    options.create(true).append(true);
    #[cfg(unix)]
    options.mode(0o600);
    let file = options.open(path).map_err(|_| "miner_log_open_failed")?;
    #[cfg(unix)]
    fs::set_permissions(path, fs::Permissions::from_mode(0o600))
        .map_err(|_| "miner_log_permissions_failed")?;
    Ok(file)
}

fn rotate_log(path: &Path, max_bytes: u64) -> Result<(), &'static str> {
    let Ok(metadata) = fs::metadata(path) else {
        return Ok(());
    };
    if metadata.len() < max_bytes {
        return Ok(());
    }
    let backup = path.with_extension("log.1");
    if backup.exists() {
        fs::remove_file(&backup).map_err(|_| "miner_log_rotation_failed")?;
    }
    fs::rename(path, backup).map_err(|_| "miner_log_rotation_failed")
}

fn spawn_log_drain<R>(reader: R, log: File) -> JoinHandle<()>
where
    R: Read + Send + 'static,
{
    thread::spawn(move || {
        let _ = drain_to_capped_log(reader, log, MAX_LOG_BYTES);
    })
}

fn drain_to_capped_log<R: Read>(mut reader: R, mut log: File, max_bytes: u64) -> io::Result<()> {
    let mut written = log
        .metadata()
        .map(|metadata| metadata.len())
        .unwrap_or(max_bytes);
    let mut log_writable = written < max_bytes;
    let mut buffer = [0_u8; 8 * 1024];
    loop {
        let read = reader.read(&mut buffer)?;
        if read == 0 {
            return if log_writable { log.flush() } else { Ok(()) };
        }
        let remaining = max_bytes.saturating_sub(written) as usize;
        let accepted = read.min(remaining);
        if log_writable && accepted > 0 {
            if log.write_all(&buffer[..accepted]).is_ok() {
                written += accepted as u64;
                log_writable = written < max_bytes;
            } else {
                log_writable = false;
            }
        }
    }
}

fn wait_for_exit(
    child: &mut Child,
    timeout: Duration,
) -> Result<Option<std::process::ExitStatus>, &'static str> {
    let deadline = Instant::now() + timeout;
    loop {
        if let Some(status) = child.try_wait().map_err(|_| "miner_process_wait_failed")? {
            return Ok(Some(status));
        }
        if Instant::now() >= deadline {
            return Ok(None);
        }
        thread::sleep(STOP_POLL_INTERVAL);
    }
}

/// The owner's own script. `RemoteSigned` keeps the Windows protection against a script that was
/// downloaded and never unblocked by its owner.
fn powershell_script(script: &Path) -> (PathBuf, Vec<String>) {
    let windows = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    (
        PathBuf::from(windows).join(r"System32\WindowsPowerShell\v1.0\powershell.exe"),
        [
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "RemoteSigned",
            "-File",
        ]
        .into_iter()
        .map(str::to_owned)
        .chain([personal_programs::plain_path(script)])
        .collect(),
    )
}

fn build_approved_arguments(
    spec: &MiningLaunchSpec,
    stop_celsius: u8,
) -> Result<Vec<String>, &'static str> {
    validate_argument(&spec.pool_url)?;
    validate_argument(&spec.wallet_address)?;
    validate_argument(&spec.worker_name)?;
    if spec.pool_credential_ref.is_some() {
        return Err("miner_secret_resolution_required");
    }

    let user = format!("{}.{}", spec.wallet_address, spec.worker_name);
    validate_argument(&user)?;
    if let Some(custom) = &spec.custom {
        custom.validate(&spec.miner_profile_id)?;
    }
    let algorithm = match (spec.miner_profile_id.as_str(), &spec.custom) {
        (PERSONAL_PROFILE, Some(custom)) => {
            return Ok(custom.personal_arguments(
                &spec.pool_url,
                &spec.wallet_address,
                &spec.worker_name,
            ));
        }
        (custom_miner::XMRIG_PROFILE, Some(custom)) => custom.algorithm.as_str(),
        (custom_miner::LOLMINER_PROFILE, Some(custom)) => custom.algorithm.as_str(),
        ("xmrig_randomx", None) => "randomx",
        ("lolminer_blake3", None) => "ALEPH",
        ("lolminer_octopus", None) => "OCTOPUS",
        ("lolminer_etchash", None) => "ETCHASH",
        ("lolminer_nexa", None) => "NEXA",
        ("lolminer_radiant", None) => "RADIANT",
        ("lolminer_sha3x", None) => "SHA3X",
        _ => return Err("mining_profile_not_approved"),
    };
    // Same meaning, but XMRig only knows the word `ssl`.
    let pool_url = spec
        .pool_url
        .replacen("stratum+tls://", "stratum+ssl://", 1);
    let backup_url = spec
        .backup_pool_url
        .as_deref()
        .map(|url| url.replacen("stratum+tls://", "stratum+ssl://", 1));
    if let Some(backup) = &backup_url {
        validate_argument(backup)?;
    }
    if spec.miner_profile_id.starts_with("xmrig_") {
        let mut arguments = vec![format!("--algo={algorithm}")];
        for pool in std::iter::once(pool_url).chain(backup_url) {
            arguments.extend([format!("--url={pool}"), format!("--user={user}")]);
        }
        // Keeps the line open through boxes that close silent ones, and changes pool sooner.
        arguments.extend(["--keepalive".into(), "--retries=3".into()]);
        return Ok(arguments);
    }
    let (stop, start) = pause_temperatures(spec.performance_mode, stop_celsius);
    let mut arguments = vec![
        "--algo".into(),
        algorithm.into(),
        "--pool".into(),
        pool_url,
        "--user".into(),
        user.clone(),
        "--tstop".into(),
        stop.to_string(),
        "--tstart".into(),
        start.to_string(),
    ];
    if let Some(backup) = backup_url {
        arguments.extend(["--pool".into(), backup, "--user".into(), user]);
    }
    if let Some(custom) = &spec.custom {
        if !custom.personalization.is_empty() {
            arguments.extend(["--pers".into(), custom.personalization.clone()]);
        }
    }
    Ok(arguments)
}

/// lolMiner pauses at the first temperature and starts again at the second, always under the limit
/// the owner chose. No administrator right is needed, unlike a power limit, which many laptops
/// refuse anyway. The thermal guard stops the miner at that limit as the last protection.
fn pause_temperatures(mode: MiningPerformanceMode, stop_celsius: u8) -> (u8, u8) {
    let (stop, start) = match mode {
        MiningPerformanceMode::Eco => (10, 15),
        MiningPerformanceMode::Balanced => (5, 10),
        MiningPerformanceMode::Full => (4, 8),
    };
    (stop_celsius - stop, stop_celsius - start)
}

fn append_gpu_power_limit(
    arguments: &mut Vec<String>,
    spec: &MiningLaunchSpec,
) -> Result<(), &'static str> {
    if !spec.miner_profile_id.starts_with("lolminer_") {
        return Ok(());
    }
    // AMD cards and many laptops have no limit to read: the pause temperatures above remain.
    let Ok(limits) = read_gpu_power_limits() else {
        return Ok(());
    };
    let targets = limits
        .into_iter()
        .map(|(default, minimum)| {
            calculate_gpu_power_limit(default, minimum, spec.performance_mode)
                .map(|target| target.to_string())
        })
        .collect::<Result<Vec<_>, _>>()?;
    arguments.extend(["--pl".into(), targets.join(",")]);
    Ok(())
}

fn read_gpu_power_limits() -> Result<Vec<(f64, f64)>, &'static str> {
    let output = background_command("nvidia-smi")
        .args([
            "--query-gpu=power.default_limit,power.min_limit",
            "--format=csv,noheader,nounits",
        ])
        .output()
        .map_err(|_| "gpu_power_limit_unavailable")?;
    if !output.status.success() {
        return Err("gpu_power_limit_unavailable");
    }
    parse_gpu_power_limits(&String::from_utf8_lossy(&output.stdout))
}

fn parse_gpu_power_limits(output: &str) -> Result<Vec<(f64, f64)>, &'static str> {
    let limits = output
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .map(|line| {
            let (default, minimum) = line.split_once(',').ok_or("gpu_power_limit_invalid")?;
            let default = default
                .trim()
                .parse::<f64>()
                .map_err(|_| "gpu_power_limit_invalid")?;
            let minimum = minimum
                .trim()
                .parse::<f64>()
                .map_err(|_| "gpu_power_limit_invalid")?;
            Ok::<(f64, f64), &'static str>((default, minimum))
        })
        .collect::<Result<Vec<_>, _>>()?;
    (!limits.is_empty())
        .then_some(limits)
        .ok_or("gpu_power_limit_invalid")
}

fn calculate_gpu_power_limit(
    default_watts: f64,
    minimum_watts: f64,
    mode: MiningPerformanceMode,
) -> Result<u32, &'static str> {
    if !default_watts.is_finite()
        || !minimum_watts.is_finite()
        || default_watts <= 0.0
        || minimum_watts <= 0.0
        || minimum_watts > default_watts
    {
        return Err("gpu_power_limit_invalid");
    }
    let percent = match mode {
        MiningPerformanceMode::Eco => 33,
        MiningPerformanceMode::Balanced => 66,
        MiningPerformanceMode::Full => 100,
    };
    let requested = default_watts * f64::from(percent) / 100.0;
    Ok(requested.max(minimum_watts).min(default_watts).round() as u32)
}

fn validate_argument(value: &str) -> Result<(), &'static str> {
    if value.is_empty()
        || value.len() > MAX_ARGUMENT_LEN
        || value.bytes().any(|byte| byte.is_ascii_control())
    {
        return Err("miner_argument_invalid");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spec(profile: &str) -> MiningLaunchSpec {
        MiningLaunchSpec {
            cryptocurrency: "ALPH".into(),
            miner_profile_id: profile.into(),
            performance_mode: MiningPerformanceMode::Balanced,
            pool_url: "stratum+tcp://pool.example.com:3333".into(),
            wallet_address: "wallet123".into(),
            worker_name: "worker01".into(),
            pool_credential_ref: None,
            custom: None,
            backup_pool_url: None,
        }
    }

    #[test]
    fn pauses_follow_the_limit_the_owner_chose() {
        use MiningPerformanceMode::{Balanced, Eco, Full};
        assert_eq!(pause_temperatures(Full, 85), (81, 77));
        assert_eq!(pause_temperatures(Full, 95), (91, 87));
        for limit in 75..=95 {
            for mode in [Eco, Balanced, Full] {
                let (stop, start) = pause_temperatures(mode, limit);
                assert!(start < stop && stop < limit);
            }
        }
    }

    #[test]
    fn only_allowlisted_profiles_resolve_to_executables() {
        assert!(approved_miner_release("xmrig_randomx").is_ok());
        assert_eq!(
            approved_miner_release("powershell"),
            Err("approved_miner_manifest_missing")
        );
    }

    #[test]
    fn arguments_are_structured_without_shell_fragments() {
        let args = build_approved_arguments(&spec("lolminer_blake3"), 85).unwrap();
        assert_eq!(args[0], "--algo");
        assert!(args.contains(&"stratum+tcp://pool.example.com:3333".to_owned()));
        assert!(!args.iter().any(|argument| argument.contains("&&")));
    }

    #[test]
    fn lolminer_profiles_use_structured_algorithm_arguments() {
        for (profile, algorithm) in [
            ("lolminer_blake3", "ALEPH"),
            ("lolminer_etchash", "ETCHASH"),
            ("lolminer_octopus", "OCTOPUS"),
        ] {
            let args = build_approved_arguments(&spec(profile), 85).unwrap();
            assert_eq!(args[0], "--algo");
            assert_eq!(args[1], algorithm);
            assert!(args.iter().any(|argument| argument == "--pool"));
            assert!(args.iter().any(|argument| argument == "--user"));
        }
    }

    #[test]
    fn performance_modes_respect_the_hardware_power_floor() {
        assert_eq!(
            calculate_gpu_power_limit(100.0, 20.0, MiningPerformanceMode::Eco),
            Ok(33)
        );
        assert_eq!(
            calculate_gpu_power_limit(100.0, 20.0, MiningPerformanceMode::Balanced),
            Ok(66)
        );
        assert_eq!(
            calculate_gpu_power_limit(100.0, 20.0, MiningPerformanceMode::Full),
            Ok(100)
        );
        assert_eq!(
            calculate_gpu_power_limit(50.0, 30.0, MiningPerformanceMode::Eco),
            Ok(30)
        );
    }

    #[test]
    fn parses_nvidia_power_limit_output_without_units() {
        assert_eq!(
            parse_gpu_power_limits("50.00, 30.00\n120.00, 60.00\n"),
            Ok(vec![(50.0, 30.0), (120.0, 60.0)])
        );
        assert_eq!(
            parse_gpu_power_limits("N/A, 30.00\n"),
            Err("gpu_power_limit_invalid")
        );
    }

    #[test]
    fn unresolved_secret_never_reaches_process_arguments() {
        let mut launch = spec("lolminer_blake3");
        launch.pool_credential_ref = Some("secret_pool_001".into());
        assert_eq!(
            build_approved_arguments(&launch, 85),
            Err("miner_secret_resolution_required")
        );
    }

    #[test]
    fn profiles_without_a_pinned_binary_have_no_arguments() {
        for profile in ["lolminer_kaspa", "lolminer_autolykos", "trex_kawpow"] {
            assert_eq!(
                build_approved_arguments(&spec(profile), 85),
                Err("mining_profile_not_approved")
            );
        }
    }

    #[test]
    fn unavailable_root_fails_closed() {
        let missing = std::env::temp_dir().join("gpubnb-missing-approved-miner-root");
        assert!(matches!(
            MinerProcessManager::from_approved_root(missing),
            Err("approved_miner_directory_unavailable")
        ));
    }

    #[test]
    fn tampered_approved_binary_is_rejected_before_spawn() {
        let root =
            std::env::temp_dir().join(format!("gpubnb-tampered-miner-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let manager = MinerProcessManager::from_approved_root(root.clone()).unwrap();
        let release = approved_miner_release("xmrig_randomx").unwrap();
        std::fs::write(root.join(release.binary_file_name), b"tampered miner").unwrap();

        assert_eq!(
            manager.resolve_approved_executable("xmrig_randomx"),
            Err("miner_binary_hash_mismatch")
        );
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn log_writer_drains_input_and_enforces_the_hard_cap() {
        let root = std::env::temp_dir().join(format!("gpubnb-capped-log-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let path = root.join("miner.log");
        let log = open_private_log(&path).unwrap();

        drain_to_capped_log(io::Cursor::new(b"0123456789"), log, 4).unwrap();

        assert_eq!(std::fs::read(&path).unwrap(), b"0123");
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn oversized_log_is_rotated_before_the_next_launch() {
        let root = std::env::temp_dir().join(format!("gpubnb-rotated-log-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let path = root.join("miner.log");
        std::fs::write(&path, b"12345").unwrap();

        rotate_log(&path, 4).unwrap();

        assert!(!path.exists());
        assert_eq!(
            std::fs::read(path.with_extension("log.1")).unwrap(),
            b"12345"
        );
        std::fs::remove_dir_all(root).unwrap();
    }
}
