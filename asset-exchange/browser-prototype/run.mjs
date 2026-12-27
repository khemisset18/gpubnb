import { loadPyodide } from "pyodide";
const t=Date.now(); const py=await loadPyodide(); await py.loadPackage(["cryptography","hashlib"],{messageCallback(){}}); console.log("start ms",Date.now()-t);
py.mountNodeFS("/code",process.argv[2]); py.FS.writeFile("/keccak_pure.py",(await import("node:fs")).readFileSync("keccak_pure.py","utf8")); py.FS.writeFile("/probe.py",(await import("node:fs")).readFileSync("probe.py","utf8"));
try { await py.runPythonAsync(`
import sys,types
missing=[]
for n in ("fcntl","resource","ssl"):
    try: __import__(n)
    except ImportError: missing.append(n); m=types.ModuleType(n); sys.modules[n]=m
print("MISSING",missing)
sys.path.insert(0,"/")
import hashlib,keccak_pure
_new=hashlib.new
class K:
    def __init__(s,d): s.d=d
    def digest(s): return keccak_pure.keccak256(s.d)
hashlib.new=lambda n,d=b"",**k: K(d) if n=="KECCAK-256" else _new(n,d,**k)
sys.argv=["probe","/code"]; exec(open("/probe.py").read(),{"__name__":"probe"})`); } catch(e){ console.log(String(e).slice(-900)); }
process.exit(0);
