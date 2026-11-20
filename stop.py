import json
from urllib.request import Request,urlopen
from platform_config import ROOT

if __name__=="__main__":
    session=json.loads((ROOT/"runtime"/"session.json").read_text(encoding="utf-8"))
    req=Request(f'http://{session["api_host"]}:{session["api_port"]}/shutdown',data=b'{}',headers={"Authorization":"Bearer "+session["token"],"Content-Type":"application/json"})
    with urlopen(req,timeout=5) as response: print(response.read().decode())
