#!/usr/bin/env python3
"""Pre-flight for an agent-deployment repository: finds missing setup before you merge an agent folder.

Read-only: it only makes GET calls (gh api, az rest / show / list) and changes nothing.
Needs Python 3, and the gh and az command lines signed in (gh auth login, az login).

  1 GitHub variables      the variables the pipeline reads exist on the environment (ACR_NAME: hosted agents only)
  2 Agent app role        the pipeline identity holds agents.all on the gateway's agent app
  3 Registry pull         hosted agents: the registry exists and the Foundry project's identity holds AcrPull on it
  4 Models                model and judge_model are <connection>/<model> from project.yaml models.allowed; no <placeholder> left
  5 Evaluator deployment  code_evaluator_deployment (else the judge) is a deployment in the agents Foundry account
  6 Token budget          your tokens_per_minute shares fit what other projects leave of each model's capacity
  7 Foundry User          the Foundry project's identity holds Foundry User on its project (live evaluation needs it)

Each check prints PASS, FAIL or SKIP (could not be checked); FAIL adds the fix or who must act. Exit code 1 if any FAIL.

Example:
  python preflight.py --repo my-org/agent-deployment --project my-project \\
      --agent-deployment ../agent-deployment --agents-dir ./my-agent
"""
import argparse, functools, json, re, shutil, subprocess, sys, time
from pathlib import Path

FOUNDRY_USER = "53ca6127-db72-4b80-b1b0-d745d6d5456d"
REQUIRED = ["AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID", "APIM_RESOURCE_GROUP", "APIM_NAME",
            "FOUNDRY_SUBSCRIPTION_ID", "FOUNDRY_RESOURCE_GROUP", "FOUNDRY_ACCOUNT", "AGENTS_APP_ID"]   # what the workflows read unconditionally
GRAPH, ARM = "https://graph.microsoft.com/v1.0/", "https://management.azure.com"

class Unreadable(Exception):
    """A gh or az call that failed: str() is the short reason, .full the whole error text."""
    def __init__(self, short, full=""):
        super().__init__(short)
        self.full = full or short

@functools.lru_cache(maxsize=None)
def run(*cmd):
    exe = shutil.which(cmd[0]) or shutil.which(cmd[0] + ".exe")   # WSL: the Windows tools
    if not exe:
        raise Unreadable(f"{cmd[0]} not found on PATH")
    pre = []
    if exe.lower().endswith(".cmd"):   # cmd.exe chokes on ( ) in a URL: start az's own Python instead
        py = Path(exe).parent.parent / "python.exe"
        exe, pre = (str(py), ["-IBm", "azure.cli"]) if py.exists() else (exe, [])
    for n in range(5):   # az against some resource groups resets the connection: retry
        time.sleep(3 * n)
        try:
            p = subprocess.run([exe, *pre, *cmd[1:]], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        except subprocess.TimeoutExpired:
            raise Unreadable(f"{cmd[0]} timed out")
        if p.returncode == 0:
            return json.loads(p.stdout) if p.stdout.strip() else None
        if "10054" not in p.stderr and "Connection aborted" not in p.stderr:
            break
    lines = [x for x in p.stderr.splitlines() if x.strip()]
    short = next((x for x in reversed(lines) if re.match(r"[\w.]+(Error|Exception)\b", x)), None) if "Traceback" in p.stderr else \
        next((x for x in lines if x.startswith(("ERROR", "gh:"))), lines[-1] if lines else f"exit {p.returncode}")
    raise Unreadable(short[:300], p.stderr)

def az(*a):
    return run("az", *a, "-o", "json")

def get(url, *params):   # query parameters go in --url-parameters: a bare & would break on Windows
    return az("rest", "--method", "GET", "--url", url, *(("--url-parameters", *params) if params else ()))

def notfound(e):
    return bool(re.search(r"not ?found|could not be found|\b404\b", e.full, re.I))

def v(c, name):   # a GitHub environment variable the checks need
    if c.vars_err or not c.vars.get(name):
        raise Unreadable(c.vars_err or f"variable {name} is not set on {c.env} (see check 1)")
    return c.vars[name]

# ---- reading the YAML files: block-style YAML, just the few keys the checks need (no PyYAML) -------------------------
def read(path):
    try:
        t = Path(path).read_text(encoding="utf-8").replace("\r", "") + "\n"
    except OSError:
        return ""
    return re.sub(r"(?m)(^|[ \t])#.*$", "", t)   # comments out

def top(t, key):   # a top-level scalar
    m = re.search(rf"(?m)^{key}:[ \t]*(\S.*?)[ \t]*$", t)
    return m[1].strip("'\"") if m else ""

def sect(t, key):   # the indented lines under a top-level key
    m = re.search(rf"(?m)^{key}:[ \t]*\n((?:[ \t]+\S.*\n|[ \t]*\n)*)", t)
    return m[1] if m else ""

def load_project(t):
    models, fp = sect(t, "models"), re.search(r"(?m)^[ \t]+project:[ \t]*(\S+)", sect(t, "foundry"))
    conn = re.search(r"(?m)^[ \t]+connection:[ \t]*(\S+)", models)
    allowed = {}
    for item in re.split(r"(?m)^[ \t]*- name:[ \t]*", models)[1:]:
        n = lambda k: int((re.search(rf"{k}:[ \t]*(\d+)", item) or [0, 0])[1])
        allowed[item.split()[0].strip("'\"")] = (n("tokens_per_minute"), n("tokens_per_day"))
    return {"connection": conn[1] if conn else "platform-models", "allowed": allowed, "foundry": fp[1] if fp else ""}

def load_agent(d):
    t = read(d / "agent.yaml")
    ef = top(t, "evals_file")
    ev = read(d / ef) if ef else ""
    return {"name": top(t, "name") or d.name, "model": top(t, "model"), "has_evals": bool(ev),
            "hosted": top(t, "kind") == "hosted" and bool(re.search(r"(?m)^container:", t)),   # image built in the registry
            "judge": top(ev, "judge_model"), "code_dep": top(ev, "code_evaluator_deployment"),
            "code_ev": bool(re.search(r"type:[ \t]*(code|custom)\b", ev)),   # these run through the code evaluator deployment
            "placeholders": sorted(set(re.findall(r"<[A-Za-z][^<>\s]*>", t + ev)))}

def agent_dirs(path):
    p = Path(path)
    return [p] if (p / "agent.yaml").exists() else sorted(d for d in p.glob("*") if (d / "agent.yaml").exists())

def judge_of(c, a):   # the platform: the evals.yaml judge_model, else <connection>/EVAL_JUDGE_MODEL (default gpt-5.1)
    return a["judge"] or f"{(c.proj or {}).get('connection', 'platform-models')}/{c.vars.get('EVAL_JUDGE_MODEL') or 'gpt-5.1'}"

def fproject(c):
    """(resource id, principal id) of the Foundry project, or None if onboarding has not created it yet."""
    rid = (f"/subscriptions/{v(c, 'FOUNDRY_SUBSCRIPTION_ID')}/resourceGroups/{v(c, 'FOUNDRY_RESOURCE_GROUP')}/providers/"
           f"Microsoft.CognitiveServices/accounts/{v(c, 'FOUNDRY_ACCOUNT')}/projects/{c.fproj}")
    try:
        r = get(ARM + rid, "api-version=2025-06-01")
    except Unreadable as e:
        if notfound(e):
            return None
        raise
    return rid, (r.get("identity") or {}).get("principalId")

def need(c, agents=True):
    if not c.proj:
        raise Unreadable(f"needs projects/{c.project}/project.yaml (give --agent-deployment)")
    if agents and not c.agents:
        raise Unreadable("no agents found (give --agent-deployment or --agents-dir)")

# ---- the checks: each returns (PASS | FAIL | SKIP, one line, fix or how to check by hand) ----------------------------
def check_vars(c):
    if c.vars_err:
        raise Unreadable(c.vars_err)
    hosted = [a["name"] for a in c.agents if a["hosted"]]
    need = REQUIRED + (["ACR_NAME"] if hosted else [])
    miss = [n for n in need if not c.vars.get(n)]
    if miss:
        return "FAIL", f"not set on {c.env}: {', '.join(miss)}" + (f" (ACR_NAME: hosted agent {', '.join(hosted)})" if "ACR_NAME" in miss else ""), \
            "the platform team sets each: " + "; ".join(f"gh variable set {n} --env {c.env} --repo {c.repo} --body <value>" for n in miss)
    return "PASS", f"{len(need)} required variables set on {c.env}" + ("" if hosted else " (ACR_NAME not needed: no hosted agent)"), ""

def check_app_role(c):
    app, me = v(c, "AGENTS_APP_ID"), v(c, "AZURE_CLIENT_ID")
    by_hand = f"Entra admin center > Enterprise applications > {app} > Users and groups: the pipeline identity {me} must be listed"
    try:
        sp = get(GRAPH + f"servicePrincipals(appId='{app}')", "$select=id,displayName,appRoles")
        pipe = get(GRAPH + f"servicePrincipals(appId='{me}')", "$select=id,displayName")
        held = get(GRAPH + f"servicePrincipals/{sp['id']}/appRoleAssignedTo", "$top=999")["value"]
    except Unreadable as e:
        if notfound(e):
            return "FAIL", f"no service principal for AGENTS_APP_ID {app} or AZURE_CLIENT_ID {me} in this tenant", "the platform team fixes the variable"
        return "SKIP", f"Microsoft Graph refused the read ({e}), usual for a guest account", by_hand
    roles = {r["id"]: r["value"] for r in sp["appRoles"]}
    mine = sorted(roles.get(x["appRoleId"], "?") for x in held if x["principalId"] == pipe["id"])
    ok = {"agents.all", f"agent.{c.project}.all"} & set(mine) or (c.agents and all(f"agent.{c.project}.{a['name']}" in mine for a in c.agents))
    if ok:
        return "PASS", f"{pipe['displayName']} holds {', '.join(mine)} on {sp['displayName']}", ""
    rid = next((i for i, n in roles.items() if n == "agents.all"), "<agents.all role id>")
    return "FAIL", f"{pipe['displayName']} holds {', '.join(mine) or 'no role'} on {sp['displayName']} (register and the smoke test need agents.all or agent.{c.project}.all)", \
        f"an owner of the agent app runs: az rest --method POST --url {GRAPH}servicePrincipals/{sp['id']}/appRoleAssignedTo " \
        f"--body '{{\"principalId\":\"{pipe['id']}\",\"resourceId\":\"{sp['id']}\",\"appRoleId\":\"{rid}\"}}'"

def check_registry(c):
    hosted = [a["name"] for a in c.agents if a["hosted"]]
    if not hosted:
        return "SKIP", "no hosted agent (kind: hosted with container:)", ""
    if not c.vars_err and not c.vars.get("ACR_NAME"):
        return "SKIP", "ACR_NAME is not set (see check 1)", ""
    acr, sub = v(c, "ACR_NAME"), v(c, "AZURE_SUBSCRIPTION_ID")
    try:
        reg = az("acr", "show", "-n", acr, "--subscription", sub)
    except Unreadable as e:
        if notfound(e):
            return "FAIL", f"registry {acr} (ACR_NAME) is not in subscription {sub}", "the platform team corrects ACR_NAME or creates the registry"
        raise
    pr = fproject(c)
    fix = lambda pid: f'az role assignment create --assignee-object-id {pid} --assignee-principal-type ServicePrincipal --role AcrPull --scope {reg["id"]}'
    if not pr or not pr[1]:
        return "SKIP", f"registry {acr} exists; Foundry project {c.fproj} does not exist yet, so its identity is unknown", \
            "after onboarding creates it, the platform team runs: " + fix("<project identity>")
    roles = az("role", "assignment", "list", "--scope", reg["id"], "--assignee-object-id", pr[1], "--include-inherited", "--query", "[].roleDefinitionName")
    if "AcrPull" in roles:
        return "PASS", f"registry {acr} exists; project {c.fproj} identity holds AcrPull", ""
    return "FAIL", f"project {c.fproj} identity {pr[1]} lacks AcrPull on {acr}: the hosted image cannot be pulled", "the platform team runs: " + fix(pr[1])

def check_models(c):
    bad = [f"{a['name']}: placeholder left: {' '.join(a['placeholders'])}" for a in c.agents if a["placeholders"]]
    if not bad:
        need(c)
    for a in c.agents if c.proj else []:
        for what, ref in [("model", a["model"])] + ([("judge_model", judge_of(c, a))] if a["has_evals"] else []):
            conn, _, m = ref.partition("/")
            if "<" in ref:
                continue   # reported above
            if not m or conn != c.proj["connection"]:
                bad.append(f"{a['name']}: {what} '{ref}' must be {c.proj['connection']}/<model> (project.yaml models.connection)")
            elif m not in c.proj["allowed"]:
                bad.append(f"{a['name']}: {what} '{ref}': {m} is not in project.yaml models.allowed ({', '.join(c.proj['allowed'])})")
    if bad:
        return "FAIL", "; ".join(bad), "edit agent.yaml and evals.yaml (owner, model, judge_model), or ask the platform team to add the model to project.yaml models.allowed"
    return "PASS", f"{len(c.agents)} agent(s): model and judge_model use {c.proj['connection']}/<allowed model>", ""

def check_eval_deployment(c):
    todo = [a for a in c.agents if a["code_dep"] or (a["has_evals"] and a["code_ev"])]
    if not todo:
        return "SKIP", "no agent sets code_evaluator_deployment or has code evaluators", ""
    acct = v(c, "FOUNDRY_ACCOUNT")
    have = sorted(d["name"] for d in az("cognitiveservices", "account", "deployment", "list", "-g", v(c, "FOUNDRY_RESOURCE_GROUP"), "-n", acct, "--subscription", v(c, "FOUNDRY_SUBSCRIPTION_ID")))
    out, bad = [], []
    for a in todo:
        name = a["code_dep"] or judge_of(c, a)
        src = "code_evaluator_deployment" if a["code_dep"] else "not set, so the judge_model is used"
        out.append(f"{a['name']} uses '{name}' ({src})")
        if "<" not in name and name not in have:
            bad.append(f"{out[-1]}: no such deployment in {acct}")
    if bad:
        return "FAIL", "; ".join(bad) + f". {acct} has: {', '.join(have) or 'no deployments'}", \
            "the platform team creates that deployment in the agents account, or set code_evaluator_deployment in evals.yaml to one that exists (else evaluation fails: model resource is not found)"
    return "PASS", "; ".join(out) + f"; found in {acct}", ""

def check_budget(c):
    need(c, agents=False)
    sub = c.vars.get("APIM_SUBSCRIPTION_ID") or v(c, "AZURE_SUBSCRIPTION_ID")
    url = f"{ARM}/subscriptions/{sub}/resourceGroups/{v(c, 'APIM_RESOURCE_GROUP')}/providers/Microsoft.ApiManagement/service/{v(c, 'APIM_NAME')}/namedValues"
    r = get(url, "api-version=2024-05-01", "$filter=startswith(name,'model-')", "$top=100")
    if r.get("nextLink"):
        raise Unreadable("the gateway has more than 100 model entries: not checked")
    nv = [(x["name"], json.loads(x["properties"]["value"])) for x in r["value"] if x["name"].startswith(("model-meta-", "model-limit-"))]
    meta = {j["name"]: j for n, j in nv if n.startswith("model-meta-")}
    limits = [j for n, j in nv if n.startswith("model-limit-") and j.get("project") != c.project]
    rows, bad = [], []
    for m, (tpm, tpd) in c.proj["allowed"].items():
        if not tpm:
            continue   # a classic ML model: calls, not tokens
        if m not in meta:
            bad.append(f"{m} is not registered on the gateway")
            continue
        cap = int(meta[m].get("capacity_tpm") or 0)
        others = sum(x.get("tokens_per_minute", 0) for x in limits if x.get("model") == m)
        rows.append(f"{m}: other projects {others:,} + {c.project} {tpm:,} = {others + tpm:,} of {cap:,} tokens/min "
                    f"(per day, not a limit that returns 429: {c.project} {tpd:,}, others {sum(x.get('tokens_per_day', 0) for x in limits if x.get('model') == m):,})")
        if others + tpm > cap:
            bad.append(f"{m} asks {tpm:,} tokens/min, only {max(cap - others, 0):,} free")
    if bad:
        return "FAIL", "; ".join(bad) + "\n      " + "\n      ".join(rows), "lower tokens_per_minute in project.yaml models.allowed, or ask the platform team for more capacity (onboarding refuses: Not enough capacity)"
    return "PASS", "within capacity\n      " + "\n      ".join(rows), ""

def check_foundry_user(c):
    pr = fproject(c)
    if not pr or not pr[1]:
        return "SKIP", f"Foundry project {c.fproj} does not exist yet (use-case onboarding creates it)", "after onboarding, run this again"
    roles = az("role", "assignment", "list", "--scope", pr[0], "--assignee-object-id", pr[1], "--include-inherited", "--query", "[].roleDefinitionId")
    if any(r.endswith(FOUNDRY_USER) for r in roles):
        return "PASS", f"project {c.fproj} identity holds Foundry User on its project", ""
    return "FAIL", f"project {c.fproj} identity {pr[1]} lacks Foundry User: live evaluation fails with 'lacks AIServices/assets/read'", \
        f'the platform team runs: az role assignment create --assignee-object-id {pr[1]} --assignee-principal-type ServicePrincipal --role "Foundry User" --scope {pr[0]}'

CHECKS = [("GitHub variables", check_vars), ("Agent app role", check_app_role), ("Registry pull", check_registry), ("Models", check_models),
          ("Evaluator deployment", check_eval_deployment), ("Token budget", check_budget), ("Foundry User", check_foundry_user)]

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="OWNER/NAME of the agent-deployment repository")
    ap.add_argument("--env", default="agent-dev", help="GitHub environment of the pipeline (default agent-dev)")
    ap.add_argument("--project", required=True, help="the project folder name: projects/<project>")
    ap.add_argument("--agent-deployment", help="a local checkout of the repository (reads projects/<project>)")
    ap.add_argument("--agents-dir", help="an agent folder, or a folder of agent folders, not merged yet")
    c = ap.parse_args()
    c.vars, c.vars_err = {}, ""
    try:
        c.vars = {x["name"]: x["value"] for x in run("gh", "api", f"repos/{c.repo}/environments/{c.env}/variables?per_page=100")["variables"]}
    except Unreadable as e:
        c.vars_err = f"cannot read the variables of {c.env} in {c.repo}: {e}"
    pdir = Path(c.agent_deployment or ".") / "projects" / c.project
    c.proj = load_project(read(pdir / "project.yaml")) if c.agent_deployment and (pdir / "project.yaml").exists() else None
    dirs = (agent_dirs(pdir / "agents") if c.agent_deployment else []) + (agent_dirs(c.agents_dir) if c.agents_dir else [])
    c.agents = list({a["name"]: a for a in map(load_agent, dirs)}.values())   # an unmerged agent replaces a merged one of the same name
    c.fproj = (c.proj or {}).get("foundry") or c.project
    print(f"preflight: {c.repo} / {c.env} / project {c.project} / agents: {', '.join(a['name'] for a in c.agents) or 'none found'}")
    count = dict.fromkeys(("PASS", "FAIL", "SKIP"), 0)
    for i, (title, fn) in enumerate(CHECKS, 1):
        try:
            st, msg, fix = fn(c)
        except Exception as e:   # could not be read: never a FAIL
            st, msg, fix = "SKIP", f"could not check: {e}", ""
        count[st] += 1
        print(f"{st:<4}  {i} {title}: {msg}")
        if fix and st != "PASS":
            print(f"      {'fix' if st == 'FAIL' else 'by hand'}: {fix}")
    print(f"{count['PASS']} PASS, {count['FAIL']} FAIL, {count['SKIP']} SKIP")
    sys.exit(1 if count["FAIL"] else 0)

if __name__ == "__main__":
    main()
