// Direct link to the owner's computer, without the GPUbnb relay: same channels, far less delay.
// Both sides learn the other's Internet address, so it opens only when the owner offers it and the renter accepts.
const STUN = [{ urls: 'stun:stun.cloudflare.com:3478' }];
const ADDRESS = new URL('gpubnb-direct', location.href);

let files = false, phone = false;
export const filesOffered = () => files;
export const phoneOffered = () => phone; // the Mobile space only

export async function offered() {
  if (!window.RTCPeerConnection) return false;
  // A busy computer may answer late: only its own refusal (no such page) sends the picture through the site.
  for (let turn = 0; turn < 6; turn++) {
    try {
      const answer = await fetch(ADDRESS, { cache: 'no-store', signal: AbortSignal.timeout(10_000) });
      if (answer.status === 404) return false;
      if (answer.ok) { const reply = await answer.json(); files = reply.files === true; phone = reply.phone === true; return reply.offered === true; }
    } catch { /* asked again */ }
    await new Promise(done => setTimeout(done, 1500));
  }
  return false;
}

function gathered(peer) {
  return new Promise(done => {
    const check = () => { if (peer.iceGatheringState === 'complete') done(); };
    peer.addEventListener('icegatheringstatechange', check); setTimeout(done, 4000); check();
  });
}

// Resolves with a function that opens a channel by name; calls onLost once when the link ends.
export async function openDirect(onLost) {
  const peer = new RTCPeerConnection({ iceServers: STUN });
  let lost = false, connected = false;
  const lose = () => { if (lost) return; lost = true; peer.close(); if (connected) onLost(); };
  try {
    peer.createDataChannel('essai').onerror = () => {}; // an offer needs one channel; the owner's side closes it
    await peer.setLocalDescription(await peer.createOffer());
    await gathered(peer);
    const reply = await fetch(ADDRESS, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sdp: peer.localDescription.sdp }) });
    if (!reply.ok) throw new Error(`direct ${reply.status}`);
    await peer.setRemoteDescription(await reply.json());
    await new Promise((done, fail) => {
      const check = () => { if (peer.connectionState === 'connected') done(); else if (['failed', 'closed'].includes(peer.connectionState)) fail(new Error('direct')); };
      peer.addEventListener('connectionstatechange', check); setTimeout(() => fail(new Error('direct')), 15000); check();
    });
  } catch (error) { lose(); throw error; }
  connected = true;
  let resting;
  peer.addEventListener('connectionstatechange', () => {
    clearTimeout(resting);
    if (['failed', 'closed'].includes(peer.connectionState)) lose();
    else if (peer.connectionState === 'disconnected') resting = setTimeout(lose, 5000);
  });
  // A channel that ends without this page closing it means that the link is ending: no need to wait for more.
  // Except for the files and the phone: the picture goes on without them.
  const open = name => {
    const one = peer.createDataChannel(name), close = one.close.bind(one);
    let wanted = false;
    one.close = () => { wanted = true; close(); };
    one.addEventListener('close', () => { if (!wanted && !['fichiers', 'telephone'].includes(name)) lose(); });
    return one;
  };
  return { open, end: lose, get usable() { return !lost && peer.connectionState === 'connected'; } };
}
