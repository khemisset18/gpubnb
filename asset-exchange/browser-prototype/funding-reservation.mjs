// Laboratory funding-intent journal. It does NOT initiate requests to a
// wallet, broadcast transactions, or establish that a payment was made.
// A caller-owned AES-GCM key must come from an independently recovered vault.
// It is never stored, exported, derived or transmitted here.
const ID = /^[a-f0-9]{32}$/;
const ROLE = /^[a-f0-9]{32}-(alice|bob)$/;
const HASH = /^[a-f0-9]{64}$/;
const MAX_RECORDS = 4096;
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", {fatal:true});
const require = (condition, code) => {if (!condition) throw new ReservationFault(code);};
export class ReservationFault extends Error {
  constructor(code) {super(code); this.name="ReservationFault"; this.code=code;}
}
const validRevision = n => Number.isSafeInteger(n) && n >= 1;
const keys = (value, wanted) => value && typeof value === "object" && !Array.isArray(value)
  && Object.keys(value).sort().join(",") === wanted;

function validate(state) {
  require(keys(state,"records,version") && state.version === 1 && Array.isArray(state.records)
    && state.records.length <= MAX_RECORDS, "corrupt");
  const distinct = new Set();
  for (const r of state.records) {
    require(keys(r, "intent,operation,reportedTxid") && typeof r.operation === "string" && ROLE.test(r.operation)
      && typeof r.intent === "string" && HASH.test(r.intent)
      && (r.reportedTxid === null || (typeof r.reportedTxid === "string" && HASH.test(r.reportedTxid)))
      && !distinct.has(r.operation), "corrupt");
    distinct.add(r.operation);
  }
  return state;
}
const aad = (identity,revision) => encoder.encode("gpubnb-funding-reservation-v1\n" + identity + "\n" + revision);

export function createFundingReservation({storage,identity,key}) {
  require(globalThis.isSecureContext !== false && globalThis.crypto?.subtle, "unsupported");
  require(typeof identity === "string" && ID.test(identity) && storage
    && typeof storage.read === "function" && typeof storage.commit === "function"
    && typeof storage.initialize === "function", "invalid-storage");
  require(key?.type === "secret" && key.extractable === false && key.algorithm?.name === "AES-GCM"
    && key.algorithm.length === 256 && key.usages.includes("encrypt") && key.usages.includes("decrypt"),
  "invalid-key");
  async function seal(state,revision) {
    validate(state);
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const cipher = new Uint8Array(await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:aad(identity,revision),tagLength:128},
      key,encoder.encode(JSON.stringify(state))));
    const envelope = new Uint8Array(12+cipher.length);
    envelope.set(iv); envelope.set(cipher,12);
    return envelope;
  }
  async function open(row) {
    require(row?.identity === identity && validRevision(row.revision)
      && row.payload instanceof Uint8Array && row.payload.length >= 29, "corrupt");
    try {
      const plain = await crypto.subtle.decrypt({name:"AES-GCM",iv:row.payload.slice(0,12),
        additionalData:aad(identity,row.revision),tagLength:128},key,row.payload.slice(12));
      return validate(JSON.parse(decoder.decode(plain)));
    } catch {throw new ReservationFault("corrupt");}
  }
  const input = (operation,intent) => {
    require(typeof operation === "string" && ROLE.test(operation)
      && typeof intent === "string" && HASH.test(intent),"invalid-operation");
  };
  async function save(row,state) {
    require(row.revision < Number.MAX_SAFE_INTEGER,"revision-exhausted");
    return storage.commit(identity,row.revision,await seal(state,row.revision+1));
  }
  return Object.freeze({
    // Only the owner of the recovery flow can decide that this identity has
    // never had another journal. A missing database is not proof of that.
    async initializeNew() {
      const state={version:1,records:[]};
      const row=await storage.initialize(identity,await seal(state,1));
      await open(row);
    },
    async read(operation) {
      require(typeof operation === "string" && ROLE.test(operation),"invalid-operation");
      const state=await open(await storage.read(identity));
      const found=state.records.find(r=>r.operation===operation);
      return found ? Object.freeze({...found}) : null;
    },
    async reserve(operation,intent) {
      input(operation,intent);
      const row=await storage.read(identity), state=await open(row);
      require(!state.records.some(r=>r.operation===operation),"already-reserved");
      require(state.records.length<MAX_RECORDS,"journal-full");
      state.records.push({operation,intent,reportedTxid:null});
      // Await durable CAS commit before the caller can consider exposing the
      // wallet prompt. A conflicting tab does not obtain a reservation.
      const saved=await save(row,state);
      const recovered=await open(saved);
      require(saved.revision===row.revision+1 && recovered.records.some(r=>r.operation===operation && r.intent===intent),"corrupt");
      return Object.freeze({operation,intent});
    },
    async noteReportedTransaction(operation,intent,txid) {
      input(operation,intent);
      require(typeof txid === "string" && HASH.test(txid),"invalid-transaction");
      const row=await storage.read(identity), state=await open(row);
      const record=state.records.find(r=>r.operation===operation);
      require(record && record.intent===intent,"unknown-intent");
      require(record.reportedTxid===null || record.reportedTxid===txid,"transaction-conflict");
      if (record.reportedTxid===null) {
        record.reportedTxid=txid;
        await open(await save(row,state));
      }
      // An ID reported by a wallet has not been confirmed on-chain. No path
      // clears the reservation, even when a result was lost or refused.
      return Object.freeze({...record});
    },
  });
}
