import crypto, { type KeyObject } from 'node:crypto';
import bs58 from 'bs58';

import { assertDataPlaneReleaseQualified } from './data-plane-flags.js';

export interface P2pRendezvousRuntime {
  privateKey: KeyObject;
  publicKeyBase58: string;
}

function enabled(env: NodeJS.ProcessEnv): boolean {
  const raw=String(env.GPUBNB_P2P_RENDEZVOUS_ENABLED??'').trim().toLowerCase();
  if(['','0','false','off','no'].includes(raw))return false;
  if(!['1','true','on','yes'].includes(raw))throw new Error('GPUBNB_P2P_RENDEZVOUS_ENABLED_invalid_boolean');
  return true;
}

export function loadP2pRendezvousRuntime(env:NodeJS.ProcessEnv=process.env):P2pRendezvousRuntime|null{
  if(!enabled(env))return null;
  assertDataPlaneReleaseQualified(env);
  const encoded=String(env.GPUBNB_P2P_SIGNING_PRIVATE_KEY_PEM_B64??'').trim();
  if(!encoded||encoded.length>24_000||!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded)||encoded.length%4!==0){
    throw new Error('p2p_signing_key_base64_invalid');
  }
  let privateKey:KeyObject;
  try{privateKey=crypto.createPrivateKey(Buffer.from(encoded,'base64'));}
  catch{throw new Error('p2p_signing_key_invalid');}
  if(privateKey.type!=='private'||privateKey.asymmetricKeyType!=='ed25519')throw new Error('p2p_signing_key_not_ed25519');
  const publicDer=crypto.createPublicKey(privateKey).export({format:'der',type:'spki'});
  // Ed25519 SubjectPublicKeyInfo has a fixed 12-byte prefix; parsing via the
  // exported public key keeps the private seed out of the advertised value.
  const raw=Buffer.from(publicDer).subarray(-32);
  if(raw.length!==32)throw new Error('p2p_public_key_invalid');
  return {privateKey,publicKeyBase58:bs58.encode(raw)};
}
