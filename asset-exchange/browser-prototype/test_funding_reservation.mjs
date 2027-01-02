import test from "node:test";
import assert from "node:assert/strict";
import {createFundingReservation} from "./funding-reservation.mjs";
const identity="aa".repeat(16), operation="bb".repeat(16)+"-alice", intent="cc".repeat(32), txid="dd".repeat(32);
const key=await crypto.subtle.generateKey({name:"AES-GCM",length:256},false,["encrypt","decrypt"]);

// In-memory CAS fixture, not a test of real IndexedDB or physical persistence.
function fixture() {
  let row;
  let fail=false;
  const copy=()=>structuredClone(row);
  return {
    storage:{
      async initialize(id,payload) {
        if(row) throw Object.assign(new Error("already-initialized"),{code:"already-initialized"});
        row={identity:id,revision:1,payload};return copy();
      },
      async read() {
        if(!row) throw Object.assign(new Error("missing"),{code:"missing"});
        return copy();
      },
      async commit(id,revision,payload) {
        if(fail) throw Object.assign(new Error("aborted"),{code:"aborted"});
        if(!row || row.identity!==id || row.revision!==revision)
          throw Object.assign(new Error("revision-conflict"),{code:"revision-conflict"});
        row={identity:id,revision:revision+1,payload};return copy();
      },
    },
    fail:()=>{fail=true;},
    tamper:()=>{row.payload[20]^=1;},
    rollbackRevision:()=>{row.revision++;},
    remove:()=>{row=undefined;},
    copy,
  };
}
const journal=(f,k=key)=>createFundingReservation({storage:f.storage,identity,key:k});
const failed=(p,code)=>assert.rejects(p,error=>error.code===code);

test("two tabs reserve once; restart does not authorize a duplicate funding attempt",async()=>{
  const f=fixture(), a=journal(f), b=journal(f);
  await a.initializeNew();
  const results=await Promise.allSettled([a.reserve(operation,intent),b.reserve(operation,intent)]);
  assert.equal(results.filter(r=>r.status==="fulfilled").length,1);
  assert.equal(results.filter(r=>r.status==="rejected").length,1);
  const reopened=journal(f);
  assert.deepEqual(await reopened.read(operation),{operation,intent,reportedTxid:null});
  await failed(reopened.reserve(operation,intent),"already-reserved");
  await failed(reopened.reserve(operation,"ff".repeat(32)),"already-reserved");
  await failed(reopened.initializeNew(),"already-initialized");
});

test("reported transaction cannot change the intent, clear reservation or claim confirmation",async()=>{
  const f=fixture(), a=journal(f);
  await a.initializeNew();await a.reserve(operation,intent);
  await failed(a.noteReportedTransaction(operation,"ff".repeat(32),txid),"unknown-intent");
  const note=await a.noteReportedTransaction(operation,intent,txid);
  assert.deepEqual(note,{operation,intent,reportedTxid:txid});
  await failed(a.noteReportedTransaction(operation,intent,"ee".repeat(32)),"transaction-conflict");
  assert.deepEqual(await a.noteReportedTransaction(operation,intent,txid),note);
  await failed(a.reserve(operation,intent),"already-reserved");
});

test("failed durable commit does not return a reservation",async()=>{
  const f=fixture(), a=journal(f);
  await a.initializeNew();f.fail();
  await failed(a.reserve(operation,intent),"aborted");
  assert.equal(await a.read(operation),null);
});

test("corruption, wrong key, revision tampering and missing state all fail closed",async()=>{
  for(const damage of ["tamper","rollbackRevision","remove"]) {
    const f=fixture(), a=journal(f);
    await a.initializeNew();await a.reserve(operation,intent);
    f[damage]();
    await failed(a.reserve(operation,intent),damage==="remove"?"missing":"corrupt");
  }
  const f=fixture(),a=journal(f);await a.initializeNew();
  const other=await crypto.subtle.generateKey({name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
  await failed(journal(f,other).read(operation),"corrupt");
});
