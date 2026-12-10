#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
push-api.py -- 绕过代理，用 GitHub Git Data API 推送当前 HEAD

背景：本机代理对 github.com:443 经常 CONNECT 502 / Empty reply，
     但 api.github.com 直连正常，git push 因此长期不可用。
     本脚本只走 api.github.com（强制不走代理），把本地 HEAD 的 tree 差异
     作为新 commit 追加到远端分支上。

特点：
  - 只传输与远端 tree 有差异的 blob（新增/修改），不改动其它文件
  - commit 的 parent 取远端当前 head，因此远端历史线性前进
  - 支持删除文件（本地有、远端无对应差异也会被显式移除）

用法：
    python tools/push-api.py                 # 默认 repo=linyueweia/zysj, branch=main
    python tools/push-api.py owner/repo main

注意：GitHub 会归一化提交时间到 UTC，所以返回值里的 commit sha 与本机
`git rev-parse HEAD` 不会相同；只要 tree sha 一致，内容就是完全相同的。
"""
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

ENV_CANDIDATES = [
    "D:/Hermes/hermes_data/.env",
    "D:\\Hermes\\hermes_data\\.env",
]


def get_token():
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        return tok.strip()
    for p in ENV_CANDIDATES:
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("GITHUB_TOKEN="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("找不到 GITHUB_TOKEN")


class API:
    def __init__(self, token):
        self.token = token
        # 关键：强制不走系统代理
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, path, method="GET", payload=None, tries=4):
        url = "https://api.github.com" + path
        data = json.dumps(payload).encode() if payload is not None else None
        last = None
        for i in range(tries):
            req = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "zysj-push-api",
            })
            try:
                with self.op.open(req, timeout=40) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")[:300]
                last = "HTTP %d %s" % (e.code, body)
                if e.code in (409, 422, 500, 502, 503):
                    time.sleep(1.5 * (i + 1))
                    continue
                raise SystemExit("API 失败 %s: %s" % (path, last))
            except Exception as e:
                last = str(e)
                time.sleep(1.5 * (i + 1))
        raise SystemExit("API 重试耗尽 %s: %s" % (path, last))


def git(*args):
    return subprocess.run(["git"] + list(args), capture_output=True, text=True,
                          check=True).stdout


def main():
    repo = sys.argv[1] if len(sys.argv) > 1 else "linyueweia/zysj"
    branch = sys.argv[2] if len(sys.argv) > 2 else "main"
    api = API(get_token())

    head = git("rev-parse", "HEAD").strip()
    tree = git("rev-parse", "HEAD^{tree}").strip()
    message = git("log", "-1", "--format=%B", "HEAD").rstrip("\n")
    print("本地 HEAD   :", head)
    print("本地 tree   :", tree)

    ref = api.call("/repos/%s/git/ref/heads/%s" % (repo, branch))
    remote_head = ref["object"]["sha"]
    remote_commit = api.call("/repos/%s/git/commits/%s" % (repo, remote_head))
    remote_tree = remote_commit["tree"]["sha"]
    print("远端 HEAD   :", remote_head)
    print("远端 tree   :", remote_tree)

    if remote_tree == tree:
        print("tree 完全一致，无需推送。")
        return 0

    # 远端现有文件表
    rt = api.call("/repos/%s/git/trees/%s?recursive=1" % (repo, remote_tree))
    remote_files = {e["path"]: e["sha"] for e in rt["tree"] if e["type"] == "blob"}

    # 本地文件表
    local_files = {}
    for line in git("ls-tree", "-r", "HEAD").splitlines():
        meta, path = line.split("\t", 1)
        mode, typ, sha = meta.split()
        local_files[path] = (mode, sha)

    entries = []
    up = 0
    for path, (mode, sha) in sorted(local_files.items()):
        if remote_files.get(path) == sha:
            continue
        blob = base64.b64encode(open(path, "rb").read()).decode()
        new = api.call("/repos/%s/git/blobs" % repo, "POST",
                       {"content": blob, "encoding": "base64"})
        entries.append({"path": path, "mode": mode, "type": "blob", "sha": new["sha"]})
        print("  + %-52s %s" % (path, new["sha"][:10]))
        up += 1

    deleted = 0
    for path in sorted(set(remote_files) - set(local_files)):
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
        print("  - %s" % path)
        deleted += 1

    if not entries:
        print("无差异。")
        return 0
    print("上传 %d 个 blob，删除 %d 个" % (up, deleted))

    new_tree = api.call("/repos/%s/git/trees" % repo, "POST",
                        {"base_tree": remote_tree, "tree": entries})
    new_commit = api.call("/repos/%s/git/commits" % repo, "POST", {
        "message": message,
        "tree": new_tree["sha"],
        "parents": [remote_head],
    })
    api.call("/repos/%s/git/refs/heads/%s" % (repo, branch), "PATCH",
             {"sha": new_commit["sha"], "force": False})

    print("\n推送完成")
    print("  remote commit:", new_commit["sha"])
    print("  remote tree  :", new_tree["sha"], "(= 本地 tree" ,
          "OK)" if new_tree["sha"] == tree else "!!! 不一致)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
