import hashlib,json,os,sys,time
t=time.time(); from pathlib import Path
R=Path(sys.argv[1]); sys.path[:0]=[str(R/"app"),str(R/"app/agent"),str(R/"qualification/pairs")]
import vault, lockbox, taproot
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes
import sys as s; T={"import":round(time.time()-t,2)}
v=vault.Vault.__new__(vault.Vault); v.seed=bytes(range(32)); 
out={}
for a in ("_seed","_keys"): setattr(v,a,bytes(range(32)))
out["hkdf"]=vault.hkdf(bytes(range(32)),"x",64).hex()
for chain in vault.UTXO:
    k=vault.CoinKey(int.from_bytes(vault.hkdf(bytes(range(32)),chain,32),"big")%taproot.N); out[chain]=vault.own_spk(chain,k.public).hex()
t=time.time(); d=hashlib.sha256(b"m").digest(); sig=k.sign(d); T["ecdsa"]=round(time.time()-t,4)
r,sv=__import__("native_regtest").decode_der(sig[:-1]); k._key.public_key().verify(utils.encode_dss_signature(r,sv),d,ec.ECDSA(utils.Prehashed(hashes.SHA256()))); out["ecdsa"]="verified"
t=time.time(); sc=k.schnorr(d); T["schnorr"]=round(time.time()-t,3); out["schnorr"]=len(sc)
out["solana"]=vault.AccountKey(bytes(range(32))).sign(b"message").hex()
t=time.time(); out["scrypt"]=hashlib.scrypt(b"p",salt=b"s"*16,n=2**15,r=8,p=1,maxmem=2**27).hex()[:32]; T["scrypt 2^15"]=round(time.time()-t,2)
out["random"]=len(os.urandom(32))
print("OUT",json.dumps(out,sort_keys=True)); print("TIME",json.dumps(T))
import eth_leg
out={"keccak":[eth_leg.keccak(bytes(range(256))*4)[:0].hex()]+[hashlib.sha256(b"".join(eth_leg.keccak(b"\x81"*n) for n in range(0,300))).hexdigest()],"eth":eth_leg.address(vault.CoinKey(5).public)}
t=time.time(); eth_leg.keccak(b"x"*100); T={"keccak":round(time.time()-t,4)}
print("OUT",json.dumps(out)); print("TIME",json.dumps(T))
