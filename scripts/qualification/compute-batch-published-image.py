"""usage: qualify.py <image@digest> <source commit> <evidence out.json>. Runs the exact published image on this card."""
import sys, json, pathlib, random, subprocess, datetime, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / 'agent'))
from gpubnb_agent import compute_batch as cb
image, commit, out = sys.argv[1:4]
q = lambda f: subprocess.run(['nvidia-smi', f'--query-gpu={f}', '--format=csv,noheader,nounits'], capture_output=True, text=True, check=True).stdout.strip()
uuid = q('uuid'); assert '\n' not in uuid
if '--local' not in sys.argv: subprocess.run(['docker', 'pull', image], check=True, stdout=subprocess.DEVNULL)
rnd = random.Random(20261227); runs = []
for n in (1, 4, 256, 4096, 4096, 4096):
    a = [rnd.randint(-10**6, 10**6) for _ in range(n)]; b = [rnd.randint(-10**6, 10**6) for _ in range(n)]
    t = time.time(); r = cb.run_compute_batch({'operation': 'vector-add-i32', 'a': a, 'b': b}, image=image, admitted_image_digest=image.split('@')[1], leased_gpu_uuid=uuid)
    assert r and r['values'] == [x + y for x, y in zip(a, b)] and r['containerCleaned'] is True
    runs.append({'elements': n, 'gpuMemoryBytes': r['gpuMemoryBytes'], 'verified': True, 'containerCleaned': True, 'seconds': round(time.time() - t, 2)}); print(runs[-1])
json.dump({'date': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'image': image, 'sourceCommit': commit,
  'gpu': q('name'), 'driver': q('driver_version'), 'vramMiB': int(q('memory.total')), 'operation': 'vector-add-i32', 'runs': runs}, open(out, 'w'), indent=1)
