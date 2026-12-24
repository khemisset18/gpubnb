import test from "node:test";
import assert from "node:assert/strict";
import { createUnsignedOffer, offerDigestHex } from "../../core/src/index.mjs";
import { createOfferService } from "../src/offer-service.mjs";

const actorMaker = { subject: "maker:test:001", sessionId: "session-maker-001", authnMethod: "EXCHANGE_SESSION" };
const fixtureRequestId = (label) => `fixture-${label}-request-0001`;
const actorTaker = { subject: "taker:test:001", sessionId: "session-taker-001", authnMethod: "EXCHANGE_SESSION" };

const rawOffer = {
  offerId: "offer-00000001",
  deploymentId: "ae-test-01",
  maker: actorMaker.subject,
  giveAsset: { chainId: "bitcoin", networkId: "regtest", assetType: "NATIVE", assetId: "BTC_NATIVE", decimals: 8 },
  giveAmountAtomic: "100000000",
  wantAsset: { chainId: "litecoin", networkId: "regtest", assetType: "NATIVE", assetId: "LTC_NATIVE", decimals: 8 },
  wantAmountAtomic: "2500000000",
  expiryUnixMs: 5000,
  nonce: "ABCDEFGHIJKLMNOP",
  policyEpoch: 7,
  feePolicy: {
    policyId: "default-taker-v1",
    version: 1,
    rateBps: 35,
    payerRole: "TAKER",
    feeAssetKey: "bitcoin|regtest|NATIVE|BTC_NATIVE|8",
    recipient: "treasury:test"
  }
};

function fakeRepository() {
  const calls = [];
  return {
    calls,
    async insertOfferAtomic(input) { calls.push(["insert", input]); return { status: "OPEN", offerId: input.offer.offerId }; },
    async getOfferById(offerId) {
      calls.push(["get", offerId]);
      const offer = createUnsignedOffer(rawOffer);
      return {
        offerId,
        makerSubject: actorMaker.subject,
        state: "OPEN",
        offerHash: offerDigestHex(offer),
        policyEpoch: offer.policyEpoch,
        giveAssetKey: offer.giveAssetKey,
        wantAssetKey: offer.wantAssetKey
      };
    },
    async cancelOfferAtomic(input) { calls.push(["cancel", input]); return { status: "CANCELLED", offerId: input.offerId }; },
    async acceptOfferAtomic(input) { calls.push(["accept", input]); return { status: "CONSUMED", tradeId: input.acceptance.tradeId }; }
  };
}

function service(repo, overrides = {}) {
  return createOfferService({
    repository: repo,
    verifyOfferSignature: async () => true,
    verifyAcceptanceSignature: async () => true,
    verifyCancellationSignature: async () => true,
    deploymentId: "ae-test-01",
    now: () => 1000,
    ...overrides
  });
}

test("publishing requires maker object authorization and verified signature", async () => {
  const repo = fakeRepository();
  const svc = service(repo);

  await assert.rejects(() => svc.publishOffer({
    actor: { ...actorMaker, subject: "other:test:001" },
    offer: createUnsignedOffer(rawOffer),
    signature: "sig",
    idempotencyKey: fixtureRequestId("publish-denied")
  }));

  const rejecting = service(repo, { verifyOfferSignature: async () => false });
  await assert.rejects(() => rejecting.publishOffer({
    actor: actorMaker,
    offer: createUnsignedOffer(rawOffer),
    signature: "sig",
    idempotencyKey: fixtureRequestId("publish-badsig")
  }));

  const result = await svc.publishOffer({
    actor: actorMaker,
    offer: createUnsignedOffer(rawOffer),
    signature: "sig",
    idempotencyKey: fixtureRequestId("publish-good")
  });
  assert.equal(result.status, "OPEN");
});

test("expired publication retry reaches atomic persistence for durable idempotency", async () => {
  const repo = fakeRepository();
  const svc = service(repo, { now: () => { throw new Error("publication retry must not need an application clock"); } });
  const result = await svc.publishOffer({
    actor: actorMaker,
    offer: createUnsignedOffer(rawOffer),
    signature: "sig",
    idempotencyKey: fixtureRequestId("publish-expired-retry")
  });
  assert.equal(result.status, "OPEN");
  assert.equal(repo.calls.filter(([name]) => name === "insert").length, 1);
});

test("expired new publication is refused by the atomic repository", async () => {
  const repo = fakeRepository();
  repo.insertOfferAtomic = async (input) => {
    repo.calls.push(["insert", input]);
    const error = new Error("cannot publish expired offer");
    error.code = "OFFER_EXPIRED";
    throw error;
  };
  const svc = service(repo, { now: () => 6000 });
  await assert.rejects(() => svc.publishOffer({
    actor: actorMaker,
    offer: createUnsignedOffer(rawOffer),
    signature: "sig",
    idempotencyKey: fixtureRequestId("publish-expired-new")
  }), error => error.code === "OFFER_EXPIRED");
  assert.equal(repo.calls.filter(([name]) => name === "insert").length, 1);
});

test("cancel requires stored maker identity and verified signed cancellation intent", async () => {
  const repo = fakeRepository();
  const svc = service(repo);
  const offer = createUnsignedOffer(rawOffer);
  const cancellation = {
    offerId: offer.offerId,
    deploymentId: offer.deploymentId,
    maker: actorMaker.subject,
    offerHash: offerDigestHex(offer),
    cancelledAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "cancelNonce000001",
    policyEpoch: offer.policyEpoch
  };

  await assert.rejects(() => svc.cancelOffer({
    actor: actorTaker,
    cancellation,
    signature: "sig",
    idempotencyKey: fixtureRequestId("cancel-denied")
  }));

  const rejecting = service(repo, { verifyCancellationSignature: async () => false });
  await assert.rejects(() => rejecting.cancelOffer({
    actor: actorMaker,
    cancellation,
    signature: "sig",
    idempotencyKey: fixtureRequestId("cancel-badsig")
  }));

  const result = await svc.cancelOffer({
    actor: actorMaker,
    cancellation,
    signature: "sig",
    idempotencyKey: fixtureRequestId("cancel-good")
  });
  assert.equal(result.status, "CANCELLED");
  const call = repo.calls.find(([name]) => name === "cancel");
  assert.equal(call[1].cancellation.offerHash, offerDigestHex(offer));
  assert.match(call[1].cancellationHash, /^[0-9a-f]{64}$/);
});

test("cancel rejects hash, epoch, deployment, timestamp and expiry mismatch before mutation", async () => {
  const repo = fakeRepository();
  const svc = service(repo, { maxClockSkewMs: 50 });
  const offer = createUnsignedOffer(rawOffer);
  const baseCancellation = {
    offerId: offer.offerId,
    deploymentId: offer.deploymentId,
    maker: actorMaker.subject,
    offerHash: offerDigestHex(offer),
    cancelledAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "cancelNonce000001",
    policyEpoch: offer.policyEpoch
  };

  for (const patch of [
    { offerHash: "b".repeat(64) },
    { policyEpoch: offer.policyEpoch + 1 },
    { deploymentId: "ae-other-01" },
    { cancelledAtUnixMs: 1100 },
    { cancelledAtUnixMs: 900, expiryUnixMs: 1000 }
  ]) {
    await assert.rejects(() => svc.cancelOffer({
      actor: actorMaker,
      cancellation: { ...baseCancellation, ...patch },
      signature: "sig",
      idempotencyKey: fixtureRequestId("cancel-mismatch")
    }));
  }

  assert.equal(repo.calls.filter(([name]) => name === "cancel").length, 0);
});

test("cancelled offer permits only a durable exact cancellation retry after expiry", async () => {
  const repo = fakeRepository();
  const offer = createUnsignedOffer(rawOffer);
  const cancellation = {
    offerId: offer.offerId,
    deploymentId: offer.deploymentId,
    maker: actorMaker.subject,
    offerHash: offerDigestHex(offer),
    cancelledAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "cancelNonce000001",
    policyEpoch: offer.policyEpoch
  };
  repo.getOfferById = async (offerId) => ({
    offerId,
    makerSubject: actorMaker.subject,
    state: "CANCELLED",
    offerHash: offerDigestHex(offer),
    policyEpoch: offer.policyEpoch
  });
  const expectedKey = fixtureRequestId("cancel-durable-retry");
  repo.cancelOfferAtomic = async (input) => {
    repo.calls.push(["cancel", input]);
    if (input.idempotencyKey !== expectedKey) {
      const error = new Error("idempotency replay cancellation identity mismatch");
      error.code = "IDEMPOTENCY_REPLAY_MISMATCH";
      throw error;
    }
    return { status: "CANCELLED", offerId: input.cancellation.offerId };
  };
  const svc = service(repo, { now: () => { throw new Error("cancellation retry must not need an application clock"); } });

  const result = await svc.cancelOffer({
    actor: actorMaker,
    cancellation,
    signature: "sig",
    idempotencyKey: expectedKey
  });
  assert.equal(result.status, "CANCELLED");
  await assert.rejects(() => svc.cancelOffer({
    actor: actorMaker,
    cancellation,
    signature: "sig",
    idempotencyKey: fixtureRequestId("cancel-different-retry")
  }), error => error.code === "IDEMPOTENCY_REPLAY_MISMATCH");
  assert.equal(repo.calls.filter(([name]) => name === "cancel").length, 2);
});

test("an expired open-offer cancellation is still refused before persistence", async () => {
  const repo = fakeRepository();
  const offer = createUnsignedOffer(rawOffer);
  const svc = service(repo, { now: () => 3000 });
  await assert.rejects(() => svc.cancelOffer({
    actor: actorMaker,
    cancellation: {
      offerId: offer.offerId,
      deploymentId: offer.deploymentId,
      maker: actorMaker.subject,
      offerHash: offerDigestHex(offer),
      cancelledAtUnixMs: 1000,
      expiryUnixMs: 2000,
      nonce: "cancelNonce000001",
      policyEpoch: offer.policyEpoch
    },
    signature: "sig",
    idempotencyKey: fixtureRequestId("cancel-expired-new")
  }), error => error.code === "CANCEL_EXPIRED");
  assert.equal(repo.calls.filter(([name]) => name === "cancel").length, 0);
});

test("acceptance binds taker, offer hash and policy epoch for atomic repository verification", async () => {
  const repo = fakeRepository();
  const svc = service(repo);
  const offer = createUnsignedOffer(rawOffer);

  const acceptance = {
    offerId: offer.offerId,
    tradeId: "trade-00000001",
    deploymentId: "ae-test-01",
    taker: actorTaker.subject,
    offerHash: offerDigestHex(offer),
    acceptedAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "QRSTUVWXYZabcdef",
    policyEpoch: offer.policyEpoch
  };

  const result = await svc.acceptOffer({
    actor: actorTaker,
    acceptance,
    signature: "sig",
    idempotencyKey: fixtureRequestId("accept-good")
  });

  assert.equal(result.status, "CONSUMED");
  const call = repo.calls.find(([name]) => name === "accept");
  assert.equal(call[1].acceptance.offerHash, offerDigestHex(offer));
  assert.equal(call[1].acceptance.policyEpoch, 7);
});

test("consumed non-PRL offers reach the atomic repository for durable idempotent replay", async () => {
  const repo = fakeRepository();
  const offer = createUnsignedOffer(rawOffer);
  repo.getOfferById = async (offerId) => ({
    offerId,
    makerSubject: actorMaker.subject,
    state: "CONSUMED",
    offerHash: offerDigestHex(offer),
    policyEpoch: offer.policyEpoch,
    giveAssetKey: offer.giveAssetKey,
    wantAssetKey: offer.wantAssetKey
  });
  const svc = service(repo, { now: () => { throw new Error("acceptance retry must not need an application clock"); } });
  const acceptance = {
    offerId: offer.offerId,
    tradeId: "trade-00000001",
    deploymentId: "ae-test-01",
    taker: actorTaker.subject,
    offerHash: offerDigestHex(offer),
    acceptedAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "QRSTUVWXYZabcdef",
    policyEpoch: offer.policyEpoch
  };

  const result = await svc.acceptOffer({
    actor: actorTaker,
    acceptance,
    signature: "sig",
    idempotencyKey: fixtureRequestId("accept-durable-replay")
  });

  assert.deepEqual(result, { status: "CONSUMED", tradeId: acceptance.tradeId });
  assert.equal(repo.calls.filter(([name]) => name === "accept").length, 1);
});

test("acceptance rejects wrong actor and invalid signature before repository mutation", async () => {
  const repo = fakeRepository();
  const offer = createUnsignedOffer(rawOffer);
  const acceptance = {
    offerId: offer.offerId,
    tradeId: "trade-00000001",
    deploymentId: "ae-test-01",
    taker: actorTaker.subject,
    offerHash: offerDigestHex(offer),
    acceptedAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "QRSTUVWXYZabcdef",
    policyEpoch: offer.policyEpoch
  };

  const svc = service(repo);
  await assert.rejects(() => svc.acceptOffer({
    actor: actorMaker,
    acceptance,
    signature: "sig",
    idempotencyKey: fixtureRequestId("accept-wrongactor")
  }));

  const rejecting = service(repo, { verifyAcceptanceSignature: async () => false });
  await assert.rejects(() => rejecting.acceptOffer({
    actor: actorTaker,
    acceptance,
    signature: "sig",
    idempotencyKey: fixtureRequestId("accept-badsig")
  }));

  assert.equal(repo.calls.filter(([name]) => name === "accept").length, 0);
});

test("cross-deployment replay is rejected before persistence", async () => {
  const repo = fakeRepository();
  const svc = service(repo);
  const offer = createUnsignedOffer(rawOffer);
  const acceptance = {
    offerId: offer.offerId,
    tradeId: "trade-00000009",
    deploymentId: "ae-other-01",
    taker: actorTaker.subject,
    offerHash: offerDigestHex(offer),
    acceptedAtUnixMs: 1000,
    expiryUnixMs: 2000,
    nonce: "deploymentReplay01",
    policyEpoch: offer.policyEpoch
  };
  await assert.rejects(() => svc.acceptOffer({
    actor: actorTaker,
    acceptance,
    signature: "sig",
    idempotencyKey: fixtureRequestId("accept-replay")
  }));
  assert.equal(repo.calls.filter(([name]) => name === "accept").length, 0);
});

test("acceptance timestamp cannot be far in the future", async () => {
  const repo = fakeRepository();
  const svc = service(repo, { maxClockSkewMs: 100 });
  const offer = createUnsignedOffer(rawOffer);
  const acceptance = {
    offerId: offer.offerId,
    tradeId: "trade-00000010",
    deploymentId: "ae-test-01",
    taker: actorTaker.subject,
    offerHash: offerDigestHex(offer),
    acceptedAtUnixMs: 1200,
    expiryUnixMs: 2200,
    nonce: "futureTimestamp01",
    policyEpoch: offer.policyEpoch
  };
  await assert.rejects(() => svc.acceptOffer({
    actor: actorTaker,
    acceptance,
    signature: "sig",
    idempotencyKey: fixtureRequestId("accept-future")
  }));
});

test("DIRECT_ONLY: an unavailable pair or a real-money network is refused before any signature check or write", async () => {
  const native = (chainId, networkId = "regtest") => ({ chainId, networkId, assetType: "NATIVE", assetId: `${chainId}_NATIVE`, decimals: 8 });
  const cases = [
    [native("dogecoin"), native("monero"), "PAIR_NOT_DIRECT"],
    [native("monero"), native("bitcoin-cash"), "PAIR_NOT_DIRECT"],
    [native("bitcoin"), native("solana"), "PAIR_NOT_DIRECT"],
    [native("bitcoin", "mainnet"), native("litecoin", "mainnet"), "OFFER_NETWORK"]
  ];
  for (const [giveAsset, wantAsset, code] of cases) {
    const repo = fakeRepository();
    let verified = 0;
    const svc = service(repo, { verifyOfferSignature: async () => { verified += 1; return true; } });
    await assert.rejects(() => svc.publishOffer({ actor: actorMaker, offer: createUnsignedOffer({ ...rawOffer, giveAsset, wantAsset }),
      signature: "sig", idempotencyKey: fixtureRequestId("direct") }), (error) => error.code === code);
    assert.equal(verified, 0);
    assert.equal(repo.calls.length, 0);
  }
  assert.throws(() => service(fakeRepository(), { testEnvironment: "MAINNET" }), /unknown test environment/);
  assert.equal(service(fakeRepository()).routing.policy, "DIRECT_ONLY");
});

test("DIRECT_ONLY: an offer stored before the policy cannot be accepted", async () => {
  const repo = fakeRepository();
  const stored = repo.getOfferById;
  repo.getOfferById = async (id) => ({ ...await stored(id), wantAssetKey: "monero|regtest|NATIVE|XMR_NATIVE|12",
    giveAssetKey: "dogecoin|regtest|NATIVE|DOGE_NATIVE|8" });
  const offer = createUnsignedOffer(rawOffer);
  await assert.rejects(() => service(repo).acceptOffer({ actor: actorTaker, signature: "sig", idempotencyKey: fixtureRequestId("stored"),
    acceptance: { tradeId: "trade-00000001", offerId: offer.offerId, deploymentId: "ae-test-01", taker: actorTaker.subject,
      offerHash: offerDigestHex(offer), acceptedAtUnixMs: 1000, expiryUnixMs: 5000, nonce: "ABCDEFGHIJKLMNOP", policyEpoch: 7 } }),
  (error) => error.code === "PAIR_NOT_DIRECT");
  assert.ok(repo.calls.every(([name]) => name === "get"));
});
