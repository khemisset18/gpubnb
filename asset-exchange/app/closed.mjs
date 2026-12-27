// Coins ("solana") and pairs ("dogecoin+solana") closed by the owner of the site while a problem is looked into. It only
// stops what is new: nobody can open anything here, change a running swap, or touch a coin.
export const readClosed = (text) => [...new Set(String(text ?? "").toLowerCase().split(/[\s,;]+/).filter(Boolean).map((x) => x.split("+").sort().join("+")))].slice(0, 60);
export const isClosed = (closed, a, b) => (Array.isArray(closed) ? closed : []).some((x) => x === "all" || x === a || x === b || x === [a, b].sort().join("+"));
