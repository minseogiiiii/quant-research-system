"""R11E read-only, 2024 Ethereum historical liquidation source audit."""
import datetime as dt,hashlib,json,pathlib,time,urllib.request
from collections import Counter,defaultdict
POOL="0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2"
FACTORY="0x1f98431c8ad98523631ae4a59f267346ea31f984"
LIQ="0xe413a321e8681d831f4dbccbca790d2952b56f977908e45be37335533e005286"
SWAP="0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
ASSETS={"0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2":"WETH","0x2260fac5e5542a773aa44fbcfedf7c193bc2c599":"WBTC"}
ENDPOINTS=("https://ethereum-rpc.publicnode.com","https://eth.drpc.org")
DAYS=("2024-01-01","2024-07-01")
LOW=18_000_000; HIGH=20_900_000
CAP=8*1024*1024
ALLOWED={"eth_chainId","eth_getBlockByNumber","eth_getLogs","eth_getTransactionReceipt","eth_call"}
class RPC:
    def __init__(self,url):
        self.url=url; self.n=0; self.blocks={}
    def call(self,method,params):
        if method not in ALLOWED: raise ValueError("read-only methods")
        self.n+=1
        if self.n>250: raise ValueError("RPC request cap")
        body=json.dumps(dict(jsonrpc="2.0",id=self.n,method=method,params=params)).encode()
        req=urllib.request.Request(self.url,data=body,headers={"Content-Type":"application/json","User-Agent":"R11 historical research/1.0"})
        with urllib.request.urlopen(req,timeout=20) as f:
            raw=f.read(CAP+1)
        if len(raw)>CAP: raise ValueError("response cap")
        obj=json.loads(raw)
        if obj.get("error"): raise ValueError("RPC "+str(obj["error"])[:250])
        if obj.get("id")!=self.n or "result" not in obj or obj["result"] is None: raise ValueError("RPC result missing")
        return obj["result"]
    def block(self,n):
        if not LOW<=n<=HIGH: raise ValueError("block bounds")
        if n not in self.blocks:
            obj=self.call("eth_getBlockByNumber",[hex(n),False])
            if int(obj["number"],16)!=n or int(obj["timestamp"],16)>=1735689600: raise ValueError("historical scope")
            self.blocks[n]=obj
        return self.blocks[n]
    def first(self,t):
        lo,hi=LOW,HIGH
        if int(self.block(lo)["timestamp"],16)>=t or int(self.block(hi)["timestamp"],16)<t: raise ValueError("boundary")
        while lo+1<hi:
            m=(lo+hi)//2
            if int(self.block(m)["timestamp"],16)<t: lo=m
            else: hi=m
        return hi
    def logs(self,lo,hi):
        result=[]
        for a in range(lo,hi,500):
            z=min(a+499,hi-1)
            part=self.call("eth_getLogs",[dict(address=POOL,topics=[LIQ],fromBlock=hex(a),toBlock=hex(z))])
            if not isinstance(part,list): raise ValueError("logs response type")
            for l in part:
                if not a<=int(l["blockNumber"],16)<=z: raise ValueError("log outside chunk")
            result.extend(part)
        return sorted(result,key=lambda l:(int(l["blockNumber"],16),int(l["logIndex"],16)))
    def read_word(self,address,selector,block):
        if not LOW<=block<=HIGH: raise ValueError("call scope")
        result=self.call("eth_call",[dict(to=address,data=selector),hex(block)])
        if len(result)!=66: raise ValueError("invalid ABI return")
        return result[2:].lower()

def address(word):
    w=word.removeprefix("0x").lower()
    if len(w)!=64 or w[:24]!="0"*24: raise ValueError("ABI address")
    return "0x"+w[24:]
def words(data,n):
    s=data.removeprefix("0x")
    if len(s)!=64*n: raise ValueError("ABI data length")
    return [s[i:i+64] for i in range(0,len(s),64)]
def signed(w):
    v=int(w,16); return v-(1<<256) if v>=1<<255 else v
def decode(l):
    if l["address"].lower()!=POOL or l["topics"][0].lower()!=LIQ or len(l["topics"])!=4 or l.get("removed",False): raise ValueError("invalid event identity")
    c,d,u=map(address,l["topics"][1:])
    debt,coll,liquidator,receive=words(l["data"],4)
    if int(receive,16) not in (0,1) or min(int(debt,16),int(coll,16))<=0: raise ValueError("invalid liquidation fields")
    return c,d,int(coll,16),bool(int(receive,16))
def canonical(l):
    return [l["blockHash"].lower(),l["transactionHash"].lower(),int(l["logIndex"],16),l["address"].lower(),[x.lower() for x in l["topics"]],l["data"].lower()]
def digest(logs):
    return hashlib.sha256(json.dumps([canonical(x) for x in logs],separators=(",",":")).encode()).hexdigest()
def verified_pool(rpc,p,b,cache):
    key=(p,b)
    if key in cache: return cache[key]
    t0=address(rpc.read_word(p,"0x0dfe1681",b))
    t1=address(rpc.read_word(p,"0xd21220a7",b))
    fee=int(rpc.read_word(p,"0xddca3f43",b),16)
    factory=address(rpc.read_word(p,"0xc45a0155",b))
    if factory!=FACTORY or t0>=t1 or not 0<fee<2**24:
        cache[key]=None; return None
    data="0x1698ee82"+t0[2:].zfill(64)+t1[2:].zfill(64)+hex(fee)[2:].zfill(64)
    mapped=address(rpc.read_word(FACTORY,data,b))
    cache[key]=(t0,t1) if mapped==p else None
    return cache[key]

def audit(day,rpc):
    ts=int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp())
    lo,hi=rpc.first(ts),rpc.first(ts+86400)
    logs=rpc.logs(lo,hi)
    keys={(x["blockHash"],x["logIndex"]) for x in logs}
    if len(keys)!=len(logs): raise ValueError("duplicate event")
    if len(logs)>200: raise ValueError("event cap")
    counts=Counter(); token=Counter(); receipts={}; cache={}; block_ids=set()
    for l in logs:
        c,d,amount,atoken=decode(l)
        bn=int(l["blockNumber"],16); b=rpc.block(bn)
        if not ts<=int(b["timestamp"],16)<ts+86400 or b["hash"].lower()!=l["blockHash"].lower(): raise ValueError("block/log mismatch")
        block_ids.add(bn)
        tx=l["transactionHash"]
        if tx not in receipts:
            receipts[tx]=rpc.call("eth_getTransactionReceipt",[tx])
        rec=receipts[tx]
        if rec["transactionHash"].lower()!=tx.lower() or rec["blockHash"].lower()!=l["blockHash"].lower() or int(rec["status"],16)!=1: raise ValueError("receipt mismatch")
        if sum(canonical(x)==canonical(l) for x in rec["logs"])!=1: raise ValueError("receipt event reconciliation")
        counts["liquidations"]+=1; counts["aToken_received" if atoken else "underlying_received"]+=1
        name=ASSETS.get(c,"OTHER"); token[name]+=1
        if name=="OTHER": continue
        counts["target_asset_events"]+=1
        if atoken: continue
        counts["target_underlying_events"]+=1
        matched=False; unresolved=False
        for s in rec["logs"]:
            if not s["topics"] or s["topics"][0].lower()!=SWAP: continue
            counts["target_same_receipt_swap_candidates"]+=1
            try:
                p=s["address"].lower(); pair=verified_pool(rpc,p,bn,cache)
                if pair is None or c not in pair: continue
                a0,a1,*_=words(s["data"],5)
                vals=(signed(a0),signed(a1)); i=pair.index(c)
                if vals[i]>0 and vals[1-i]<0: matched=True
            except Exception:
                unresolved=True
        if matched: counts["target_events_same_receipt_verified_v3_collateral_input"]+=1
        elif unresolved: counts["target_events_swap_identity_unresolved"]+=1
        else: counts["target_events_no_verified_v3_collateral_input"]+=1
    return dict(day=day,status="PASS",provider=rpc.url,from_block=lo,to_block=hi-1,blocks=hi-lo,unique_event_blocks=len(block_ids),unique_receipts=len(receipts),log_digest=digest(logs),counts=dict(counts),collateral_event_counts=dict(token),rpc_requests=rpc.n)

def selftest():
    assert len(LIQ)==66 and len(SWAP)==66
    assert signed("f"*64)==-1 and signed("0"*63+"1")==1
    assert address("0"*24+"1"*40)=="0x"+"1"*40
    assert len(words("0x"+"0"*256,4))==4

def main():
    selftest()
    results=[]
    for day in DAYS:
        errors=[]; result=None
        for url in ENDPOINTS:
            rpc=RPC(url)
            try:
                if int(rpc.call("eth_chainId",[]),16)!=1: raise ValueError("chain ID")
                result=audit(day,rpc)
                break
            except Exception as exc:
                errors.append(dict(provider=url,error=f"{type(exc).__name__}: {exc}",requests=rpc.n))
        if result is None:
            result=dict(day=day,status="BLOCKED",errors=errors)
        else:
            result["failed_provider_attempts"]=errors
            other=next(x for x in ENDPOINTS if x!=result["provider"])
            rpc=RPC(other)
            try:
                if int(rpc.call("eth_chainId",[]),16)!=1: raise ValueError("chain ID")
                lo,hi=result["from_block"],result["to_block"]+1
                ts=int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp())
                assert int(rpc.block(lo-1)["timestamp"],16)<ts<=int(rpc.block(lo)["timestamp"],16)
                assert int(rpc.block(hi-1)["timestamp"],16)<ts+86400<=int(rpc.block(hi)["timestamp"],16)
                alt=rpc.logs(lo,hi)
                result["cross_provider"]=dict(status="MATCH" if digest(alt)==result["log_digest"] else "MISMATCH",provider=other,logs=len(alt),requests=rpc.n)
            except Exception as exc:
                result["cross_provider"]=dict(status="BLOCKED",provider=other,error=f"{type(exc).__name__}: {exc}",requests=rpc.n)
        results.append(result)
    report=dict(scope="source-only 2024 fixed days; no price outcomes",results=results,
                source_gate=all(x["status"]=="PASS" and x.get("cross_provider",{}).get("status")=="MATCH" for x in results),
                limitations=["RPC providers may share upstream infrastructure; no receipt proof or complete independent chain reconstruction","same-receipt verified V3 collateral input does not trace seized units; no other DEX routes assessed","block timestamp is not historical observation or finality receipt time","no price outcomes or actual fills","no wallet addresses or raw logs persisted"],alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    pathlib.Path("r11e_preflight.json").write_text(json.dumps(report,indent=2)+"\n"); print(json.dumps(report,indent=2))
    return 0 if report["source_gate"] else 1
if __name__=="__main__": raise SystemExit(main())
