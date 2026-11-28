import json
from urllib.request import Request, urlopen
from sensor_platform.platform_config import ROOT

if __name__ == "__main__":
    path = ROOT / "runtime" / "session.json"
    try:
        session = json.loads(path.read_text(encoding="utf-8"))
        req = Request(f'http://{session["api_host"]}:{session["api_port"]}/shutdown',
                      data=b'{}', headers={"Authorization": "Bearer " + session["token"],
                                          "Content-Type": "application/json"})
        with urlopen(req, timeout=5) as response:
            print(response.read().decode())
    except FileNotFoundError:
        print("No launcher session; checking for a leftover dashboard next.")
    except (OSError, ValueError, KeyError):
        print("Backend shutdown request unavailable; checking for a leftover dashboard next.")
