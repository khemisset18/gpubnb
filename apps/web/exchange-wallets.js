// Outside wallets (MetaMask, Trust Wallet, Phantom, Rabby...) for the exchange page. TEST NETWORKS ONLY.
// Finds them with the public standards: EIP-6963 for Ethereum, Wallet Standard for Solana. It never asks for a recovery
// phrase or a key, keeps nothing on disk, and signs nothing by itself: the wallet shows and confirms every request.
// A wallet names itself, and any extension can take the name of another: a name is shown, never trusted.
(function (root) {
  "use strict";
  const NETWORKS = { ethereum: { id: "0xaa36a7", name: "Sepolia" }, solana: { id: "solana:devnet", name: "Devnet" } };
  // What this file can do, not what was tried with a real wallet. 1 connection, 2 address, 3 ordinary payment, 4 swap signature, 5 settlement and refund, 6 recovery.
  const LEVELS = { ethereum: 3, solana: 2 };
  const WORDS = { 4001: "Vous avez refusé dans le portefeuille.", 4100: "Le portefeuille n'a pas autorisé cette page.",
    4200: "Ce portefeuille ne sait pas le faire.", 4900: "Le portefeuille est déconnecté.", "-32002": "Une demande attend déjà dans le portefeuille : ouvrez-le." };
  const EVM = /^0x[0-9a-fA-F]{40}$/;
  const SOL = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
  const ICON = /^data:image\/(png|jpeg|gif|webp|svg\+xml)[;,]/;

  class WalletError extends Error {}
  const need = (ok, text) => { if (!ok) throw new WalletError(text); };
  const plain = (text, most = 40) => String(text ?? "").replace(/[^\p{L}\p{N} ._()-]/gu, "").trim().slice(0, most) || "Portefeuille sans nom";
  async function told(work) { // a wallet's own text is never shown: it could say anything
    try { return await work(); } catch (error) {
      if (error instanceof WalletError) throw error;
      throw new WalletError(WORDS[error?.code] ?? (/reject|denied|cancel/i.test(String(error?.message)) ? WORDS[4001] : "Le portefeuille n'a pas répondu correctement."));
    }
  }

  function create(target, changed = () => {}) {
    const found = new Map(); // key -> { key, chain, name, icon, provider | wallet }
    const sessions = new Map(); // key -> session
    const add = (entry) => { if (!found.has(entry.key) && found.size < 40) { found.set(entry.key, entry); changed(); } };

    target.addEventListener("eip6963:announceProvider", (event) => {
      const { info, provider } = event.detail ?? {};
      if (typeof provider?.request !== "function" || typeof info?.uuid !== "string") return;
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

    function detectWallets() {
      target.dispatchEvent(new target.Event("eip6963:requestProvider"));
      target.dispatchEvent(new target.CustomEvent("wallet-standard:app-ready", { detail: { register } }));
      return [...found.values()].map(({ key, chain, name, icon }) => ({ key, chain, name, icon, connected: sessions.has(key) }));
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

    // An ordinary payment on the test network. `turn` is the number shown to the user with the summary they accepted.
    const paying = new Set();
    async function sendPayment(key, { to, amount, turn }) {
      const session = open(key);
      need(session.chain === "ethereum", "Envoi pas encore possible avec ce portefeuille.");
      need(session.turn === turn, "Le compte ou le réseau a changé. Vérifiez de nouveau avant d'envoyer.");
      need(EVM.test(to), "Adresse Ethereum incorrecte.");
      need(typeof amount === "bigint" && amount > 0n, "Montant incorrect.");
      need(!paying.has(key), "Une demande attend déjà dans le portefeuille.");
      paying.add(key);
      try {
        const p = found.get(key).provider;
        // Asked again now: an event may be late.
        const [network, accounts] = await told(() => Promise.all([p.request({ method: "eth_chainId" }), p.request({ method: "eth_accounts" })]));
        need(String(network).toLowerCase() === NETWORKS.ethereum.id, "Mauvais réseau : seul Sepolia est accepté.");
        need(String(accounts?.[0]).toLowerCase() === session.address?.toLowerCase() && session.turn === turn, "Le compte a changé. Vérifiez de nouveau avant d'envoyer.");
        const id = await told(() => p.request({ method: "eth_sendTransaction", params: [{ from: session.address, to, value: `0x${amount.toString(16)}`, chainId: NETWORKS.ethereum.id }] }));
        need(/^0x[0-9a-f]{64}$/i.test(id), "Réponse illisible. Regardez l'historique du portefeuille avant de recommencer.");
        return id;
      } finally { paying.delete(key); }
    }

    return { detectWallets, connectWallet, disconnectWallet, getSessions, getBalance, useTestNetwork, sendPayment };
  }
  root.GPUbnbWallets = { create, WalletError, NETWORKS, LEVELS };
})(globalThis);
