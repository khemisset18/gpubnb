import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { allWorkspaceCompatibility, compatibleWorkspaceChoices, ensureCompatibleMachineWorkspace } from '../src/machine-workspace-catalog.js';

const apiRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const webRoot=path.resolve(apiRoot,'../web');
const sourceRoot=path.resolve(apiRoot,'src');

const compatiblePrivateBetaMachine={
  ramTotalMiB:12_064,
  diskTotalMiB:100_000,
  vramMiB:4_096,
  cudaVersion:'13.1',
  dockerAvailable:true,
  nvidiaRuntimeAvailable:true,
  operatingSystem:'Windows',
  virtualizationAvailable:false,
  desktopGpuRenderingAvailable:false,
};

test('private-beta marketplace exposes only the registered Compute workspace',()=>{
  const choices=compatibleWorkspaceChoices(compatiblePrivateBetaMachine);
  assert.deepEqual(choices.map(item=>item.slug),['compute']);
  assert.ok(choices.every(item=>item.compatible));
  assert.ok(choices.every(item=>item.release==='BETA'));
});

test('incompatible Compute workspace is explained instead of being offered as compatible',()=>{
  const choices=compatibleWorkspaceChoices({
    ramTotalMiB:2_048,
    diskTotalMiB:5_000,
    vramMiB:2_048,
    cudaVersion:null,
    dockerAvailable:false,
    nvidiaRuntimeAvailable:false,
    operatingSystem:'Windows',
    virtualizationAvailable:false,
  });
  assert.deepEqual(choices.map(item=>item.slug),['compute']);
  assert.ok(choices.every(item=>!item.compatible));
  assert.ok(choices.every(item=>item.compatibility.missing.length>0));
});

test('marketplace routes the renter through GPU then the registered Compute preparation route',async()=>{
  const marketplace=await readFile(path.join(webRoot,'app.js'),'utf8');
  const chooserHtml=await readFile(path.join(webRoot,'choose-workspace.html'),'utf8');
  const chooser=await readFile(path.join(webRoot,'choose-workspace.js'),'utf8');
  assert.match(marketplace,/choose-workspace\.html\?listing=/);
  assert.doesNotMatch(marketplace,/Réserver un Developer Workspace/);
  assert.match(chooserHtml,/Étape 2 sur 2/);
  assert.match(chooser,/workspaces\.filter\(workspace=>workspace\.compatible&&workspace\.slug==='compute'\)/);
  assert.match(chooser,/workspace\.slug!=='compute'/);
  assert.match(chooser,/workspace-sessions/);
  assert.match(chooser,/workspaceSlug:'compute'/);
  assert.doesNotMatch(chooser,/workspace\/developer/);
  assert.match(chooser,/location\.href='bookings\.html'/);
});

test('Compute server route creates GPU_PROOF through ensureComputePreparation',async()=>{
  const server=await readFile(path.join(sourceRoot,'server.ts'),'utf8');
  assert.match(server,/listings\/:listingId\/workspaces/);
  assert.match(server,/bookings\/:bookingId\/workspace-sessions/);
  assert.match(server,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'compute'\)/);
  assert.match(server,/type:JobType\.GPU_PROOF/);
  assert.match(server,/workspaceSlug:'compute'/);
});

test('bookings page follows GPU_PROOF, then exposes the automatically prepared Developer workspace once it completes',async()=>{
  const bookings=await readFile(path.join(webRoot,'workspace-bookings.js'),'utf8');
  assert.match(bookings,/dashboard\.tenant\?\.jobs/);
  assert.match(bookings,/job\.type==='GPU_PROOF'/);
  assert.match(bookings,/data-prepare-compute/);
  assert.match(bookings,/workspace-sessions/);
  assert.match(bookings,/workspaceSlug:'compute'/);
  // The Developer workspace surface only ever activates for a booking whose
  // GPU_PROOF job already reached COMPLETED (see workspace-developer-flow.js).
  // Creation is automatic: the page follows the resulting session and only
  // exposes access once preparation has completed.
  assert.match(bookings,/job\.status==='COMPLETED'/);
  assert.doesNotMatch(bookings,/workspace\/developer/);
  assert.doesNotMatch(bookings,/data-create-developer/);
  assert.match(bookings,/workspace\/access/);
  assert.match(bookings,/data-open-developer/);
});

test('private-beta workspace browser scripts parse as valid JavaScript',()=>{
  for(const file of ['choose-workspace.js','workspace-bookings.js']){
    execFileSync(process.execPath,['--check',path.join(webRoot,file)],{stdio:'pipe'});
  }
});

test('Developer renter routes are registered (via device-authorization-routes) and reachable, but the marketplace still only lists Compute',async()=>{
  // registerWorkspaceRenterRoutes is not called directly from server.ts - it is
  // wired in indirectly through registerDeviceAuthorizationRoutes, which server.ts
  // does call. A plain string search on server.ts alone would miss that and wrongly
  // conclude the Developer routes are dormant; assert the real chain instead.
  const server=await readFile(path.join(sourceRoot,'server.ts'),'utf8');
  const deviceAuthRoutes=await readFile(path.join(sourceRoot,'device-authorization-routes.ts'),'utf8');
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(server,/registerDeviceAuthorizationRoutes\(app, ?db, ?redis\)/);
  assert.match(deviceAuthRoutes,/registerWorkspaceRenterRoutes\(app, ?db, ?redis\)/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'developer'\)/);
  // The initial "choose a workspace for a new booking" marketplace still only
  // offers Compute: Developer is unlocked from bookings.html after GPU_PROOF
  // completes (see the test above), never chosen upfront alongside Compute.
  assert.deepEqual(compatibleWorkspaceChoices(compatiblePrivateBetaMachine).map(item=>item.slug),['compute']);
});

test('the full workspace catalogue always covers all fourteen manifests, once each',()=>{
  const catalogue=allWorkspaceCompatibility(compatiblePrivateBetaMachine);
  assert.equal(catalogue.length,14);
  assert.equal(new Set(catalogue.map(item=>item.slug)).size,14);
});

test('the catalogue only marks a workspace bookable when it is both compatible and executable, never from compatibility alone',()=>{
  const highEndMachine={ramTotalMiB:65536,diskTotalMiB:2_000_000,vramMiB:24576,cudaVersion:'13.1',dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:true,desktopGpuRenderingAvailable:true};
  const catalogue=allWorkspaceCompatibility(highEndMachine);
  const bySlug=Object.fromEntries(catalogue.map(item=>[item.slug,item]));
  // A 24GB card clears every manifest's requirements, so every workspace is
  // compatible here - this isolates the executable-slug gate as the only
  // reason the remaining, still-catalogue-only workspaces stay unbookable.
  assert.ok(catalogue.every(item=>item.compatible),'every workspace must be compatible on this high-end machine, or the test fixture is wrong');
  assert.equal(bySlug.compute.bookable,true);
  assert.equal(bySlug.developer.bookable,true);
  assert.equal(bySlug.data.bookable,true);
  assert.equal(bySlug.ai.bookable,true);
  assert.equal(bySlug.video.bookable,true);
  assert.equal(bySlug.audio.bookable,true);
  assert.equal(bySlug.api.bookable,true);
  assert.equal(bySlug.mobile.bookable,true);
  assert.equal(bySlug['security-lab'].bookable,true);
  assert.equal(bySlug.gaming.bookable,true);
  assert.equal(bySlug['cloud-desktop'].bookable,true);
  assert.equal(bySlug.creator.bookable,true);
  assert.equal(bySlug.cad.bookable,true);
  assert.equal(bySlug['vm-gpu'].release,'UPCOMING');
  assert.equal(bySlug['vm-gpu'].bookable,false);
  for(const slug of catalogue.map(item=>item.slug))if(slug!=='cad'&&slug!=='compute'&&slug!=='developer'&&slug!=='data'&&slug!=='ai'&&slug!=='video'&&slug!=='audio'&&slug!=='api'&&slug!=='mobile'&&slug!=='security-lab'&&slug!=='gaming'&&slug!=='cloud-desktop'&&slug!=='creator'&&slug!=='vm-gpu')assert.equal(bySlug[slug].bookable,false,`${slug} must not be bookable yet even though it is compatible`);
});

test('a space that is still being made is refused before anything is read or written',async()=>{
  await assert.rejects(ensureCompatibleMachineWorkspace(null as never,'machine','vm-gpu'),/vm-gpu_workspace_incompatible/);
});

test('an incompatible workspace in the full catalogue is explained, not silently hidden',()=>{
  const catalogue=allWorkspaceCompatibility({...compatiblePrivateBetaMachine,vramMiB:2048});
  const ai=catalogue.find(item=>item.slug==='ai')!;
  assert.equal(ai.compatible,false);
  assert.equal(ai.bookable,false);
  assert.ok(ai.compatibility.missing.length>0);
});

test('the workspace-catalogue route is wired to the full thirteen-workspace engine, separately from the booking route',async()=>{
  const routes=await readFile(path.join(sourceRoot,'rental-marketplace-routes.ts'),'utf8');
  assert.match(routes,/\/rental\/listings\/:listingId\/workspace-catalogue/);
  assert.match(routes,/workspaces: ?allWorkspaceCompatibility\(listing\.machine\)/);
  assert.match(routes,/\/rental\/listings\/:listingId\/workspaces/);
  assert.match(routes,/workspaces: ?compatibleWorkspaceChoices\(listing\.machine\)/);
});

test('Data Workspace has its own real booking, status and access routes, parallel to Developer\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/data'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'data'\)/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'data'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/data\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/data\/access'/);
  // Both new routes must scope their lookup to slug:'data', not accidentally
  // reuse or fall through to the Developer-scoped query above them.
  const dataStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/data/status'");
  const dataAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/data/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(dataStatusStart>=0&&dataAccessStart>dataStatusStart&&developerStatusStart>dataAccessStart);
  assert.match(renterRoutes.slice(dataStatusStart,dataAccessStart),/slug: 'data'/);
  assert.match(renterRoutes.slice(dataAccessStart,developerStatusStart),/slug: 'data'/);
});

test('retry is not scoped to a single workspace slug, and re-enqueues using the session\'s own slug',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  const start=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/retry'");
  const end=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/data'",start);
  assert.ok(start>=0&&end>start);
  const body=renterRoutes.slice(start,end);
  // 'compute' joined this list once a failed GPU_PROOF session was found to have no
  // recovery path at all (real live incident, 2026-09-02) - see workspace-preparation-recovery.test.ts
  // for the compute-specific job-type branching this required.
  assert.match(body,/slug:\{in:\['compute','developer','data','ai','video','audio','api','mobile','security-lab','gaming','cloud-desktop','creator','cad','vm-gpu'\]\}/);
  assert.match(body,/workspaceSlug=row\.machineWorkspace\.workspace\.slug/);
  assert.doesNotMatch(body,/workspaceSlug:'developer'/);
});

test('the workspace-gateway route filters and the executable-slug gate all agree on which slugs run through the persistent gateway',async()=>{
  const gateway=await readFile(path.join(sourceRoot,'workspace-gateway.ts'),'utf8');
  assert.match(gateway,/GATEWAY_WORKSPACE_SLUGS.*=.*\['developer','data','ai','video','audio','api','mobile','security-lab','gaming','cloud-desktop','creator','cad','vm-gpu'\]/);
  const matches=gateway.match(/slug:\{in:GATEWAY_WORKSPACE_SLUGS\}/g)??[];
  assert.equal(matches.length,5,'all five agent-facing gateway routes (activate, desired, data-plane-host, register, usage) must use the shared slug list');
  const { executableWorkspaceSlugs }=await import('../src/machine-workspace-catalog.js');
  assert.ok(executableWorkspaceSlugs.includes('data'));
  assert.ok(executableWorkspaceSlugs.includes('developer'));
  // 'compute' is executable but never runs through this gateway (one-shot batch
  // job, not a persistent browser session) - the two lists are related, not equal.
  assert.ok(executableWorkspaceSlugs.includes('compute'));
  assert.ok(executableWorkspaceSlugs.includes('ai'));
  assert.ok(executableWorkspaceSlugs.includes('video'));
  assert.ok(executableWorkspaceSlugs.includes('audio'));
  assert.ok(executableWorkspaceSlugs.includes('api'));
  assert.ok(executableWorkspaceSlugs.includes('mobile'));
  assert.ok(executableWorkspaceSlugs.includes('security-lab'));
  assert.ok(executableWorkspaceSlugs.includes('vm-gpu'));
});

test('AI Workspace has its own real booking, status and access routes, parallel to Data\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/ai'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'ai'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'ai'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/ai\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/ai\/access'/);
  const aiStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/ai/status'");
  const aiAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/ai/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(aiStatusStart>=0&&aiAccessStart>aiStatusStart&&developerStatusStart>aiAccessStart);
  assert.match(renterRoutes.slice(aiStatusStart,aiAccessStart),/slug: 'ai'/);
  assert.match(renterRoutes.slice(aiAccessStart,developerStatusStart),/slug: 'ai'/);
});

test('Video Workspace has its own real booking, status and access routes, parallel to AI\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/video'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'video'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'video'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/video\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/video\/access'/);
  const videoStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/video/status'");
  const videoAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/video/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(videoStatusStart>=0&&videoAccessStart>videoStatusStart&&developerStatusStart>videoAccessStart);
  assert.match(renterRoutes.slice(videoStatusStart,videoAccessStart),/slug: 'video'/);
  assert.match(renterRoutes.slice(videoAccessStart,developerStatusStart),/slug: 'video'/);
});

test('Audio Workspace has its own real booking, status and access routes, parallel to Video\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/audio'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'audio'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'audio'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/audio\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/audio\/access'/);
  const audioStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/audio/status'");
  const audioAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/audio/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(audioStatusStart>=0&&audioAccessStart>audioStatusStart&&developerStatusStart>audioAccessStart);
  assert.match(renterRoutes.slice(audioStatusStart,audioAccessStart),/slug: 'audio'/);
  assert.match(renterRoutes.slice(audioAccessStart,developerStatusStart),/slug: 'audio'/);
});

test('API Workspace has its own real booking, status and access routes, parallel to Audio\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/api'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'api'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'api'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/api\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/api\/access'/);
  const apiStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/api/status'");
  const apiAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/api/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(apiStatusStart>=0&&apiAccessStart>apiStatusStart&&developerStatusStart>apiAccessStart);
  assert.match(renterRoutes.slice(apiStatusStart,apiAccessStart),/slug: 'api'/);
  assert.match(renterRoutes.slice(apiAccessStart,developerStatusStart),/slug: 'api'/);
});

test('API Workspace is compatible even with a modest CPU-only-capable machine - no vram/cuda minimum by design',()=>{
  const modestMachine={ramTotalMiB:8192,diskTotalMiB:51200,vramMiB:0,cudaVersion:null,dockerAvailable:true,nvidiaRuntimeAvailable:false,operatingSystem:'Windows',virtualizationAvailable:false,desktopGpuRenderingAvailable:false};
  const catalogue=allWorkspaceCompatibility(modestMachine);
  const api=catalogue.find(item=>item.slug==='api')!;
  assert.equal(api.compatible,true,'API Workspace must stay usable on machines with no GPU at all');
  assert.equal(api.bookable,true);
});

test('Mobile Workspace has its own real booking, status and access routes, parallel to API\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/mobile'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'mobile'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'mobile'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/mobile\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/mobile\/access'/);
  const mobileStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/mobile/status'");
  const mobileAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/mobile/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(mobileStatusStart>=0&&mobileAccessStart>mobileStatusStart&&developerStatusStart>mobileAccessStart);
  assert.match(renterRoutes.slice(mobileStatusStart,mobileAccessStart),/slug: 'mobile'/);
  assert.match(renterRoutes.slice(mobileAccessStart,developerStatusStart),/slug: 'mobile'/);
});

test('Mobile Workspace no longer requires virtualization - it is a plain container, not a VM',()=>{
  const noVirtualizationMachine={ramTotalMiB:32768,diskTotalMiB:200000,vramMiB:4096,cudaVersion:null,dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:false,desktopGpuRenderingAvailable:false};
  const catalogue=allWorkspaceCompatibility(noVirtualizationMachine);
  const mobile=catalogue.find(item=>item.slug==='mobile')!;
  assert.equal(mobile.compatible,true,'a real headless Android build container needs no hardware virtualization at all');
});

test('Mobile Workspace is bookable now that its real runtime has been built, tested and live-validated',()=>{
  const highEndMachine={ramTotalMiB:65536,diskTotalMiB:2_000_000,vramMiB:24576,cudaVersion:'13.1',dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:true,desktopGpuRenderingAvailable:true};
  const catalogue=allWorkspaceCompatibility(highEndMachine);
  const mobile=catalogue.find(item=>item.slug==='mobile')!;
  assert.equal(mobile.compatible,true);
  assert.equal(mobile.bookable,true);
});

test('Security Lab Workspace has its own real booking, status and access routes, parallel to Mobile\'s',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/security-lab'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'security-lab'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'security-lab'/);
  assert.match(renterRoutes,/app\.get\('\/bookings\/:bookingId\/workspace\/security-lab\/status'/);
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/security-lab\/access'/);
  const secStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/security-lab/status'");
  const secAccessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/security-lab/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(secStatusStart>=0&&secAccessStart>secStatusStart&&developerStatusStart>secAccessStart);
  assert.match(renterRoutes.slice(secStatusStart,secAccessStart),/slug: 'security-lab'/);
  assert.match(renterRoutes.slice(secAccessStart,developerStatusStart),/slug: 'security-lab'/);
});

test('Security Lab Workspace no longer requires virtualization - it is a plain container, not a VM',()=>{
  const noVirtualizationMachine={ramTotalMiB:16384,diskTotalMiB:100000,vramMiB:4096,cudaVersion:null,dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:false,desktopGpuRenderingAvailable:false};
  const catalogue=allWorkspaceCompatibility(noVirtualizationMachine);
  const securityLab=catalogue.find(item=>item.slug==='security-lab')!;
  assert.equal(securityLab.compatible,true,'a real defensive analysis container needs no hardware virtualization at all');
});

test('Security Lab Workspace is bookable now that its real runtime has been built, tested and live-validated',()=>{
  const highEndMachine={ramTotalMiB:65536,diskTotalMiB:2_000_000,vramMiB:24576,cudaVersion:'13.1',dockerAvailable:true,nvidiaRuntimeAvailable:true,operatingSystem:'Windows',virtualizationAvailable:true,desktopGpuRenderingAvailable:true};
  const catalogue=allWorkspaceCompatibility(highEndMachine);
  const securityLab=catalogue.find(item=>item.slug==='security-lab')!;
  assert.equal(securityLab.compatible,true);
  assert.equal(securityLab.bookable,true);
});

test('vm-gpu Workspace has its own booking, status and access routes: KVM/VFIO session, VM preparation job, Gateway access',async()=>{
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/app\.post\('\/bookings\/:bookingId\/workspace\/vm-gpu'/);
  assert.match(renterRoutes,/ensureCompatibleMachineWorkspace\(db,booking\.listing\.machineId,'vm-gpu'/);
  assert.match(renterRoutes,/type:JobType\.WORKSPACE_PREPARE,parameters:\{workspaceSlug:'vm-gpu'/);
  assert.match(renterRoutes,/isolationType:'KVM_VFIO'/);
  assert.match(renterRoutes,/preparationStep:'VM_GPU_REQUESTED'/);
  const createStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/vm-gpu'");
  const statusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace/vm-gpu/status'");
  const accessStart=renterRoutes.indexOf("app.post('/bookings/:bookingId/workspace/vm-gpu/access'");
  const developerStatusStart=renterRoutes.indexOf("app.get('/bookings/:bookingId/workspace'");
  assert.ok(createStart>=0&&statusStart>createStart&&accessStart>statusStart&&developerStatusStart>accessStart);
  // Same admission gate as every Workspace: nothing starts without an admitted launch.
  assert.match(renterRoutes.slice(createStart,statusStart),/admitLaunch\(tx,\{bookingId,machineWorkspaceId:machineWorkspace\.id\}\)/);
  assert.match(renterRoutes.slice(statusStart,accessStart),/slug: 'vm-gpu'/);
  assert.match(renterRoutes.slice(accessStart,developerStatusStart),/slug: 'vm-gpu'/);
  assert.match(renterRoutes.slice(accessStart,developerStatusStart),/issueWorkspaceAccessGrant/);
});

test('vm-gpu is the one ISOLATED_VM profile, compatible with a VM host without Docker or a GPU driver',async()=>{
  const { workspaceRuntimeProfile }=await import('../src/workspace-runtime-profiles.js');
  const profile=workspaceRuntimeProfile('vm-gpu')!;
  assert.equal(profile.runtime,'ISOLATED_VM');
  assert.equal(profile.surface,'DESKTOP');
  assert.equal(profile.privileged,false);
  assert.equal(profile.hostAccess,false);
  const vmHost={ramTotalMiB:65536,diskTotalMiB:2_000_000,vramMiB:null,cudaVersion:null,dockerAvailable:false,nvidiaRuntimeAvailable:false,operatingSystem:'Linux',virtualizationAvailable:true,desktopGpuRenderingAvailable:false};
  const entry=allWorkspaceCompatibility(vmHost).find(item=>item.slug==='vm-gpu')!;
  assert.equal(entry.compatible,true);
  assert.equal(entry.bookable,false); // still being made: shown, not rented
  // A container Workspace is not offered on such a host.
  assert.equal(allWorkspaceCompatibility(vmHost).find(item=>item.slug==='developer')!.bookable,false);
});

test('the agent reports the VM host preparation steps and the API accepts them',async()=>{
  const server=await readFile(path.join(sourceRoot,'server.ts'),'utf8');
  for(const step of ['VERIFYING_HOST_FIRMWARE','VERIFYING_IOMMU','BINDING_VFIO'])assert.match(server,new RegExp(`workspacePreparationStep=z\\.enum\\(\\[[^\\]]*'${step}'`));
  // Shown to the renter as the workspace verification phase (the routes module needs
  // the full API config to import, so its source is checked like the routes above).
  const renterRoutes=await readFile(path.join(sourceRoot,'workspace-renter-routes.ts'),'utf8');
  assert.match(renterRoutes,/if \(step === 'VERIFYING_HOST_FIRMWARE' \|\| step === 'VERIFYING_IOMMU' \|\| step === 'BINDING_VFIO'\) return 'VERIFYING_WORKSPACE';/);
});
