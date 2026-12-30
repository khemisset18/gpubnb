// Outside wallets (MetaMask, Trust Wallet, Phantom, Rabby...) for the exchange page. Test networks, unless the program of
// this computer was opened for real coins: the page then says so before any wallet is connected (useRealNetworks).
// Finds them with the public standards: EIP-6963 for Ethereum, Wallet Standard for Solana. Pearl has no standard: two wallets
// with public code are known by the object they put in the page (Keshi: window.keshi, Oyster: window.pearl), real coins only. It never asks for a recovery
// phrase or a key, keeps nothing on disk, and signs nothing by itself: the wallet shows and confirms every request.
// A wallet names itself, and any extension can take the name of another: a name is shown, never trusted.
(function (root) {
  "use strict";
  const TEST = { ethereum: { id: "0xaa36a7", name: "Sepolia" }, solana: { id: "solana:devnet", name: "Devnet" } };
  const REAL = { ethereum: { id: "0x1", name: "Ethereum" }, solana: { id: "solana:mainnet", name: "Solana" }, pearl: { id: "mainnet", name: "Pearl" } };
  // What this file can do, not what was tried with a real wallet. 1 connection, 2 address, 3 ordinary payment, 4 swap signature, 5 settlement and refund, 6 recovery.
  const LEVELS = { ethereum: 4, solana: 4, pearl: 3 };
  const WORDS = { 4001: "Vous avez refusé dans le portefeuille.", 4100: "Le portefeuille n'a pas autorisé cette page.",
    4200: "Ce portefeuille ne sait pas le faire.", 4900: "Le portefeuille est déconnecté.", "-32002": "Une demande attend déjà dans le portefeuille : ouvrez-le." };
  const EVM = /^0x[0-9a-fA-F]{40}$/;
  // Match agent/destination.py for native mainnet payout and refund scripts.
  // Only public addresses enter this function. Never send them to the shared book.
  async function nativeScript(chain, input) {
    if (typeof input !== "string") return null;
    const text = input.trim();
    if (chain === "dogecoin" || chain === "zcash") {
      const zec = chain === "zcash";
      if (zec ? !/^t[13][1-9A-HJ-NP-Za-km-z]{33}$/.test(text) : !/^[DA9][1-9A-HJ-NP-Za-km-z]{33}$/.test(text)) return null;
      const digits = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
      let n = 0n;
      for (const c of text) n = n * 58n + BigInt(digits.indexOf(c));
      const hex = n.toString(16);
      const prefixes = zec ? ["1cb8","1cbd"] : ["1e","16"];
      const prefix = hex.slice(0,zec ? 4 : 2);
      if (hex.length !== (zec ? 52 : 50) || !prefixes.includes(prefix)) return null;
      const sha = bytes => crypto.subtle.digest("SHA-256", bytes);
      const check = webHex(await sha(await sha(Uint8Array.from(hex.slice(0,-8).match(/../g), b => parseInt(b,16)))));
      if (check.slice(0,8) !== hex.slice(-8)) return null;
      const hash = hex.slice(-48,-8);
      return prefix === prefixes[0] ? "76a914" + hash + "88ac" : "a914" + hash + "87";
    }
    return witnessScript(chain,text);
  }
  const webHex = bytes => Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2,"0")).join("");
  function witnessScript(chain,text) {
    const pearl = chain === "pearl";
    if (typeof text !== "string" || (pearl ? !/^prl1p[0-9a-z]{58}$/.test(text) :
        chain !== "litecoin" || !/^ltc1[0-9a-z]{39,59}$/i.test(text)) ||
        (text !== text.toLowerCase() && text !== text.toUpperCase())) return null;
    const data = [...text.toLowerCase().slice(4)].map(c => "qpzry9x8gf2tvdw0s3jn54khce6mua7l".indexOf(c));
    const version = data[0];
    if (data.includes(-1) || version > 1) return null;
    // Bech32 / Bech32m, expanded HRP "ltc" or "prl".
    const gen = [0x3b6a57b2,0x26508e6d,0x1ea119fa,0x3d4233dd,0x2a1462b3];
    let mod = 1;
    for (const v of [3,3,3,0,...(pearl ? [16,18,12] : [12,20,3]),...data]) {
      const top = mod >>> 25;
      mod = ((mod & 0x1ffffff) << 5) ^ v;
      for (let i=0; i<5; i++) if ((top >>> i) & 1) mod ^= gen[i];
    }
    if (mod !== (version ? 0x2bc830a3 : 1)) return null;
    const bits = data.slice(1,-6).map(v => v.toString(2).padStart(5,"0")).join("");
    const size = Math.floor(bits.length / 8);
    if (!(size === 32 || (size === 20 && version === 0)) ||
        bits.length % 8 >= 5 || bits.slice(size*8).includes("1")) return null;
    const program = bits.match(/.{8}/g).map(b => parseInt(b,2));
    return webHex([version ? 81 : 0, size, ...program]);
  }
  const validPearl = value => Boolean(witnessScript("pearl", value));
  const SOL = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
  // The only contract call ever asked for: lock(hash, claimer, refunder, time) of the swap contract. No approval, no token.
  const DEPOSIT = /^0x799f212b[0-9a-f]{256}$/;
  const ICON = /^data:image\/(png|jpeg|gif|webp|svg\+xml)[;,]/;

  const ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  const SURE = new Set([4001, 4100, 4200]); // answers that mean: nothing was signed

  class WalletError extends Error {}
  const need = (ok, text) => { if (!ok) throw new WalletError(text); };
  const plain = (text, most = 40) => String(text ?? "").replace(/[^\p{L}\p{N} ._()-]/gu, "").trim().slice(0, most) || "Portefeuille sans nom";
  async function told(work, payment) { // a wallet's own text is never shown: it could say anything
    try { return await work(); } catch (error) {
      if (error instanceof WalletError) throw error;
      const code = WORDS[error?.code] ? error.code : payment ? 0 : /reject|denied|cancel/i.test(String(error?.message)) ? 4001 : /connect first|only after you click|invalid payment/i.test(String(error?.message)) ? 4100 : 0;
      throw Object.assign(new WalletError(WORDS[code] ?? (payment ? "Réponse peu claire. Regardez l'historique du portefeuille avant de recommencer." : "Le portefeuille n'a pas répondu correctement.")), { code });
    }
  }

  function bytes32(text) { // base58, 32 bytes exactly
    let value = 0n;
    need(SOL.test(text), "Adresse Solana incorrecte.");
    for (const c of text) value = value * 58n + BigInt(ALPHABET.indexOf(c));
    const zeros = /^1*/.exec(text)[0].length;
    const hex = value.toString(16);
    const body = value === 0n ? [] : (hex.length % 2 ? `0${hex}` : hex).match(/../g).map((x) => Number.parseInt(x, 16));
    need(zeros + body.length === 32, "Adresse Solana incorrecte.");
    return [...Array(zeros).fill(0), ...body];
  }
  // One ordinary transfer and nothing else, unsigned: payer, receiver, System program. `recent` is a block of the right
  // network, so the same bytes are worth nothing on another network.
  function solanaTransfer(from, to, amount, recent) {
    need(from !== to && amount < 2n ** 64n, "Montant ou adresse incorrects.");
    const number = Array.from({ length: 8 }, (_, i) => Number((amount >> BigInt(8 * i)) & 255n));
    return new Uint8Array([1, ...Array(64).fill(0), 1, 0, 1, 3, ...bytes32(from), ...bytes32(to), ...Array(32).fill(0), ...bytes32(recent), 1, 2, 2, 0, 1, 12, 2, 0, 0, 0, ...number]);
  }

  // The deposit of a swap, prepared and half signed by the program of this computer. Read again here: this wallet is the
  // payer, exactly the amount on the screen leaves it, and there is nothing else in it that takes coins from it.
  function solanaDeposit(text, from, amount) {
    need(typeof text === "string" && /^[A-Za-z0-9+/]{400,900}={0,2}$/.test(text), "Dépôt illisible.");
    const b = Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
    const at = 129; // two signatures, the first one empty
    const same = (start, list) => list.every((x, i) => b[start + i] === x);
    const calls = at + 4 + 6 * 32 + 32;
    const transfer = calls + 1 + 8 + 12;
    const number = Array.from({ length: 8 }, (_, i) => Number((amount >> BigInt(8 * i)) & 255n));
    need(b[0] === 2 && b.slice(1, 65).every((x) => x === 0) && same(at, [2, 0, 3, 6]) && same(at + 4, bytes32(from)) && same(at + 4 + 128, Array(32).fill(0))
      && same(at + 4 + 96, bytes32("ComputeBudget111111111111111111111111111111")) && same(calls, [4, 3, 0, 5, 2]) && same(calls + 9, [3, 0, 9, 3])
      && same(transfer, [4, 2, 0, 1, 12, 2, 0, 0, 0, ...number]) && same(transfer + 17, [5, 3, 1, 2, 4, 81, 0]) && b.length === transfer + 17 + 6 + 81,
    "Ce dépôt n'est pas celui de l'écran. Rien n'a été demandé à votre portefeuille.");
    return b;
  }

  function create(target, changed = () => {}) {
    let NETWORKS = TEST;
    const useRealNetworks = (on) => { // never under a wallet that is already connected
      const wanted = on === true ? REAL : TEST;
      if (wanted === NETWORKS) return;
      need(sessions.size === 0, "Déconnectez d'abord vos portefeuilles.");
      NETWORKS = wanted;
    };
    const found = new Map(); // key -> { key, chain, name, icon, provider | wallet }
    const sessions = new Map(); // key -> session
    const add = (entry) => { if (!found.has(entry.key) && found.size < 40) { found.set(entry.key, entry); changed(); } };

    target.addEventListener("eip6963:announceProvider", (event) => {
      const { info, provider } = event.detail ?? {};
      if (typeof provider?.request !== "function" || typeof info?.uuid !== "string") return;
      if ([...found.values()].some((w) => w.provider === provider)) return;
      add({ key: `ethereum:${info.uuid.slice(0, 64)}`, chain: "ethereum", name: plain(info.name), icon: ICON.test(info.icon) ? info.icon : null, provider });
    });
    const register = (...wallets) => {
      for (const wallet of wallets) {
        const f = wallet?.features ?? {};
        if (!wallet?.chains?.some?.((c) => String(c).startsWith("solana:")) || typeof f["standard:connect"]?.connect !== "function") continue;
        add({ key: `solana:${plain(wallet.name)}`, chain: "solana", name: plain(wallet.name), icon: ICON.test(wallet.icon) ? wallet.icon : null, wallet });
      }
      return () => {};
    };
    target.addEventListener("wallet-standard:register-wallet", (event) => { if (typeof event.detail === "function") event.detail({ register }); });

    // The same few questions for both Pearl wallets. Amounts are in the smallest unit (8 decimals).
    const decimal = (v) => `${v / 100_000_000n}.${String(v % 100_000_000n).padStart(8, "0")}`;
    function findPearl() {
      const { keshi, pearl } = target;
      if (keshi?.isKeshi && typeof keshi.sendPayment === "function") add({ key: "pearl:keshi", chain: "pearl", name: "Keshi", icon: null, talk: {
        connect: () => keshi.connect(), accounts: () => keshi.getAccounts(), network: () => keshi.getNetwork(), pay: (to, amount) => keshi.sendPayment(to, decimal(amount)), forget: () => keshi.disconnect?.() } });
      if (pearl?.isOyster && typeof pearl.sendPRL === "function") add({ key: "pearl:oyster", chain: "pearl", name: "Oyster", icon: null, talk: {
        connect: () => pearl.requestAccounts(), accounts: () => pearl.getAccounts(), network: () => pearl.getNetwork(), pay: (to, amount) => pearl.sendPRL(to, String(amount)),
        on: (name, act) => { pearl.on?.(name, act); return () => pearl.removeListener?.(name, act); } } });
    }

    function detectWallets() {
      if (NETWORKS.pearl) findPearl();
      target.dispatchEvent(new target.Event("eip6963:requestProvider"));
      target.dispatchEvent(new target.CustomEvent("wallet-standard:app-ready", { detail: { register } }));
      // Trust's in-app browser may inject a provider without announcing it.
      const eth = target.ethereum;
      const candidates = Array.isArray(eth?.providers) ? [...eth.providers.slice(0, 40), eth] : [eth];
      const trust = candidates.find((p) => (p?.isTrust || p?.isTrustWallet) && typeof p.request === "function");
      if (trust && ![...found.values()].some((w) => w.provider === trust)) {
        add({ key: "trust:injected", chain: "ethereum", name: "Trust Wallet", icon: null, provider: trust });
      }
      return [...found.values()].filter((w) => NETWORKS[w.chain]).map(({ key, chain, name, icon }) => ({ key, chain, name, icon, connected: sessions.has(key) }));
    }

    // Each change of account or network gives a new number: what was prepared with the old one is refused.
    function moved(session, change) { Object.assign(session, change); session.turn += 1; changed(); }
    function open(key) {
      const session = sessions.get(key);
      need(session?.address, "Ce portefeuille n'est plus connecté.");
      return session;
    }

    async function connectWallet(key) {
      const entry = found.get(key);
      need(entry, "Portefeuille introuvable. Est-il installé et ouvert ?");
      if (sessions.has(key)) disconnectWallet(key);
      const session = { key, chain: entry.chain, name: entry.name, address: null, network: null, turn: 0, off: [] };
      if (entry.chain === "ethereum") {
        const p = entry.provider;
        const accounts = await told(() => p.request({ method: "eth_requestAccounts" }));
        need(EVM.test(accounts?.[0]), "Le portefeuille n'a donné aucune adresse Ethereum.");
        session.address = accounts[0];
        session.network = String(await told(() => p.request({ method: "eth_chainId" }))).toLowerCase();
        const on = (name, act) => { if (typeof p.on === "function") { p.on(name, act); session.off.push(() => p.removeListener?.(name, act)); } };
        on("accountsChanged", (list) => moved(session, { address: EVM.test(list?.[0]) ? list[0] : null }));
        on("chainChanged", (id) => moved(session, { network: String(id).toLowerCase() }));
        on("disconnect", () => moved(session, { network: null }));
      } else if (entry.chain === "pearl") {
        need(NETWORKS.pearl, "Le PRL ne se connecte qu'en argent réel.");
        const { talk } = entry;
        await told(() => talk.connect());
        const accounts = await told(() => talk.accounts());
        need(validPearl(accounts?.[0]), "Le portefeuille n'a donné aucune adresse Pearl du réseau réel.");
        Object.assign(session, { address: accounts[0], network: String(await told(() => talk.network())) });
        if (talk.on) session.off.push(talk.on("accountsChanged", (list) => moved(session, { address: validPearl(list?.[0]) ? list[0] : null })), talk.on("networkChanged", (id) => moved(session, { network: String(id) })));
      } else {
        const f = entry.wallet.features;
        const { accounts } = await told(() => f["standard:connect"].connect());
        const usable = (list) => list?.find?.((a) => SOL.test(a.address) && a.chains?.some?.((c) => String(c).startsWith("solana:")));
        const take = (account) => ({ address: account?.address ?? null, network: account?.chains.includes(NETWORKS.solana.id) ? NETWORKS.solana.id : null });
        need(usable(accounts), "Le portefeuille n'a donné aucune adresse Solana.");
        Object.assign(session, take(usable(accounts)));
        const off = f["standard:events"]?.on?.("change", (change) => { if (change.accounts) moved(session, take(usable(change.accounts))); });
        if (typeof off === "function") session.off.push(off);
      }
      sessions.set(key, session);
      changed();
      return view(session);
    }

    function disconnectWallet(key) {
      const session = sessions.get(key);
      if (!session) return;
      sessions.delete(key);
      session.off.forEach((off) => { try { off(); } catch { /* the wallet is gone */ } });
      moved(session, { address: null, network: null });
      const entry = found.get(key);
      // Best effort: not every wallet can forget a page by itself.
      if (entry.chain === "ethereum") entry.provider.request({ method: "wallet_revokePermissions", params: [{ eth_accounts: {} }] })?.catch?.(() => {});
      else if (entry.chain === "pearl") Promise.resolve().then(() => entry.talk.forget?.()).catch(() => {});
      else entry.wallet.features["standard:disconnect"]?.disconnect?.()?.catch?.(() => {});
    }

    const goodNetwork = (session) => session.network === NETWORKS[session.chain].id;
    const view = (s) => ({ key: s.key, chain: s.chain, name: s.name, address: s.address, network: s.network, turn: s.turn,
      expected: NETWORKS[s.chain].name, ready: Boolean(s.address) && goodNetwork(s), level: LEVELS[s.chain] });
    const getSessions = () => [...sessions.values()].map(view);

    async function getBalance(key) { // null: the wallet does not say it, and it is never invented
      const session = open(key);
      if (session.chain !== "ethereum" || !goodNetwork(session)) return null;
      const turn = session.turn;
      const value = await told(() => found.get(key).provider.request({ method: "eth_getBalance", params: [session.address, "latest"] }));
      need(/^0x[0-9a-f]+$/i.test(value) && session.turn === turn, "Solde illisible.");
      return BigInt(value);
    }

    async function useTestNetwork(key) {
      const session = open(key);
      need(session.chain === "ethereum", `Choisissez vous-même le réseau ${NETWORKS[session.chain].name} dans le portefeuille.`);
      await told(() => found.get(key).provider.request({ method: "wallet_switchEthereumChain", params: [{ chainId: NETWORKS.ethereum.id }] }));
      const now = String(await told(() => found.get(key).provider.request({ method: "eth_chainId" }))).toLowerCase();
      if (now !== session.network) moved(session, { network: now });
      need(goodNetwork(session), "Le portefeuille est resté sur un autre réseau.");
      return view(session);
    }

    // An ordinary payment. `turn` is the number shown to the user with the summary they accepted.
    const paying = new Set();
    async function sendPayment(key, { to, amount, turn, recent, data, deposit, beforePrompt }) {
      const session = open(key);
      need(session.turn === turn, "Le compte ou le réseau a changé. Vérifiez de nouveau avant d'envoyer.");
      need(typeof amount === "bigint" && amount > 0n, "Montant incorrect.");
      need(!paying.has(key), "Une demande attend déjà dans le portefeuille.");
      const signed = async (work) => { // without a clear refusal, the payment may have left: the caller must not offer it again
        beforePrompt?.();
        try { return await told(work, true); } catch (error) { error.unsure = !SURE.has(error.code); throw error; }
      };
      if (session.chain === "solana") {
        need(goodNetwork(session), `Choisissez le réseau ${NETWORKS.solana.name} dans le portefeuille.`);
        const { wallet } = found.get(key);
        const send = wallet.features["solana:signAndSendTransaction"]?.signAndSendTransaction;
        need(typeof send === "function", "Ce portefeuille ne sait pas envoyer depuis cette page. Copiez l'adresse.");
        const account = wallet.accounts?.find?.((a) => a.address === session.address);
        need(account, "Le compte a changé. Vérifiez de nouveau avant d'envoyer.");
        const transaction = deposit === undefined ? solanaTransfer(session.address, to, amount, recent) : solanaDeposit(deposit, session.address, amount);
        paying.add(key);
        try {
          const [done] = await signed(() => send({ account, transaction, chain: NETWORKS.solana.id }));
          if (done?.signature?.length !== 64) throw Object.assign(new WalletError("Réponse illisible. Regardez l'historique du portefeuille avant de recommencer."), { unsure: true });
          return Array.from(done.signature, (x) => x.toString(16).padStart(2, "0")).join("");
        } finally { paying.delete(key); }
      }
      if (session.chain === "pearl") {
        need(validPearl(to), "Adresse Pearl incorrecte.");
        paying.add(key);
        try {
          const { talk } = found.get(key);
          const [network, accounts] = await told(() => Promise.all([talk.network(), talk.accounts()])); // asked again now: Keshi announces no change
          need(network === NETWORKS.pearl.id, "Mauvais réseau : choisissez le réseau réel (mainnet) dans le portefeuille.");
          need(accounts?.[0] === session.address && session.turn === turn, "Le compte a changé. Reconnectez ce portefeuille.");
          const done = await signed(() => talk.pay(to, amount));
          const id = typeof done === "string" ? done : done?.txid;
          if (!/^[0-9a-f]{64}$/i.test(id)) throw Object.assign(new WalletError("Réponse illisible. Regardez l'historique du portefeuille avant de recommencer."), { unsure: true });
          return id;
        } finally { paying.delete(key); }
      }
      need(EVM.test(to), "Adresse Ethereum incorrecte.");
      need(data === undefined || DEPOSIT.test(data), "Cette demande n'est pas un dépôt d'échange.");
      paying.add(key);
      try {
        const p = found.get(key).provider;
        // Asked again now: an event may be late.
        const [network, accounts] = await told(() => Promise.all([p.request({ method: "eth_chainId" }), p.request({ method: "eth_accounts" })]));
        need(String(network).toLowerCase() === NETWORKS.ethereum.id, `Mauvais réseau : seul ${NETWORKS.ethereum.name} est accepté.`);
        need(String(accounts?.[0]).toLowerCase() === session.address?.toLowerCase() && session.turn === turn, "Le compte a changé. Vérifiez de nouveau avant d'envoyer.");
        const id = await signed(() => p.request({ method: "eth_sendTransaction", params: [{ from: session.address, to, value: `0x${amount.toString(16)}`, chainId: NETWORKS.ethereum.id, ...(data && { data }) }] }));
        if (!/^0x[0-9a-f]{64}$/i.test(id)) throw Object.assign(new WalletError("Réponse illisible. Regardez l'historique du portefeuille avant de recommencer."), { unsure: true });
        return id;
      } finally { paying.delete(key); }
    }

    return { detectWallets, connectWallet, disconnectWallet, getSessions, getBalance, useTestNetwork, useRealNetworks, sendPayment };
  }
  // No API for payments, balance queries, signing or network changes on the public page.
  function createReader(target, changed) {
    const client = create(target, changed);
    client.useRealNetworks(true);
    const { detectWallets, connectWallet, disconnectWallet, getSessions } = client;
    return Object.freeze({ detectWallets, connectWallet, disconnectWallet, getSessions });
  }
  root.GPUbnbWallets = { nativeScript, createReader, create, WalletError, NETWORKS: TEST, LEVELS };
})(globalThis);
