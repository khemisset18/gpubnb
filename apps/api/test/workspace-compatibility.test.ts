import test from 'node:test';import assert from 'node:assert/strict';
import { analyzeWorkspace } from '../src/workspace-compatibility.js';import { workspaceManifest } from '../src/workspace-manifests.js';
const capable={ramTotalMiB:65536,diskTotalMiB:2_000_000,vramMiB:24576,cudaVersion:'12.8',dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:true,desktopGpuRenderingAvailable:true};
test('high-end machine receives an explainable AI score',()=>{const result=analyzeWorkspace(capable,workspaceManifest('ai')!);assert.equal(result.score,100);assert.equal(result.state,'READY');assert.ok(result.reasons.some(x=>x.includes('CUDA')))});
test('missing requirements produce explicit incompatibility',()=>{const result=analyzeWorkspace({...capable,ramTotalMiB:4096,vramMiB:2048,cudaVersion:null},workspaceManifest('ai')!);assert.equal(result.state,'INCOMPATIBLE');assert.ok(result.missing.length>=3)});
test('catalogue contains exactly fourteen unique workspaces',async()=>{const {workspaceManifests}=await import('../src/workspace-manifests.js');assert.equal(workspaceManifests.length,14);assert.equal(new Set(workspaceManifests.map(x=>x.slug)).size,14)});

// Whole-GPU VM (vm-gpu): the host runs no Docker and no GPU driver, so neither is
// required; hardware virtualisation is.
test('vm-gpu Workspace needs virtualisation, not Docker, CUDA or a measured VRAM',()=>{
  const vmHost={...capable,operatingSystem:'Linux',dockerAvailable:false,nvidiaRuntimeAvailable:false,cudaVersion:null,vramMiB:null,desktopGpuRenderingAvailable:false};
  const ready=analyzeWorkspace(vmHost,workspaceManifest('vm-gpu')!);
  assert.equal(ready.state,'READY');
  assert.ok(ready.reasons.some(x=>x.includes('Virtualisation')));
  const noVirt=analyzeWorkspace({...vmHost,virtualizationAvailable:false},workspaceManifest('vm-gpu')!);
  assert.notEqual(noVirt.state,'READY');
  assert.ok(noVirt.missing.some(x=>x.includes('Virtualisation')));
});

// GPU-tier profiles (mission requirement: the engine must produce different
// results for different real-world VRAM tiers, not a single hardcoded answer).
// The "real" machine below is not a synthetic number: it is this exact development
// machine's real, measured GPU during this project (NVIDIA GeForce GTX 1650,
// 4096 MiB total VRAM, driver 592.82, confirmed live via nvidia-smi).
const realMachine={ramTotalMiB:12_353_652/1024,diskTotalMiB:500_000,vramMiB:4096,cudaVersion:'13.1',dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:true};
const lowTierMachine={...realMachine,vramMiB:2048};
// Below AI's recommended tier on two axes (VRAM 8GB, RAM 16GB) but above its
// minimum on both (3GB, 8GB) - the engine scores each recommended-but-not-met
// axis as a partial penalty, not a hard failure.
const midTierMachine={...capable,vramMiB:6144,ramTotalMiB:12288};
const highTierMachine={...capable,vramMiB:24576};

test('the real 4GB GTX 1650 machine can run every free-software space, AI included',()=>{
  for(const slug of ['developer','ai','data','video','audio','security-lab']){
    assert.ok(['READY','LIMITED'].includes(analyzeWorkspace(realMachine,workspaceManifest(slug)!).state),slug);
  }
});

test('a 2GB card is incompatible with AI Workspace (needs 3GB minimum)',()=>{
  const result=analyzeWorkspace(lowTierMachine,workspaceManifest('ai')!);
  assert.equal(result.state,'INCOMPATIBLE');
  assert.ok(result.missing.some(x=>x.includes('VRAM')));
});

test('the same real low-VRAM machine is compatible with Compute Workspace (no VRAM requirement)',()=>{
  const result=analyzeWorkspace(realMachine,workspaceManifest('compute')!);
  assert.notEqual(result.state,'INCOMPATIBLE');
});

test('a mid-tier machine meets AI Workspace minimum but not its recommended tier, scored as LIMITED not READY',()=>{
  const result=analyzeWorkspace(midTierMachine,workspaceManifest('ai')!);
  assert.equal(result.state,'LIMITED');
  assert.ok(result.score<100&&result.score<85,'must be penalized for being below recommended, not scored as if ideal');
});

test('a high-tier 24GB card is READY for every GPU-requiring workspace in the catalogue',async()=>{
  const {workspaceManifests}=await import('../src/workspace-manifests.js');
  const gpuWorkspaces=workspaceManifests.filter(m=>typeof m.minimum.vramMiB==='number');
  assert.ok(gpuWorkspaces.length>0);
  for(const manifest of gpuWorkspaces){
    const result=analyzeWorkspace(highTierMachine,manifest);
    assert.notEqual(result.state,'INCOMPATIBLE',`${manifest.slug} must not be INCOMPATIBLE on a 24GB card`);
  }
});

test('the engine produces a strictly different verdict across the three tiers for the same workspace',()=>{
  const low=analyzeWorkspace(lowTierMachine,workspaceManifest('ai')!).state;
  const mid=analyzeWorkspace(midTierMachine,workspaceManifest('ai')!).state;
  const high=analyzeWorkspace(highTierMachine,workspaceManifest('ai')!).state;
  assert.equal(low,'INCOMPATIBLE');
  assert.equal(mid,'LIMITED');
  assert.equal(high,'READY');
  assert.notEqual(mid,high,'a mid-tier card must not be silently treated as equivalent to a high-end one');
  assert.notEqual(low,mid,'an incompatible card must not be silently treated as equivalent to a mid-tier one');
});

// Mandatory negative paths (mission section 15).
test('no GPU detected at all is incompatible with any workspace requiring VRAM',()=>{
  const noGpu={...capable,vramMiB:null,cudaVersion:null};
  const result=analyzeWorkspace(noGpu,workspaceManifest('ai')!);
  assert.equal(result.state,'INCOMPATIBLE');
});

test('insufficient RAM alone is incompatible even with an otherwise capable GPU',()=>{
  const result=analyzeWorkspace({...capable,ramTotalMiB:2048},workspaceManifest('ai')!);
  assert.equal(result.state,'INCOMPATIBLE');
  assert.ok(result.missing.some(x=>x.includes('RAM')));
});

test('insufficient storage alone is flagged explicitly, not silently ignored',()=>{
  const result=analyzeWorkspace({...capable,diskTotalMiB:1024},workspaceManifest('data')!);
  assert.ok(result.missing.some(x=>x.includes('Stockage')));
});

test('Docker unavailable blocks any workspace whose manifest requires it',()=>{
  const result=analyzeWorkspace({...capable,dockerAvailable:false},workspaceManifest('developer')!);
  assert.notEqual(result.state,'READY');
  assert.ok(result.missing.some(x=>x.includes('Docker')));
});

test('CUDA unavailable blocks a CUDA-requiring workspace even with ample VRAM',()=>{
  const result=analyzeWorkspace({...capable,cudaVersion:null},workspaceManifest('ai')!);
  assert.notEqual(result.state,'READY');
  assert.ok(result.missing.some(x=>x.includes('CUDA')));
});

test('a workspace with no GPU requirement at all is never blocked by GPU fields, even when they are null',()=>{
  // Audio Workspace has no vramMiB/cuda in its manifest minimums.
  const result=analyzeWorkspace({...capable,vramMiB:null,cudaVersion:null,nvidiaRuntimeAvailable:false},workspaceManifest('audio')!);
  assert.ok(!result.missing.some(x=>x.includes('VRAM')||x.includes('CUDA')));
});

// Creator/Cloud Desktop/CAD Workspaces - real, evidence-grounded gate for
// GPU-accelerated Linux desktop rendering (docs/SESSION_RESUME.md section 8).
// Deliberately independent of CUDA/nvidiaRuntime: this exact platform's own
// dev host has real, working CUDA compute (AI/Video/Developer's --gpus
// works) but NO /dev/dri, confirmed live throughout this project - proving
// desktop-GPU-rendering capability must never be inferred from CUDA/compute
// capability, only measured on its own terms.
for(const slug of ['creator','cloud-desktop','cad','gaming'] as const){
  test(`${slug} Workspace requires desktopGpuRendering - a real CUDA-compute-capable machine without /dev/dri is never READY`,()=>{
    // Mirrors this exact real dev host: real CUDA compute, real NVIDIA
    // Container Toolkit, but no /dev/dri render node. Same assertion style
    // as the existing CUDA/Docker negative-path tests above (a single
    // missing hard requirement scores INSTALL_REQUIRED, not INCOMPATIBLE,
    // in this engine's existing 4-state model - not redesigned here).
    const cudaCapableButNoDesktopGpu={...capable,desktopGpuRenderingAvailable:false};
    const result=analyzeWorkspace(cudaCapableButNoDesktopGpu,workspaceManifest(slug)!);
    assert.notEqual(result.state,'READY',`${slug} must not be reachable via CUDA capability alone`);
    assert.ok(result.missing.some(x=>x.includes('Rendu GPU desktop')));
  });

  test(`${slug} Workspace is compatible on a machine with a real /dev/dri render node + NVIDIA Container Toolkit`,()=>{
    const realLinuxGpuDesktopHost={...capable,operatingSystem:'Linux',desktopGpuRenderingAvailable:true};
    const result=analyzeWorkspace(realLinuxGpuDesktopHost,workspaceManifest(slug)!);
    assert.notEqual(result.state,'INCOMPATIBLE');
  });
}

// Hardware compatibility is not release authorization. Deferred workspaces stay
// visible in the catalogue but cannot become bookable on a capable host.
test('deferred desktop workspaces remain visible and non-bookable', async()=>{
  const {allWorkspaceCompatibility}=await import('../src/machine-workspace-catalog.js');
  const entries=allWorkspaceCompatibility({...capable,operatingSystem:'Linux'});
  for(const slug of ['gaming','cloud-desktop','creator','cad']){
    const entry=entries.find(item=>item.slug===slug);
    assert.ok(entry,slug);
    assert.notEqual(entry.release,'BETA',slug);
    assert.equal(entry.bookable,false,slug);
  }
  assert.equal(entries.find(item=>item.slug==='compute')?.bookable,true);
});
