# mutation: chaque protection cassee dans une copie doit faire echouer une suite
import subprocess,shutil,sys,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
H=Path.home(); SRC=H/'durcir/asset-exchange'
M=[('app/agent/wallet.py','            reason = self.cover()','            reason = None','test_wallet'),
('app/agent/wallet.py','            if state != "active":','            if state == "unknown":','test_wallet'),
('app/watching.py','body["nonce"] == nonce','True','test_wallet'),
('app/watching.py','body["name"] == name','True','test_wallet'),
('app/watching.py','age <= FRESH else "received"','True else "received"','test_wallet'),
('app/watching.py','package == kept else None','True else None','test_wallet'),
('app/watching.py','            key.verify(bytes.fromhex(r["proof"])','            (lambda *_: None)(bytes.fromhex(r["proof"])','test_wallet'),
('app/watching.py','number >= json.loads(path.read_text())','True','test_wallet'),
('app/agent/wallet.py','known = self.vault({"op": "order-of", "order": r["order"]})','known = None','test_wallet'),
('app/agent/wallet.py','        return "expired" if all(dead)','        return "absent" if all(dead)','test_wallet'),
('app/agent/wallet.py','        if len(answers) < 2:','        if False:','test_wallet'),
('app/agent/wallet.py','            if order["order"] not in known:','            if False:','test_wallet'),
('app/agent/wallet.py','fee += left if left < DUST[chain] else 0','fee += 0','test_wallet'),
('app/agent/vault.py','            if known:\n                require(all','            if known and False:\n                require(all','test_vault'),
('app/agent/vault.py','require(int(done["fee"]) <= int(asked["maxFee"])','require(True','test_vault'),
('app/agent/vault.py','require(asked["network"] == network_id(chain)','require(True','test_vault'),
('app/agent/vault.py','prctl(4, 0, 0, 0, 0)','prctl(4, 1, 0, 0, 0)','test_vault'),
('app/agent/vault.py','min(s, taproot.N - s)','max(s, taproot.N - s)','test_vault'),
('app/hub/watch.py','            if self._once(("old"','            if False and self._once(("old"','test_public'),
('app/hub/watch.py','                self.keeper.admit(r["id"], folder, r)\n','','test_public'),
('app/agent/wallet.py','(chain != "solana" or age > LANDS_WITHIN)','True','test_wallet'),
('app/agent/wallet.py','and age < KNOWN_FOR','','test_wallet'),
('app/agent/wallet.py','        if one["state"] == "sent":  #','        if False:  #','test_wallet'),
('app/agent/wallet.py','if "nonce too low" in str(error).lower()','if False','test_wallet'),
('app/agent/wallet.py','        if not any(dead):','        if not all(dead):','test_wallet'),
('app/agent/wallet.py','self.slow[guard.place] = time.monotonic() + 60','pass','test_wallet')]
def one(i):
    f,a,b,t=M[i]; d=H/f'durcir-mut/{i}'; d.parent.mkdir(exist_ok=True); shutil.rmtree(d,ignore_errors=True); shutil.copytree(SRC,d)
    p=d/f; s=p.read_text(); assert s.count(a)==1,(i,s.count(a),a); p.write_text(s.replace(a,b))
    e=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
    r=subprocess.run([sys.executable,f'app/test/{t}.py'],cwd=d,env=e,capture_output=True,text=True)
    out=[x for x in r.stderr.splitlines() if x.startswith(('FAIL:','ERROR:'))]
    shutil.rmtree(d); return f'{"attrape" if r.returncode else "MANQUE "} {t} | {b.strip()[:60]!r} | {out[:1]}'
with ThreadPoolExecutor(5) as ex:
    for x in ex.map(one,[int(i) for i in sys.argv[1:]] or range(len(M))): print(x)
