# One of the two computers of a test. TEST MODE, coins without value.
# Ubuntu (WSL) cannot be reached from another computer: this window passes the bytes, still encrypted, from the port 7443 of
# this PC to the program inside Ubuntu. It cannot read them. It stops with this window.
param([ValidateSet("pc1", "pc2")][string]$Role = "pc1", [string]$Reseau = "", [string]$Ecoute = "0.0.0.0", [int]$Port = 7443,
      [int]$Vers = 7442, [switch]$PontSeul)
$ErrorActionPreference = "Stop"
Add-Type -TypeDefinition @"
using System; using System.Net; using System.Net.Sockets; using System.Threading; using System.Threading.Tasks;
public static class Pont {
  static int open;
  // Home network only: nothing that comes from the Internet is answered, whatever the box or the firewall lets through.
  public static bool Near(IPAddress a) {
    if (IPAddress.IsLoopback(a)) return true;
    byte[] b = a.GetAddressBytes();
    return b.Length == 4 && (b[0] == 10 || (b[0] == 172 && b[1] >= 16 && b[1] < 32) || (b[0] == 192 && b[1] == 168));
  }
  public static void Start(string address, int port, int to) {
    TcpListener l = new TcpListener(IPAddress.Parse(address), port);
    l.Start();
    Task.Run(async () => { while (true) { TcpClient c = await l.AcceptTcpClientAsync(); Task ignored = Pass(c, to); } });
  }
  static async Task Pass(TcpClient c, int to) {
    if (Interlocked.Increment(ref open) > 200 || !Near(((IPEndPoint)c.Client.RemoteEndPoint).Address)) { c.Close(); Interlocked.Decrement(ref open); return; }
    try {
      using (c) using (TcpClient s = new TcpClient()) {
        await s.ConnectAsync("127.0.0.1", to);
        NetworkStream a = c.GetStream(), b = s.GetStream();
        await Task.WhenAny(Task.WhenAll(Half(a, b, s), Half(b, a, c)), Task.Delay(180000));
      }
    } catch (Exception) { } finally { Interlocked.Decrement(ref open); }
  }
  static async Task Half(NetworkStream from, NetworkStream to, TcpClient end) { await from.CopyToAsync(to); end.Client.Shutdown(SocketShutdown.Send); }
}
"@
try { [Pont]::Start($Ecoute, $Port, $Vers) } catch { Write-Host "Le port $Port est déjà pris : l'échange tourne peut-être déjà. Utilisez ARRETER."; exit 1 }
if ($PontSeul) { Write-Host "ready"; while ($true) { Start-Sleep 60 } }

$route = Get-NetRoute -DestinationPrefix "0.0.0.0/0" | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
$ip = if ($route) { (Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 | Select-Object -First 1).IPAddress }
if (-not $ip -or -not [Pont]::Near([Net.IPAddress]::Parse($ip))) { Write-Host "Ce PC n'est pas relié au réseau de la maison (câble ou Wi-Fi)."; exit 1 }
if ((Get-NetConnectionProfile -InterfaceIndex $route.InterfaceIndex).NetworkCategory -eq "Public") {
  Write-Host "Attention : Windows croit que ce réseau est PUBLIC et bloquera l'autre PC."
  Write-Host "Paramètres > Réseau et Internet > Propriétés de la connexion > Réseau PRIVÉ, puis relancez."
}
if (-not $Reseau) {
  Write-Host "1 = laboratoire : les 28 paires, réseaux privés du PC 1 (rapide)"
  Write-Host "2 = réseaux publics de test : Bitcoin Signet, Ethereum Sepolia, Solana Devnet (lent)"
  $Reseau = if ((Read-Host "Votre choix, le même sur les deux PC (1 ou 2)") -eq "2") { "public" } else { "labo" }
}
$app = Join-Path $PSScriptRoot "programme\asset-exchange\app"
if (-not (Test-Path $app)) { $app = Split-Path $PSScriptRoot }
wsl.exe -d Ubuntu --cd $app -e bash ./run.sh $Role $Reseau $ip
