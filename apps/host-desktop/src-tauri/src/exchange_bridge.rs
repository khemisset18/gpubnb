//! The direct exchange, shipped with the Host and run unchanged inside Ubuntu (WSL): its key
//! protections only exist on Linux. Coins without value, except `StartReal`: real coins, in test,
//! asked for by a button that shows the risk first. The interface can ask for the fixed actions
//! below and nothing else; no key, password or link code passes here.
use serde::Serialize;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

const DISTRIBUTION: &str = "Ubuntu";
/// The two people of a test on this PC, then the page of a test between two computers.
const PAGES: [u16; 3] = [7421, 7422, 7411];
const LOG_TAIL_BYTES: u64 = 6 * 1024;
#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ExchangeStatus {
    pub bundled: bool,
    pub ubuntu_installed: bool,
    pub open_pages: Vec<u16>,
    pub log: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ExchangeAction {
    Start,
    StartReal,
    Stop,
    Check,
    FirstComputer,
    SecondComputer,
}

impl TryFrom<&str> for ExchangeAction {
    type Error = &'static str;

    fn try_from(value: &str) -> Result<Self, Self::Error> {
        match value {
            "start" => Ok(Self::Start),
            "start_real" => Ok(Self::StartReal),
            "stop" => Ok(Self::Stop),
            "check" => Ok(Self::Check),
            "first_computer" => Ok(Self::FirstComputer),
            "second_computer" => Ok(Self::SecondComputer),
            _ => Err("unknown_exchange_action"),
        }
    }
}

impl ExchangeAction {
    /// What run.sh is asked to do. The two-computer mode has its own window: it shows a code.
    const fn script_mode(self) -> Option<&'static str> {
        match self {
            Self::Start => Some("essai"),
            Self::StartReal => Some("reel"),
            Self::Stop => Some("stop"),
            Self::Check => Some("check"),
            Self::FirstComputer | Self::SecondComputer => None,
        }
    }

    const fn window(self) -> Option<&'static str> {
        match self {
            Self::FirstComputer => Some("PC1.cmd"),
            Self::SecondComputer => Some("PC2.cmd"),
            Self::Start | Self::StartReal | Self::Stop | Self::Check => None,
        }
    }
}

/// Windows gives the resource folder as `\\?\C:\...`, which neither cmd.exe nor wsl.exe accepts.
fn plain_path(path: &Path) -> PathBuf {
    let text = path.to_string_lossy();
    match text.strip_prefix(r"\\?\") {
        Some(rest) if !rest.starts_with("UNC\\") => PathBuf::from(rest),
        _ => path.to_path_buf(),
    }
}

fn folder(resources: &Path) -> PathBuf {
    plain_path(resources).join("exchange")
}

fn application(resources: &Path) -> PathBuf {
    folder(resources)
        .join("programme")
        .join("asset-exchange")
        .join("app")
}

fn bundled(resources: &Path) -> bool {
    application(resources).join("run.sh").is_file()
        && folder(resources).join("programme").join("node").is_file()
}

fn background(program: &str) -> Command {
    let mut command = Command::new(program);
    command.stdin(Stdio::null());
    #[cfg(target_os = "windows")]
    command.creation_flags(CREATE_NO_WINDOW);
    command
}

/// `wsl.exe` writes its own messages in UTF-16; the programs inside write UTF-8.
fn readable(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).replace(['\0', '\u{feff}'], "")
}

fn lists_ubuntu(output: &[u8]) -> bool {
    readable(output)
        .lines()
        .any(|line| line.trim() == DISTRIBUTION)
}

fn ubuntu_installed() -> bool {
    background("wsl.exe")
        .args(["--list", "--quiet"])
        .output()
        .is_ok_and(|output| output.status.success() && lists_ubuntu(&output.stdout))
}

fn page_open(port: u16) -> bool {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    TcpStream::connect_timeout(&address, Duration::from_millis(250)).is_ok()
}

fn log_tail(path: &Path) -> String {
    let Ok(mut file) = File::open(path) else {
        return String::new();
    };
    let length = file.metadata().map(|m| m.len()).unwrap_or(0);
    let mut bytes = Vec::new();
    if file
        .seek(SeekFrom::Start(length.saturating_sub(LOG_TAIL_BYTES)))
        .is_err()
        || file.read_to_end(&mut bytes).is_err()
    {
        return String::new();
    }
    readable(&bytes)
}

pub fn status(resources: &Path, log: &Path) -> ExchangeStatus {
    ExchangeStatus {
        bundled: bundled(resources),
        ubuntu_installed: ubuntu_installed(),
        open_pages: PAGES.into_iter().filter(|port| page_open(*port)).collect(),
        log: log_tail(log),
    }
}

/// Starts the action and returns at once: the interface follows it with `status`. Closing the
/// Host does not stop the exchange, because a swap in progress has to be able to finish.
pub fn run(action: ExchangeAction, resources: &Path, log: &Path) -> Result<(), &'static str> {
    if !bundled(resources) {
        return Err("exchange_not_bundled");
    }
    if !ubuntu_installed() {
        return Err("exchange_ubuntu_missing");
    }
    if action != ExchangeAction::Stop
        && action != ExchangeAction::Check
        && PAGES.into_iter().any(page_open)
    {
        return Err("exchange_already_running");
    }
    if let Some(window) = action.window() {
        return background("cmd.exe")
            .current_dir(folder(resources))
            .args(["/C", "start", window])
            .spawn()
            .map(|_| ())
            .map_err(|_| "exchange_start_failed");
    }
    let mode = action.script_mode().ok_or("unknown_exchange_action")?;
    if let Some(parent) = log.parent() {
        std::fs::create_dir_all(parent).map_err(|_| "exchange_log_unavailable")?;
    }
    let output = File::create(log).map_err(|_| "exchange_log_unavailable")?;
    let errors = output.try_clone().map_err(|_| "exchange_log_unavailable")?;
    let mut command = background("wsl.exe");
    command
        .args(["-d", DISTRIBUTION, "--cd"])
        .arg(application(resources))
        .arg("-e");
    if action == ExchangeAction::StartReal {
        // The user has just accepted the risk in the window of the Host; run.sh writes it down.
        command.args(["env", "GPUBNB_ACCEPT=OUI"]);
    }
    command
        .args(["bash", "./run.sh", mode])
        .stdout(output)
        .stderr(errors)
        .spawn()
        .map(|_| ())
        .map_err(|_| "exchange_start_failed")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_fixed_actions_are_accepted() {
        assert_eq!(ExchangeAction::try_from("start"), Ok(ExchangeAction::Start));
        assert_eq!(
            ExchangeAction::try_from("start_real"),
            Ok(ExchangeAction::StartReal)
        );
        for refused in [
            "",
            "essai",
            "reel",
            "start; rm -rf /",
            "shell",
            "START",
            "pc1",
        ] {
            assert_eq!(
                ExchangeAction::try_from(refused),
                Err("unknown_exchange_action")
            );
        }
    }

    #[test]
    fn every_action_is_either_a_script_mode_or_a_window() {
        for action in [
            ExchangeAction::Start,
            ExchangeAction::StartReal,
            ExchangeAction::Stop,
            ExchangeAction::Check,
            ExchangeAction::FirstComputer,
            ExchangeAction::SecondComputer,
        ] {
            assert_ne!(action.script_mode().is_some(), action.window().is_some());
        }
    }

    #[test]
    fn the_verbatim_prefix_of_windows_is_removed() {
        assert_eq!(
            plain_path(Path::new(r"\\?\C:\Program Files\GPUbnb Host")),
            PathBuf::from(r"C:\Program Files\GPUbnb Host")
        );
        assert_eq!(
            plain_path(Path::new(r"\\?\UNC\server\share")),
            PathBuf::from(r"\\?\UNC\server\share")
        );
    }

    #[test]
    fn ubuntu_is_found_in_the_utf16_list_and_not_confused_with_another() {
        let utf16 =
            |text: &str| -> Vec<u8> { text.encode_utf16().flat_map(u16::to_le_bytes).collect() };
        assert!(lists_ubuntu(&utf16("docker-desktop\r\nUbuntu\r\n")));
        assert!(!lists_ubuntu(&utf16("docker-desktop\r\nUbuntu-22.04\r\n")));
        assert!(!lists_ubuntu(b""));
    }

    #[test]
    fn nothing_starts_when_the_exchange_is_not_in_the_installation() {
        let missing = std::env::temp_dir().join("gpubnb-no-exchange-here");
        assert_eq!(
            run(ExchangeAction::Start, &missing, &missing.join("log")),
            Err("exchange_not_bundled")
        );
        assert_eq!(log_tail(&missing.join("log")), "");
    }
}
