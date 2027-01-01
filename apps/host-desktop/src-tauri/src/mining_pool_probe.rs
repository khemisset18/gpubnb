use crate::mining_configuration::PoolConnectionEvidence;
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::time::Duration;

const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const MAX_RESOLVED_ADDRESSES: usize = 16;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MiningPoolEndpoint {
    pub pool_url: String,
    pub host: String,
    pub port: u16,
    pub requires_tls: bool,
}

impl MiningPoolEndpoint {
    pub fn parse(pool_url: &str) -> Result<Self, &'static str> {
        let (authority, requires_tls) = if let Some(value) = pool_url.strip_prefix("stratum+tcp://")
        {
            (value, false)
        } else if let Some(value) = pool_url.strip_prefix("stratum+tls://") {
            (value, true)
        } else if let Some(value) = pool_url.strip_prefix("stratum+ssl://") {
            (value, true)
        } else {
            return Err("mining_pool_scheme_not_allowed");
        };

        if authority.contains('@') || authority.contains('?') || authority.contains('#') {
            return Err("mining_pool_url_contains_forbidden_components");
        }

        let (host, port) = authority
            .rsplit_once(':')
            .ok_or("mining_pool_port_required")?;
        if host.is_empty() || host.len() > 253 {
            return Err("mining_invalid_pool_host");
        }
        let port = port
            .parse::<u16>()
            .map_err(|_| "mining_invalid_pool_port")?;
        if port == 0 {
            return Err("mining_invalid_pool_port");
        }

        Ok(Self {
            pool_url: pool_url.to_owned(),
            host: host.trim_matches(['[', ']']).to_owned(),
            port,
            requires_tls,
        })
    }
}

/// Milliseconds to reach the pool, or `None` when it does not answer.
#[allow(dead_code)]
pub fn latency_ms(pool_url: &str) -> Option<u32> {
    let endpoint = MiningPoolEndpoint::parse(pool_url).ok()?;
    resolve_addresses(&endpoint)
        .ok()?
        .iter()
        .find_map(|address| {
            let start = std::time::Instant::now();
            TcpStream::connect_timeout(address, CONNECT_TIMEOUT).ok()?;
            u32::try_from(start.elapsed().as_millis()).ok()
        })
}

pub fn probe_pool_connection(
    pool_url: &str,
    now_unix_seconds: u64,
) -> Result<PoolConnectionEvidence, &'static str> {
    let endpoint = MiningPoolEndpoint::parse(pool_url)?;
    let addresses = resolve_addresses(&endpoint)?;
    let tcp_connected = addresses
        .iter()
        .any(|address| TcpStream::connect_timeout(address, CONNECT_TIMEOUT).is_ok());
    if !tcp_connected {
        return Err("mining_pool_tcp_unverified");
    }

    if endpoint.requires_tls {
        verify_certificate(&endpoint)?;
    }

    Ok(PoolConnectionEvidence {
        pool_url: endpoint.pool_url,
        dns_resolved: true,
        tcp_connected: true,
        tls_verified: endpoint.requires_tls,
        verified_at_unix_seconds: now_unix_seconds,
    })
}

/// Windows itself checks the certificate and the name of the pool. The address goes through the
/// environment, never through the text of the command.
#[cfg(target_os = "windows")]
fn verify_certificate(endpoint: &MiningPoolEndpoint) -> Result<(), &'static str> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    const SCRIPT: &str = "$ErrorActionPreference='Stop'\n\
        try {\n\
        $tcp = New-Object Net.Sockets.TcpClient\n\
        $tcp.Connect($env:GPUBNB_POOL_HOST, [int]$env:GPUBNB_POOL_PORT)\n\
        $net = $tcp.GetStream(); $net.ReadTimeout = 8000; $net.WriteTimeout = 8000\n\
        $tls = New-Object Net.Security.SslStream($net)\n\
        $tls.AuthenticateAsClient($env:GPUBNB_POOL_HOST, $null, 'Tls12', $false)\n\
        if ($tls.IsAuthenticated) { exit 0 } else { exit 3 }\n\
        } catch {\n\
        $cause = $_.Exception.GetBaseException()\n\
        if ($cause -is [Security.Authentication.AuthenticationException]) { exit 3 } else { exit 4 }\n\
        }";
    let windows = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    let status = std::process::Command::new(
        std::path::PathBuf::from(windows).join(r"System32\WindowsPowerShell\v1.0\powershell.exe"),
    )
    .args(["-NoProfile", "-NonInteractive", "-Command", SCRIPT])
    .env("GPUBNB_POOL_HOST", &endpoint.host)
    .env("GPUBNB_POOL_PORT", endpoint.port.to_string())
    .creation_flags(CREATE_NO_WINDOW)
    .status()
    .map_err(|_| "mining_pool_tls_probe_unavailable")?;
    match status.code() {
        Some(0) => Ok(()),
        Some(3) => Err("mining_pool_certificate_refused"),
        _ => Err("mining_pool_tls_probe_unavailable"),
    }
}

/// Fail-closed: no certificate check is written for the other systems yet.
#[cfg(not(target_os = "windows"))]
fn verify_certificate(_endpoint: &MiningPoolEndpoint) -> Result<(), &'static str> {
    Err("mining_pool_tls_probe_unavailable")
}

fn resolve_addresses(endpoint: &MiningPoolEndpoint) -> Result<Vec<SocketAddr>, &'static str> {
    let addresses = (endpoint.host.as_str(), endpoint.port)
        .to_socket_addrs()
        .map_err(|_| "mining_pool_dns_unverified")?
        .take(MAX_RESOLVED_ADDRESSES)
        .collect::<Vec<_>>();
    if addresses.is_empty() {
        return Err("mining_pool_dns_unverified");
    }
    Ok(addresses)
}
