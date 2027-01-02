import test from "node:test";
import assert from "node:assert/strict";
import {verifyGuardianCoverage} from "./guardian-receipts.mjs";
const name = "ab".repeat(16) + "-bob", packageHash = "cd".repeat(32), profile = "lab";
const bytes = new TextEncoder();
const hex = raw => Buffer.from(raw).toString("hex");

async function fixture(host) {
  // Synthetic, temporary key only. No user wallet or guardian credentials.
  const key = await crypto.subtle.generateKey("Ed25519", true, ["sign", "verify"]);
  const identity = hex(await crypto.subtle.exportKey("raw", key.publicKey));
  async function signed(question, changes = {}) {
    const body = {version: 1, guardian: identity, name, package: packageHash,
      status: "active", age: 0, problem: null, nonce: question.nonce, profile, ...changes};
    const sorted = Object.fromEntries(Object.keys(body).sort().map(k => [k, body[k]]));
    const signature = await crypto.subtle.sign("Ed25519", key.privateKey,
      bytes.encode("gpubnb-guard-receipt-v1\n" + JSON.stringify(sorted)));
    return {receipt: {body, sig: hex(signature)}};
  }
  return {endpoint: "https://" + host + ".example", identity, ask: signed, signed};
}
const a = await fixture("first"), b = await fixture("second");
const check = (guardians = [a,b], settings = {}) => verifyGuardianCoverage({guardians, name, packageHash, profile, ...settings});
const failed = (promise, code) => assert.rejects(promise, error => error.code === code);

test("two independently signed fresh receipts for exact swap and package", async () => {
  const result = await check();
  assert.equal(result.isFresh(), true);
  assert.deepEqual(result.guardians, [a.identity,b.identity]);
  assert.equal(result.packageHash, packageHash);
});

test("reject one guardian, duplicate key, duplicate host, loopback and non-TLS", async () => {
  await failed(check([a]), "two-guardians-required");
  await failed(check([a,{...b,identity:a.identity}]), "duplicate-guardian");
  await failed(check([a,{...b,endpoint:a.endpoint + ":444"}]), "duplicate-guardian");
  await failed(check([a,{...b,endpoint:"https://127.0.0.2"}]), "loopback-guardian");
  await failed(check([a,{...b,endpoint:"http://second.example"}]), "invalid-guardian");
});

test("reject active receipt reporting a problem, an old receipt and terminal state", async () => {
  for (const change of [{problem:"offline"}, {age:60}, {status:"over"}, {age:-1}, {age:1.5}]) {
    await failed(check([a,{...b,ask:q=>b.signed(q,change)}]), "guardian-not-active");
  }
  await failed(check([a,{...b,ask:q=>b.signed(q,{age:59})}]), "receipt-expired");
});

test("reject another profile, swap, package or nonce and replay", async () => {
  for (const change of [{name:"ef".repeat(16)+"-bob"}, {package:"ff".repeat(32)}, {profile:"main-private"},
    {nonce:"aa".repeat(16)}, {guardian:a.identity}]) {
    await failed(check([a,{...b,ask:q=>b.signed(q,change)}]), "receipt-mismatch");
  }
  const captured = await b.signed({nonce:"11".repeat(16)});
  await failed(check([a,{...b,ask:()=>captured}]), "receipt-mismatch");
});

test("reject corrupted or forged signature", async () => {
  await failed(check([a,{...b,ask:async q=>{
    const answer=await b.signed(q);
    answer.receipt.sig=(answer.receipt.sig.startsWith("00")?"01":"00")+answer.receipt.sig.slice(2);
    return answer;
  }}]), "invalid-signature");
  await failed(check([a,{...b,ask:q=>a.signed(q,{guardian:b.identity})}]), "invalid-signature");
});

test("unresponsive guardian rejects, no authorization remains", async () => {
  let aborted = false;
  await failed(check([a,{...b,ask:(_,signal)=>new Promise(resolve=>{
    signal.addEventListener("abort",()=>{aborted=true;resolve(null);},{once:true});
  })}], {timeoutMs:75}), "guardian-timeout");
  assert.equal(aborted,true);
});

test("verify receipts from the real Python Keeper across the process boundary", async () => {
  const {spawn} = await import("node:child_process");
  const {fileURLToPath} = await import("node:url");
  const {createInterface} = await import("node:readline");
  const {once} = await import("node:events");
  const helper = fileURLToPath(new URL("./test_receipt_fixture.py", import.meta.url));
  const child = spawn("python3",["-u",helper],{stdio:["pipe","pipe","inherit"]});
  const exit = once(child,"exit");
  const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  async function read() {
    const line=await lines.next();
    assert.equal(line.done,false,"Python Keeper exited");
    return JSON.parse(line.value);
  }
  try {
    const known=await read();
    let queue=Promise.resolve();
    const pythonGuardians=known.identities.map((identity,i)=>({
      endpoint:"https://python"+i+".example",identity,
      ask:question=>{
        const pending=queue.then(async()=>{
          child.stdin.write(JSON.stringify({guardian:i,question})+"\n");
          return read();
        });
        queue=pending.catch(()=>{});
        return pending;
      },
    }));
    const result=await check(pythonGuardians,{packageHash:known.hash});
    assert.equal(result.isFresh(),true);
    assert.deepEqual(result.guardians,known.identities);
  } finally {
    child.stdin.end();
    assert.deepEqual(await exit,[0,null]);
  }
});
