"""Independent public indexer feasibility, not a substitute for full source gate."""
import json,pathlib,urllib.request,urllib.parse,time,hashlib,datetime as dt
from r11e_preflight import RPC,POOL,LIQ,DAYS,ENDPOINTS,audit,digest,decode,canonical
INDEX="https://eth.blockscout.com/api"
class IndexedRPC(RPC):
    def __init__(self,url):
        super().__init__(url); self.index_calls=0; self.stage="init"
    def call(self,method,params):
        self.stage=method
        try: return super().call(method,params)
        except Exception as e: raise ValueError(f"{method}: {type(e).__name__}: {e}") from e
    def logs(self,lo,hi):
        result=[]
        for a in range(lo,hi,1000):
            self.stage="indexed getLogs"
            z=min(a+999,hi-1)
            self.index_calls+=1
            if self.index_calls>20: raise ValueError("index request cap")
            query=dict(module="logs",action="getLogs",fromBlock=a,toBlock=z,address=POOL,topic0=LIQ)
            req=urllib.request.Request(INDEX+"?"+urllib.parse.urlencode(query),headers={"User-Agent":"R11 historical research/1.0"})
            with urllib.request.urlopen(req,timeout=25) as f: raw=f.read(2*1024*1024+1)
            if len(raw)>2*1024*1024: raise ValueError("index byte cap")
            obj=json.loads(raw)
            part=obj.get("result")
            if obj.get("status")=="0" and part==[] and "no logs" in obj.get("message","").lower(): continue
            if obj.get("status")!="1" or not isinstance(part,list) or len(part)>=1000: raise ValueError("index failed/truncated: "+str(obj.get("message"))[:120])
            for l in part:
                bn=int(l["blockNumber"],16)
                if not a<=bn<=z: raise ValueError("index chunk scope")
                l["topics"]=[v for v in l["topics"] if v is not None]
                l["blockHash"]=self.block(bn)["hash"]
                decode(l)
                result.append(l)
            time.sleep(.35)
        return sorted(result,key=lambda l:(int(l["blockNumber"],16),int(l["logIndex"],16)))
def main():
    results=[]
    for day in DAYS:
        errors=[]; item=None
        for url in ENDPOINTS:
            rpc=IndexedRPC(url)
            try:
                if int(rpc.call("eth_chainId",[]),16)!=1: raise ValueError("chain mismatch")
                item=audit(day,rpc)
                item.update(index_provider=INDEX,index_requests=rpc.index_calls,cross_provider={"status":"NOT_ESTABLISHED","reason":"index logs plus RPC receipt agreement is not a second complete log enumeration"})
                break
            except Exception as e:
                errors.append(dict(provider=url,stage=rpc.stage,error=f"{type(e).__name__}: {e}",rpc_requests=rpc.n,index_requests=rpc.index_calls))
        if item is None: item=dict(day=day,status="BLOCKED")
        item["failed_attempts"]=errors
        results.append(item)
    report=dict(scope="source-only alternate public indexer feasibility; no returns or holdout",results=results,
        partial_source_pass=all(x["status"]=="PASS" for x in results),source_gate=False,
        limitations=["cannot establish full log completeness from one indexer; block hash added from RPC and receipt matched","historical receipt time absent","same-transaction swap is not traced seized collateral","no raw logs or private addresses stored"],alpha_status="NO_CONFIRMED_EXECUTABLE_ALPHA")
    pathlib.Path("r11e_indexer.json").write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2))
    return 0 if report["partial_source_pass"] else 1
if __name__=="__main__": raise SystemExit(main())
