import json, sys, urllib.request, zipfile, io, re

ENV = "D:/Hermes/hermes_data/.env"
tok = None
with open(ENV, encoding="utf-8", errors="replace") as f:
    for line in f:
        if line.startswith("GITHUB_TOKEN="):
            tok = line.split("=", 1)[1].strip().strip('"').strip("'")
            break

class NoAuthRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            for k in ("Authorization", "authorization"):
                try:
                    new.remove_header(k)
                except Exception:
                    pass
            new.headers.pop("Authorization", None)
        return new

op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoAuthRedirect())

def api_raw(path):
    r = urllib.request.Request("https://api.github.com" + path,
        headers={"Authorization": "Bearer " + tok,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "zysj-ci"})
    return op.open(r, timeout=90).read()

run_id = int(sys.argv[1]) if len(sys.argv) > 1 else 0
if run_id:
    data = api_raw(f"/repos/linyueweia/zysj/actions/runs/{run_id}/logs")
    z = zipfile.ZipFile(io.BytesIO(data))
    names = [n for n in z.namelist() if n.endswith(".txt")]
    for n in names:
        txt = z.read(n).decode("utf-8", "replace")
        if "编译并校验 DTB" not in n and "build-dtb" not in n:
            continue
        print("=" * 70)
        print("FILE:", n)
        print("=" * 70)
        lines = txt.splitlines()
        # 只保留编译段：从 cpp 开始到失败点附近
        start = 0
        for i, l in enumerate(lines):
            if "== 2. cpp" in l or "== 1. 装配" in l:
                start = i
                break
        print("\n".join(lines[start:start + 160]))
