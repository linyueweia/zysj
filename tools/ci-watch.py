import json, time, urllib.request, sys, re, os

ENV = "D:/Hermes/hermes_data/.env"
tok = None
with open(ENV, encoding="utf-8", errors="replace") as f:
    for line in f:
        if line.startswith("GITHUB_TOKEN="):
            tok = line.split("=", 1)[1].strip().strip('"').strip("'")
            break
if not tok:
    sys.exit("no token")

op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def api(path, raw=False):
    r = urllib.request.Request("https://api.github.com" + path,
        headers={"Authorization": "Bearer " + tok,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "zysj-ci"})
    resp = op.open(r, timeout=60)
    if raw:
        return resp.read().decode("utf-8", "replace")
    return json.load(resp)

latest = api("/repos/linyueweia/zysj/actions/runs?per_page=1")
RUN = latest["workflow_runs"][0]["id"]
print(f"watch run #{latest['workflow_runs'][0]['run_number']} id={RUN} "
      f"head={latest['workflow_runs'][0]['head_sha'][:8]}")
f = None
for i in range(90):  # up to ~22 min
    try:
        f = api(f"/repos/linyueweia/zysj/actions/runs/{RUN}")
        st = f["status"]
        print(f"[{i*15:>4}s] status={st} conclusion={f['conclusion']}", flush=True)
        if st == "completed":
            break
    except Exception as e:
        print("poll err", e, flush=True)
    time.sleep(15)

if not f or f.get("status") != "completed":
    print("TIMEOUT")
    sys.exit(1)

print("\n===== 汇总 =====")
print("conclusion:", f["conclusion"])
js = api(f"/repos/linyueweia/zysj/actions/runs/{RUN}/jobs")
jobs = js["jobs"]
for job in jobs:
    print(f"\n--- job: {job['name']}  [{job['conclusion']}]  id={job['id']}")
    for s in job["steps"]:
        print(f"    {s['number']:>2}. {s['name']:<34} {s['conclusion']}")

bad = [j for j in jobs if j["conclusion"] not in ("success", "skipped")]
if bad:
    print("\n===== 失败日志（仅失败 job，尾部 200 行）=====")
    for job in bad:
        try:
            txt = api(f"/repos/linyueweia/zysj/actions/jobs/{job['id']}/logs", raw=True)
        except Exception as e:
            print("log fetch err", e)
            continue
        lines = txt.splitlines()
        print(f"\n########## {job['name']} ##########")
        print("\n".join(lines[-200:]))
