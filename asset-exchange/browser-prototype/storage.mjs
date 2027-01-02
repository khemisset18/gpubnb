// Experimental browser storage for exchange state. The caller must supply
// an authenticated, encrypted snapshot. This module does not handle keys,
// encryption, payments, network access, or recovery after storage deletion.
const DATABASE = "gpubnb-exchange-browser-prototype-v1";
const STORE = "snapshots";
const KEY = "active";
const MAX_BYTES = 16 * 1024 * 1024;
const validIdentity = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
const validRevision = value => Number.isSafeInteger(value) && value >= 1;
const validPayload = value => value instanceof ArrayBuffer && value.byteLength > 0 && value.byteLength <= MAX_BYTES;

export class StorageFault extends Error {
  constructor(code) {
    super(code);
    this.name = "StorageFault";
    this.code = code;
  }
}

function bytesOf(value) {
  if (!(value instanceof Uint8Array) || !value.byteLength || value.byteLength > MAX_BYTES)
    throw new StorageFault("invalid-payload");
  return new Uint8Array(value).buffer;
}

function validate(row) {
  if (!row || row.format !== 1 || !validIdentity(row.identity) ||
      !validRevision(row.revision) || !validPayload(row.payload))
    throw new StorageFault("corrupt");
  return row;
}

function outward(row) {
  return { identity: row.identity, revision: row.revision, payload: new Uint8Array(row.payload) };
}

export async function openExchangeStorage() {
  if (globalThis.isSecureContext !== true || !globalThis.indexedDB)
    throw new StorageFault("unsupported");
  const db = await new Promise((resolve, reject) => {
    let abandoned = false;
    const request = indexedDB.open(DATABASE, 1);
    request.onupgradeneeded = event => {
      if (event.oldVersion === 0) request.result.createObjectStore(STORE);
    };
    request.onblocked = () => {
      abandoned = true;
      reject(new StorageFault("blocked"));
    };
    request.onerror = () => reject(new StorageFault("unavailable"));
    request.onsuccess = () => {
      if (abandoned) request.result.close();
      else resolve(request.result);
    };
  });
  let closed = false;
  const close = () => { closed = true; db.close(); };
  db.onversionchange = close;
  db.onclose = () => { closed = true; };

  // Use one read/write transaction for both comparison and mutation. Other
  // tabs cannot interleave writes to this object store. Resolve only after
  // the transaction completes, never on a put request's success alone.
  function transaction(write, operate) {
    return new Promise((resolve, reject) => {
      if (closed) return reject(new StorageFault("closed"));
      let tx;
      try {
        tx = write ? db.transaction(STORE, "readwrite", { durability: "strict" }) :
          db.transaction(STORE, "readonly");
      } catch {
        return reject(new StorageFault("unavailable"));
      }
      if (write && tx.durability !== "strict") {
        tx.abort();
        return reject(new StorageFault("strict-durability-unavailable"));
      }
      let result, failure;
      tx.oncomplete = () => resolve(result);
      tx.onabort = () => reject(failure || new StorageFault("aborted"));
      const store = tx.objectStore(STORE);
      const request = store.get(KEY);
      request.onsuccess = () => {
        try {
          result = operate(request.result, store);
        } catch (error) {
          failure = error instanceof StorageFault ? error : new StorageFault("unavailable");
          tx.abort();
        }
      };
    });
  }

  const checkedIdentity = identity => {
    if (!validIdentity(identity)) throw new StorageFault("invalid-identity");
    return identity;
  };
  function existing(row, identity) {
    if (row === undefined) throw new StorageFault("missing");
    validate(row);
    if (row.identity !== identity) throw new StorageFault("identity-mismatch");
    return row;
  }

  return Object.freeze({
    close,
    async read(identity) {
      checkedIdentity(identity);
      return transaction(false, row => outward(existing(row, identity)));
    },
    // Explicit, one-time creation only. Never implicitly reset an existing
    // snapshot, even if it is corrupt. A missing database is not proof that
    // this user's previous exchange state never existed.
    async initialize(identity, sealed) {
      checkedIdentity(identity);
      const payload = bytesOf(sealed);
      return transaction(true, (row, store) => {
        if (row !== undefined) throw new StorageFault("already-initialized");
        const next = { format: 1, identity, revision: 1, payload };
        store.add(next, KEY);
        return outward(next);
      });
    },
    async commit(identity, expectedRevision, sealed) {
      checkedIdentity(identity);
      if (!validRevision(expectedRevision)) throw new StorageFault("invalid-revision");
      const payload = bytesOf(sealed);
      return transaction(true, (row, store) => {
        existing(row, identity);
        if (row.revision !== expectedRevision) throw new StorageFault("revision-conflict");
        if (row.revision === Number.MAX_SAFE_INTEGER) throw new StorageFault("revision-exhausted");
        const next = { format: 1, identity, revision: row.revision + 1, payload };
        store.put(next, KEY);
        return outward(next);
      });
    },
  });
}
