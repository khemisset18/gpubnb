import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { checkPayoutAddress } from '../src/mining-address-policy.js';
import {
  GPUBNB_MINING_COMMISSION_PERCENT,
  MINING_PROFILE_CATALOG,
  isMiningProfileApproved,
  miningProfileFeeDisclosure,
} from '../src/mining-profile-catalog.js';

const XMR = '44AFFq5kSiGBoZ4NMDwYtN18obc8AemS33DBLWs3H7otXft3XjrpDtQGv7SqSsaBYBb98uNbr2VBBEt7f2wfn3RVGQBEP3A';

describe('mining payout address policy', () => {
  it('accepts well-formed addresses of the right network', () => {
    assert.equal(checkPayoutAddress('XMR', XMR).valid, true);
    assert.equal(checkPayoutAddress('ETC', '0x52908400098527886E0F7030069857D2E4169EE7').valid, true);
    assert.equal(checkPayoutAddress('CFX', 'cfx:aak2rra2njvd77ezwjvx04kkds9fzagfe6ku8scz91').valid, true);
  });

  it('verifies the Base58Check checksum of Ravencoin addresses', () => {
    // Version byte 60 with a valid double-SHA-256 checksum, built from a zero hash160.
    const valid = 'R9HC5WtHbpoa51NCUAz86XLCmGTbkf45NT';
    const result = checkPayoutAddress('RVN', valid);
    assert.equal(result.valid, true);
    assert.equal(result.checksumVerified, true);
    const tampered = `${valid.slice(0, -1)}${valid.endsWith('t') ? 'u' : 't'}`;
    assert.equal(checkPayoutAddress('RVN', tampered).valid, false);
    assert.equal(checkPayoutAddress('RVN', '1BoatSLRHtKNngkdXEeobR76b53LETtpyT').valid, false);
  });

  it('refuses empty, foreign and unknown-network addresses', () => {
    assert.equal(checkPayoutAddress('XMR', '').reason, 'empty');
    assert.equal(checkPayoutAddress('XMR', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq').reason, 'wrong_format');
    assert.equal(checkPayoutAddress('BTC', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq').reason, 'unknown_cryptocurrency');
  });

  it('knows the address format of every enabled profile coin', () => {
    for (const profile of MINING_PROFILE_CATALOG.filter((p) => p.enabled)) {
      assert.notEqual(checkPayoutAddress(profile.cryptocurrency, 'x').reason, 'unknown_cryptocurrency', profile.id);
    }
  });
});

describe('mining fee and honesty disclosure', () => {
  it('GPUbnb takes no commission and every miner fee is disclosed', () => {
    assert.equal(GPUBNB_MINING_COMMISSION_PERCENT, 0);
    for (const profile of MINING_PROFILE_CATALOG) {
      const disclosure = miningProfileFeeDisclosure(profile.id);
      assert.ok(disclosure, profile.id);
      assert.equal(disclosure.gpubnbCommissionPercent, 0);
      assert.ok(disclosure.minerDevFeePercent >= 0, profile.id);
      assert.ok(disclosure.minerLicense.length > 0, profile.id);
    }
  });

  it('a retired profile (coin no longer mineable or wrong algorithm) can never be approved', () => {
    assert.equal(isMiningProfileApproved('lolminer_flux_zelhash', 'GPU', 'NVIDIA'), false);
    for (const profile of MINING_PROFILE_CATALOG.filter((p) => p.retiredReason)) {
      assert.equal(profile.enabled, false, profile.id);
    }
  });

  it('flags ASIC-dominated networks offered on GPU', () => {
    assert.equal(miningProfileFeeDisclosure('lolminer_blake3')?.asicDominated, true);
    assert.equal(miningProfileFeeDisclosure('lolminer_etchash')?.asicDominated, true);
  });
});
