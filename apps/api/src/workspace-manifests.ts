export type WorkspaceCategory = 'AI'|'DEVELOPMENT'|'DESKTOP'|'COMPUTE'|'API'|'CREATION'|'VIDEO'|'DATA'|'MOBILE'|'SECURITY'|'CAD'|'GAMING'|'AUDIO';
export type WorkspaceRelease = 'BETA'|'UPCOMING'|'EXPERIMENTAL';
export type WorkspaceManifest = {
  slug:string; name:string; icon:string; category:WorkspaceCategory; release:WorkspaceRelease;
  summary:string; technologies:string[]; license:'INCLUDED_OPEN_SOURCE'|'USER_ACCOUNT_REQUIRED'|'USER_LICENSE_REQUIRED'|'MIXED';
  minimum:{ramMiB:number;diskMiB:number;vramMiB?:number;cuda?:boolean;docker?:boolean;virtualization?:boolean;nvidiaRuntime?:boolean;desktopGpuRendering?:boolean};
  recommended:{ramMiB:number;diskMiB:number;vramMiB?:number};
};

const manifest=(value:WorkspaceManifest)=>Object.freeze(value);
export const workspaceManifests:readonly WorkspaceManifest[]=Object.freeze([
 manifest({slug:'ai',name:'Espace IA',icon:'🤖',category:'AI',release:'BETA',summary:'Discuter avec une IA et calculer sur la carte graphique, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:3072,cuda:true,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:51200,vramMiB:8192}}),
 manifest({slug:'developer',name:'Espace Code',icon:'💻',category:'DEVELOPMENT',release:'BETA',summary:'Programmer dans le navigateur : éditeur, bases de données, Git, Python et C, avec la carte graphique',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,docker:true,cuda:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:51200}}),
 // 'RDP', 'noVNC' and 'Guacamole' intentionally absent from `technologies`:
 // none is the real planned architecture. What's real (see
 // docs/SESSION_RESUME.md section 8): a Selkies-GStreamer-based image
 // (`linuxserver/webtop`, live-tested this session - real container
 // start, real HTTP 200, real relay through this platform's existing
 // loopback-proxy.js), a real GPU-accelerated Linux desktop, not a VM
 // (`virtualization` dropped - this is planned as a CONTAINER, see
 // workspace-runtime-profiles.ts). Streamed over plain WebSocket by
 // default (Selkies' own default mode, confirmed live via its startup
 // config - "serving the web interface, signaling, and media on a single
 // port" per Selkies' own docs) - needs no new TURN/WebRTC infrastructure,
 // since this platform's Gateway already relays real WebSocket traffic in
 // production (Developer Workspace's own code-server terminal). Requires
 // a real /dev/dri render node + the NVIDIA Container Toolkit - see
 // `desktopGpuRendering` below and platform_info.desktop_gpu_rendering_available().
 manifest({slug:'cloud-desktop',name:'Espace Bureau',icon:'🖥️',category:'DESKTOP',release:'BETA',summary:'Bureau dans le navigateur : Internet, textes, tableaux, courrier et schémas, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:81920,vramMiB:4096}}),
 manifest({slug:'compute',name:'Compute Workspace',icon:'⚡',category:'COMPUTE',release:'BETA',summary:'Tâches contrôlées sans bureau',technologies:['Docker','GPU','Batch','Logs'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:4096,diskMiB:10240,docker:true},recommended:{ramMiB:16384,diskMiB:51200,vramMiB:8192}}),
 // 'SDK' and 'Webhooks' intentionally absent from `technologies`: GPUbnb
 // ships no SDK and no webhook mechanism. What's real: the official
 // quay.io/jupyter/datascience-notebook image launched headless
 // (DOCKER_STACKS_JUPYTER_CMD=server, every notebook/lab UI extension
 // disabled), exposing only jupyter_server's own documented REST + WebSocket
 // kernel API - a renter creates a kernel and executes code from their own
 // script/CI, not by clicking around in a browser (confirmed live: /lab and
 // /tree both 404, a real REST-created kernel executes real code over its
 // WebSocket channel and returns the real result). CPU-only by design - see
 // runtime_images.DEFAULT_API_IMAGE and docs/SESSION_RESUME.md.
 manifest({slug:'api',name:'API Workspace',icon:'🔌',category:'API',release:'BETA',summary:'Exécution de code à distance via une API REST/WebSocket, sans interface graphique',technologies:['REST','WebSocket','Jupyter Server API','Python'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:4096,diskMiB:10240,docker:true},recommended:{ramMiB:16384,diskMiB:30720}}),
 // 'Krita', 'GIMP' and 'Inkscape' intentionally absent from `technologies`:
 // not confirmed bundled in the real candidate image
 // (`linuxserver/blender`, digest recorded and inspected earlier this
 // session - only Blender itself was verified). Same Selkies-based
 // architecture as Cloud Desktop, not yet buildable/testable here - see
 // docs/SESSION_RESUME.md section 8.
 manifest({slug:'creator',name:'Espace Création',icon:'🎨',category:'CREATION',release:'BETA',summary:'Images, 3D, vidéo et son dans le navigateur, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:3072,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:102400,vramMiB:8192}}),
 // DaVinci Resolve and an interactive Blender desktop are intentionally
 // absent from `technologies`: no official freely-redistributable Linux
 // container exists for DaVinci, and a GPU-accelerated Blender desktop needs
 // a containerized-remote-desktop runtime this platform doesn't have working
 // GPU rendering support for yet (DRI/DRM passthrough isn't exposed the same
 // way under Windows/WSL2 Docker Desktop - see docs/SESSION_RESUME.md).
 // What's real: JupyterLab with an ffmpeg build that has genuine hardware
 // h264_nvenc/hevc_nvenc/av1_nvenc encoders, GPU-passthrough-verified live.
 manifest({slug:'video',name:'Espace Vidéo',icon:'🎬',category:'VIDEO',release:'BETA',summary:'Montage vidéo dans le navigateur, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:102400,vramMiB:4096}}),
 // PostgreSQL intentionally absent from `technologies`: the real runtime is the
 // official quay.io/jupyter/datascience-notebook image used as-is (no
 // GPUbnb-built/published image exists to add psycopg2/postgresql-client to -
 // see runtime_images.DEFAULT_DATA_IMAGE and docs/SESSION_RESUME.md). Never
 // re-add it here without a real client library actually present in the image.
 manifest({slug:'data',name:'Espace Données',icon:'📊',category:'DATA',release:'BETA',summary:'Calculs, graphiques, tableaux et bases de données, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:102400}}),
 // 'Android Studio', 'Flutter' and 'React Native' intentionally absent from
 // `technologies`: none is installed. What's real: a custom GPUbnb image
 // (workspaces/mobile/Dockerfile, built FROM the already-proven Developer
 // image) adding a real Android SDK (platform-tools, build-tools, a current
 // platform) and a real Gradle install to the same code-server terminal/
 // editor Developer Workspace already has - confirmed live with a real
 // `gradlew assembleDebug` producing a real .aar, fully offline. No
 // graphical emulator: `virtualization` dropped from `minimum` too - this
 // runs as a plain container needing no hardware virtualization at all
 // (real measured requirement, not the assumed-but-never-built VM this
 // manifest originally specified) - see docs/SESSION_RESUME.md for why a
 // graphical emulator specifically stays unavailable (/dev/kvm).
 manifest({slug:'mobile',name:'Espace Mobile',icon:'📱',category:'MOBILE',release:'BETA',summary:'Créer des applications Android avec Android Studio, sans émulateur de téléphone. Pas encore testé en conditions réelles',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:32768,diskMiB:122880}}),
 // 'Kali', 'Burp Suite' and 'CTF' intentionally absent from `technologies`:
 // none is installed or installable as claimed. What's real: a custom
 // GPUbnb image (workspaces/security-lab/Dockerfile, built FROM the
 // already-proven Developer image) adding real tshark/YARA/radare2 - all
 // official Ubuntu packages, GPL/BSD, no manual download needed. Product
 // scope decided explicitly with the user: a real DEFENSIVE analysis lab,
 // not an offensive pentesting toolkit - no nmap/sqlmap/hydra/Metasploit
 // (every session's real container has zero route to the public internet
 // or to any other machine, so an offensive tool would have no reachable
 // target - only added labeling risk, no real capability). No Burp Suite:
 // its Community Edition EULA does not permit bundling into a
 // redistributable image. Confirmed live: a real crafted pcap parsed by
 // tshark, a real YARA rule match, and a real radare2 analysis of an actual
 // ELF binary. `virtualization` dropped from `minimum` too - this runs as a
 // plain container, not a VM - see docs/SESSION_RESUME.md.
 manifest({slug:'security-lab',name:'Espace Sécurité',icon:'🛡️',category:'SECURITY',release:'BETA',summary:'Étudier des fichiers et des programmes que vous apportez, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:51200}}),
 // 'AutoCAD' and 'Fusion 360' intentionally absent from `technologies`:
 // both are proprietary, Windows/licensed-cloud software with no real
 // redistributable Linux container path - never actually plannable here.
 // What's real: FreeCAD (GPL, real, `apt`-installable) layered onto the
 // same Selkies-based desktop image as Cloud Desktop/Creator - the exact
 // pattern already proven twice this session (Mobile: Android SDK onto
 // Developer; Security Lab: tshark/YARA/radare2 onto Developer). Not yet
 // buildable/testable here - see docs/SESSION_RESUME.md section 8.
 manifest({slug:'cad',name:'Espace Plans 3D',icon:'📐',category:'CAD',release:'BETA',summary:'Dessin technique et impression 3D dans le navigateur, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:32768,diskMiB:122880,vramMiB:12288}}),
 manifest({slug:'gaming',name:'Gaming Workspace',icon:'🎮',category:'GAMING',release:'BETA',summary:'Bureau de jeu dans le navigateur : jeu libre fourni, jeux du locataire installés avec son propre compte',technologies:['noVNC','OpenGL','Vulkan 1.2','Opus'],license:'USER_ACCOUNT_REQUIRED',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:3072,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:102400,vramMiB:8192}}),
 // An interactive Ardour/Audacity GUI and VST plugin hosting are
 // intentionally absent from `technologies`: both need the same
 // containerized-remote-desktop runtime this platform doesn't have working
 // GPU rendering support for yet (see docs/SESSION_RESUME.md). What's real:
 // JupyterLab with an ffmpeg build that has genuine audio DSP filters
 // (loudnorm EBU R128 normalization, acompressor, multi-band equalizers),
 // confirmed live with a real processed .wav file. No GPU is used or needed.
 // The renter gets the whole card in a KVM/QEMU virtual machine (VFIO passthrough)
 // and installs their own system, drivers and software under their own licences:
 // GPUbnb ships nothing inside the VM and the host loads no GPU driver or firmware
 // (gpubnb-os/vm-gpu). Screen in the browser through noVNC (MPL-2.0, Debian main)
 // over the same Gateway as every Workspace. No Docker on such a host; VRAM is not
 // measured by a driver there, so it is not a minimum.
 // Shown, never rented: it needs an owner's computer that starts on Linux, and none has been tried.
 manifest({slug:'vm-gpu',name:'Machine virtuelle GPU',icon:'🖥️',category:'DESKTOP',release:'UPCOMING',summary:'Machine virtuelle avec la carte graphique entière (VFIO) : votre système, vos pilotes, écran dans le navigateur',technologies:['KVM','QEMU','VFIO','noVNC'],license:'USER_LICENSE_REQUIRED',minimum:{ramMiB:16384,diskMiB:102400,virtualization:true},recommended:{ramMiB:32768,diskMiB:262144}}),
 manifest({slug:'audio',name:'Espace Audio',icon:'🎧',category:'AUDIO',release:'BETA',summary:'Son, musique et partitions dans le navigateur, avec des logiciels libres installés depuis leur éditeur',technologies:['noVNC','OpenGL','Opus'],license:'INCLUDED_OPEN_SOURCE',minimum:{ramMiB:8192,diskMiB:20480,vramMiB:2048,docker:true,nvidiaRuntime:true},recommended:{ramMiB:16384,diskMiB:102400,vramMiB:4096}}),
]);

export function workspaceManifest(slug:string){return workspaceManifests.find(item=>item.slug===slug);}
