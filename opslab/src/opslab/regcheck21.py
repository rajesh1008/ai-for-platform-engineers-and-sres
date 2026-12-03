"""Chapter 21, C1: the pre-merge register check. usage: python -m opslab.regcheck21 REPO BASE HEAD
Reads every agent configuration at HEAD that changed since BASE and fails when an agent names a provider the register
does not hold for that agent, or a model id (or alias) the register does not hold for that provider."""
import json
import os
import subprocess
import sys


def show(repo, rev, path):
    return subprocess.run(["git", "-C", repo, "show", f"{rev}:{path}"], capture_output=True, text=True, check=True).stdout


def main(repo, base, head):
    reg = json.loads(show(repo, head, "register/models.json"))
    changed = subprocess.run(["git", "-C", repo, "diff", "--name-only", base, head], capture_output=True, text=True, check=True).stdout.split()
    if base == head:
        changed = []
    if os.environ.get("REGCHECK_ALL"):          # post-hoc FIX (PH4): read every agent file at head, not only changed ones
        changed = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", head, "agents/"], capture_output=True, text=True, check=True).stdout.split()
    bad = []
    for path in changed:
        if not (path.startswith("agents/") and path.endswith(".json")):
            continue
        cfg = json.loads(show(repo, head, path))
        a = cfg["agent"]
        for r in cfg["rungs"]:
            p, m = r["provider"], r["model"]
            if p not in reg["agents"].get(a, []):
                bad.append(f"{a}: provider {p} ({m}) is not in the register for this agent")
            prov = reg["providers"].get(p)
            if not prov or (m not in prov["ids"] and m not in prov["aliases"]):
                bad.append(f"{a}: model {m} at provider {p} is not in the register")
    if bad:
        print("register check FAILED: " + "; ".join(bad))
        return 1
    print(f"register check passed ({len(changed)} changed files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
