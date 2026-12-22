"""One BTC/XMR adaptor-signature swap on public TEST networks: Bitcoin Signet and Monero Stagenet, through BasicSwap.

    gpubnb_public_xmr_swap.py <work dir> <config.json>      run from a BasicSwap checkout; run again to resume

Alice leads with BTC, Bob follows with XMR. Two swaps run together:
  settle: both are paid;
  refund: Bob stops after Alice's lock, Alice takes her BTC back after 8 blocks.

BasicSwap knows neither Signet nor Stagenet. It runs here in its private-network mode, for its own Particl messages,
with only the address formats of the two coins replaced. Its swap code is not changed. Both networks are checked
first, and a main network is always refused.

config.json: {"btcDatadir", "btcCookie", "btcRpcPort", "btcGenesis", "xmrHost", "xmrPort", "xmrWallet"}; xmrWallet is a funded Stagenet wallet
without password, copied for Bob.

Route: with "route": {"from": "txid:vout", "amount": sats} in config.json, only the settle swap runs, and Alice's BTC is
exactly that coin of the Signet wallet: the BTC she received in an earlier swap (PRL -> BTC -> XMR). Its wallets are
named route_* instead of bsx_*, and are unloaded at the end so that the other runners find one wallet again.
"""
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

WORK, CONFIG = Path(sys.argv[1]).resolve(), json.loads(Path(sys.argv[2]).read_text())
os.environ["TEST_DIR"] = str(WORK / "nodes")

import basicswap.config as cfg  # noqa: E402
from basicswap.basicswap import BasicSwap  # noqa: E402
from basicswap.basicswap_util import BidStates, DebugTypes, SwapTypes, TxLockTypes  # noqa: E402
from basicswap.bin.run import startDaemon, startXmrWalletDaemon  # noqa: E402
from basicswap.chainparams import Coins, chainparams  # noqa: E402
from basicswap.interface.xmr.xmr import XMRInterface  # noqa: E402
from basicswap.rpc import callrpc  # noqa: E402
from basicswap.rpc_xmr import callrpc_xmr, make_xmr_rpc2_func  # noqa: E402
from basicswap.util import BalanceError, TemporaryError  # noqa: E402
from basicswap.util.address import toWIF  # noqa: E402
from coincurve.keys import PrivateKey  # noqa: E402
from tests.basicswap import test_xmr as bench  # noqa: E402
from tests.basicswap.util.common import callrpc_cli, stopDaemons, waitForRPC  # noqa: E402

NODES = WORK / "nodes"
WALLET_PORT = bench.XMR_BASE_WALLET_RPC_PORT
AMOUNT, RATE = 120_000, 2 * 10**12  # 0.0012 BTC for 0.0024 XMR: each swap needs its own unlocked Stagenet coin
REFUND_BLOCKS = 8
ROUTE = CONFIG.get("route")
PREFIX = "bsx_"
if ROUTE:
    AMOUNT = int(ROUTE["amount"])
MNEMONICS = (["abandon baby cabbage dad eager fabric gadget habit ice kangaroo lab absorb"], None)
DONE = {
    "settle": ({BidStates.SWAP_COMPLETED}, {BidStates.SWAP_COMPLETED}),
    "refund": ({BidStates.XMR_SWAP_FAILED_REFUNDED},
               {BidStates.BID_STALLED_FOR_TEST, BidStates.XMR_SWAP_FAILED, BidStates.XMR_SWAP_FAILED_NOTHING_TO_RECOVER}),
}
if ROUTE:
    DONE = {"settle": DONE["settle"]}
stop = threading.Event()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def log(**row):
    with open(WORK / "public-log.jsonl", "a") as out:
        out.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **row}) + "\n")


def btc_cookie():
    return Path(CONFIG["btcCookie"]).read_text().strip()


def btc(method, *params, wallet=None):
    return callrpc(CONFIG["btcRpcPort"], btc_cookie(), method, list(params), wallet)


def xmr_info():
    return make_xmr_rpc2_func(CONFIG["xmrPort"], None, host=CONFIG["xmrHost"])("get_info")


def xmr_height():
    """Only for the log: somebody else's Stagenet server sometimes drops the connection (22/12), the swap goes on."""
    try:
        return xmr_info()["height"]
    except (OSError, ValueError) as e:
        return f"unknown: {e}"


def check_networks():
    chain, genesis = btc("getblockchaininfo"), btc("getblockhash", 0)
    require(chain["chain"] == "signet" and genesis == CONFIG["btcGenesis"], f"BTC: {chain['chain']} refused, Signet only")
    tip = btc("getblockheader", chain["bestblockhash"])
    require(chain["blocks"] >= chain["headers"] and time.time() - tip["time"] < 3600, "BTC: node is not up to date")
    info = xmr_info()
    require(info["nettype"] == "stagenet" and not info["mainnet"], f"XMR: {info['nettype']} refused, Stagenet only")
    require(info["synchronized"], "XMR: node is not up to date")
    chainparams[Coins.BTC]["regtest"] |= {"hrp": "tb", "genesis_hash": genesis}
    chainparams[Coins.XMR]["regtest"] |= {"address_prefix": 24, "subaddress_prefix": 36}


def gentle_refresh():
    """The private-network mode refreshes wallets every second: too much for somebody else's server."""
    original = XMRInterface._openWallet

    def open_wallet(self, filename):
        original(self, filename)
        self.rpc_wallet("auto_refresh", {"enable": True, "period": 20})
    XMRInterface._openWallet = open_wallet


def start_particl(fresh):
    daemons = []
    for i in range(2):
        node_dir = bench.prepareDataDir(str(NODES), i, "particl.conf", "part_", num_nodes=2) or str(NODES / f"part_{i}")
        if fresh:
            callrpc_cli(cfg.PARTICL_BINDIR, node_dir, "regtest", "-wallet=bsx_wallet -legacy create", "particl-wallet")
        daemons.append(startDaemon(str(NODES / f"part_{i}"), cfg.PARTICL_BINDIR, cfg.PARTICLD))
    for i in range(2):
        rpc = bench.make_rpc_func(i)
        waitForRPC(rpc, stop)
        rpc("reservebalance", [True, 1000000])
        if fresh:
            rpc("extkeyimportmaster", MNEMONICS[i] or [rpc("mnemonic", ["new"])["master"]])
            rpc("walletsettings", ["stakingoptions", {"stakecombinethreshold": 100, "stakesplitthreshold": 200}])
    bench.callnoderpc(0, "reservebalance", [False])  # only one node makes blocks
    return daemons


def start_monero(fresh):
    daemons = []
    for i in range(2):
        wallets = NODES / f"xmr_{i}" / "wallets"
        if fresh:
            wallets.mkdir(parents=True, mode=0o700)
            if i == 1:
                for suffix in ("", ".keys"):
                    shutil.copy2(CONFIG["xmrWallet"] + suffix, wallets / ("testwallet" + suffix))
        node_dir = str(wallets.parent)
        daemons.append(startXmrWalletDaemon(node_dir, cfg.XMR_BINDIR, cfg.XMR_WALLET_RPC, opts=[
            "--stagenet", f"--daemon-address={CONFIG['xmrHost']}:{CONFIG['xmrPort']}", "--untrusted-daemon", "--no-dns",
            "--rpc-bind-ip=127.0.0.1", f"--rpc-bind-port={WALLET_PORT + i}", f"--wallet-dir={wallets}",
            f"--log-file={node_dir}/wallet.log", f"--rpc-login=test{i}:test_pass{i}",
            f"--shared-ringdb-dir={node_dir}/shared-ringdb", "--allow-mismatched-daemon-version"]))
        auth = (f"test{i}", f"test_pass{i}")
        bench.waitForXMRWallet(i, auth)
        if fresh and i == 0:
            callrpc_xmr(WALLET_PORT + i, "create_wallet", {"filename": "testwallet", "language": "English"}, auth=auth)
        else:
            callrpc_xmr(WALLET_PORT + i, "open_wallet", {"filename": "testwallet"}, auth=auth)
    return daemons


def start_clients(fresh, particl):
    settings = [NODES / f"basicswap_{i}" / cfg.CONFIG_FILENAME for i in range(2)]
    if fresh:
        key = PrivateKey()
        for i in range(2):
            bench.prepare_swapclient_dir(str(NODES), i, toWIF(bench.PREFIX_SECRET_KEY_REGTEST, key.secret),
                                         key.public_key.format().hex(), {Coins.XMR})
    clients = []
    for i, path in enumerate(settings):
        s = json.loads(path.read_text())
        user, password = btc_cookie().split(":", 1)
        s["chainclients"]["bitcoin"] |= {
            "rpcport": CONFIG["btcRpcPort"], "rpcuser": user, "rpcpassword": password, "datadir": CONFIG["btcDatadir"],
            "blocks_confirmed": 2, "wallet_name": f"{PREFIX}{i}", "watch_wallet_name": f"{PREFIX}watch_{i}"}
        if ROUTE:  # its private-network minimum is 0.001 BTC, twice the main network one: the route brings less
            s["chainclients"]["bitcoin"]["min_amount"] = 0.0005
        s["chainclients"]["monero"] |= {"rpchost": CONFIG["xmrHost"], "rpcport": CONFIG["xmrPort"], "blocks_confirmed": 3}
        s |= {"check_progress_seconds": 10, "check_watched_seconds": 20, "check_xmr_swaps_seconds": 10}
        path.write_text(json.dumps(s, indent=4))
        loaded = btc("listwallets")
        for name, watch in ((f"{PREFIX}{i}", False), (f"{PREFIX}watch_{i}", True)):
            if fresh:
                btc("createwallet", name, watch, True, "", False, True)
            elif name not in loaded:
                btc("loadwallet", name)
        client = BasicSwap(str(path.parent), s, "regtest", log_name=f"BasicSwap{i}")
        clients.append(client)
        client.setDaemon(Coins.PART, particl[i])
        client.start()
        ci = client.ci(Coins.XMR)
        client.setStringKV("main_wallet_addr_" + ci.coin_name().lower(), ci.getMainWalletAddress())
        if fresh:
            client.ci(Coins.BTC).initialiseWallet(os.urandom(32))
    return clients


def purse_wallet():
    found = [w for w in btc("listwallets") if not w.startswith(("bsx_", "route_"))]
    require(len(found) == 1, f"one Signet wallet expected, found {found}")
    return found[0]


def fund_route():
    """The whole coin of the earlier swap goes to Alice, the fee taken from it: nothing else of the wallet is used."""
    wallet, (txid, vout) = purse_wallet(), ROUTE["from"].split(":")
    if btc("getbalances", wallet=f"{PREFIX}0")["mine"]["trusted"] > 0:
        return
    coin = btc("gettxout", txid, int(vout))
    require(coin is not None and coin["confirmations"] >= 1, f"route coin {ROUTE['from']} is not an unspent output")
    require(round(coin["value"] * 10**8) > AMOUNT + 5_000, "route coin too small for the amount and the fees")
    sent = btc("send", {btc("getnewaddress", wallet=f"{PREFIX}0"): coin["value"]}, None, "unset", 2,
               {"inputs": [{"txid": txid, "vout": int(vout)}], "add_inputs": False, "subtract_fee_from_outputs": [0]},
               wallet=wallet)
    log(event="alice funded by the route", source=ROUTE["from"], txid=sent["txid"])
    while btc("gettransaction", sent["txid"], wallet=wallet)["confirmations"] < 1:
        time.sleep(10)


def fund_alice():
    """Two coins, so that both swaps can start together."""
    if ROUTE:
        return fund_route()
    if btc("getbalances", wallet=f"{PREFIX}0")["mine"]["trusted"] >= 2 * 0.0017:
        return
    wallet = purse_wallet()
    outputs = {btc("getnewaddress", wallet=f"{PREFIX}0"): 0.0018 for _ in range(2)}
    txid = btc("sendmany", "", outputs, wallet=wallet)
    log(event="alice funded", txid=txid)
    while btc("gettransaction", txid, wallet=wallet)["confirmations"] < 1:
        time.sleep(10)


def wait_synced(clients):
    """A Stagenet wallet refreshes slowly through a public server: BasicSwap refuses to offer or bid until it is done."""
    while not stop.is_set():
        try:
            for client in clients:
                client.checkCoinsReady(Coins.BTC, Coins.XMR)
            return
        except TemporaryError as e:
            log(event="waiting", reason=str(e))
            time.sleep(30)


def post(alice, bob, mode):
    wait_synced((alice, bob))
    options = {"lock_type": TxLockTypes.SEQUENCE_LOCK_BLOCKS, "lock_value": REFUND_BLOCKS} if mode == "refund" else {}
    offer_id = alice.postOffer(Coins.BTC, Coins.XMR, AMOUNT, RATE, AMOUNT, SwapTypes.XMR_SWAP, **options)
    bench.wait_for_offer(stop, bob, offer_id, wait_for=120)
    bid_id = bob.postXmrBid(offer_id, AMOUNT)
    bench.wait_for_bid(stop, alice, bid_id, BidStates.BID_RECEIVED, wait_for=300)
    if mode == "refund":
        bob.setBidDebugInd(bid_id, DebugTypes.BID_STOP_AFTER_COIN_A_LOCK)
    alice.acceptBid(bid_id)
    return bid_id.hex()


def transactions(client, bid_id):
    bid, swap, *_ = client.getXmrBidAndOffer(bid_id, list_events=False)
    names = ("a_lock_tx_id", "a_lock_spend_tx_id", "a_lock_refund_tx_id", "a_lock_refund_spend_tx_id", "b_lock_tx_id")
    out = {n: getattr(swap, n).hex() for n in names if getattr(swap, n, None)}
    for leg in ("xmr_a_lock_tx", "xmr_a_lock_spend_tx", "xmr_a_lock_refund_tx", "xmr_a_lock_refund_spend_tx", "xmr_b_lock_tx"):
        tx = getattr(bid, leg, None)
        if tx and tx.txid:
            out[leg] = {"txid": tx.txid.hex(), "height": tx.chain_height,
                        "spend": tx.spend_txid.hex() if tx.spend_txid else None}
    return out


def swaps(clients):
    path, seen, result = WORK / "bids.json", {}, {}
    bids = json.loads(path.read_text()) if path.exists() else {}
    next_post = 0
    while len(result) < len(DONE):
        # The wallet may fund one lock with every coin it has: the next swap then waits for the change to confirm.
        for mode in [m for m in DONE if m not in bids and time.time() >= next_post]:
            try:
                bids[mode] = post(*clients, mode)
            except BalanceError as e:
                log(event="waiting", swap=mode, reason=str(e))
                next_post = time.time() + 120
                break
            path.write_text(json.dumps(bids))
            log(event="accepted", swap=mode, bid=bids[mode])
        for mode, bid in list(bids.items()):
            if mode in result:
                continue
            states = [BidStates(c.getBid(bytes.fromhex(bid)).state) for c in clients]
            if seen.get(mode) != states:
                seen[mode] = states
                log(swap=mode, alice=states[0].name, bob=states[1].name, btc=btc("getblockcount"), xmr=xmr_height())
            if all(s in good for s, good in zip(states, DONE[mode])):
                result[mode] = {"alice": states[0].name, "bob": states[1].name,
                                "seenByAlice": transactions(clients[0], bytes.fromhex(bid)),
                                "seenByBob": transactions(clients[1], bytes.fromhex(bid))}
                log(event="finished", swap=mode, **result[mode])
        time.sleep(10)
    return result


def main():
    global PREFIX
    WORK.mkdir(mode=0o700, exist_ok=True)
    if ROUTE:  # each run directory gets its own Signet wallets: those of an earlier route or attempt stay apart
        tag = WORK / "wallet-tag"
        if not tag.exists():
            tag.write_text(os.urandom(4).hex())
        PREFIX = f"route_{tag.read_text().strip()}_"
    NODES.mkdir(mode=0o700, exist_ok=True)
    check_networks()
    gentle_refresh()
    ready = WORK / "ready"
    fresh = not ready.exists()
    require(not fresh or not any(NODES.iterdir()), "a first start was interrupted: look at it before starting again")
    daemons, clients, worker = [], [], None

    def update():
        while not stop.is_set():
            for client in clients:
                client.update()
            stop.wait(1)
    try:
        particl = start_particl(fresh)
        daemons += particl
        daemons += start_monero(fresh)
        clients += start_clients(fresh, particl)
        ready.touch()
        worker = threading.Thread(target=update)
        worker.start()
        fund_alice()
        result = swaps(clients)
        (WORK / "result.json").write_text(json.dumps(result, indent=1))
        print(json.dumps({"result": {m: [r["alice"], r["bob"]] for m, r in result.items()}}), flush=True)
    except BaseException:
        traceback.print_exc()
        raise
    finally:
        stop.set()
        if worker:
            worker.join()
        for client in clients:
            client.finalise()
        stopDaemons(daemons)
        if ROUTE:  # the PRL/BTC runner wants the Signet wallet alone
            for name in [w for w in btc("listwallets") if w.startswith("route_")]:
                btc("unloadwallet", name)


if __name__ == "__main__":
    main()
