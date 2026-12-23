"""Check platform templates against the platform's own offline `validate`, plus rules it does not have.

    python check_platform_templates.py <repository root> --agent-deployment <checkout>

For each <group>/<template>/ that has a project/ folder: copy the checkout to a temp dir (the checkout is never
written to), put project/ inside the fixture project, run `agent_pipeline.py validate`, then apply rules (a) to (f).
Exit 0 clean, 1 findings, 2 nothing to check or not a checkout.

`validate` is offline. A clean result means "the pipeline would accept this folder", not "the agent deploys".
"""
import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

FIXTURE = Path(__file__).resolve().parent / "fixture-project"
FIXTURE_NAME, FIXTURE_CONNECTION = "tpl-fixture", "tpl-fixture-models"
FIRST_RUN = "**First run fails by design.**"
OLD_GATEWAY = re.compile(r"\bGATEWAY_\w+")          # \b: the platform's own AI_GATEWAY_URL is not the old setting
SECRET_VALUE = re.compile(r"[A-Za-z0-9+/]{32,}={0,2}")   # 32 or more hex or base64 characters
STATE_VAR = re.compile(r"\s*(AZURE_COSMOS_|REDIS_)")
ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")   # same shape as the platform's


def _rel(p: Path, project: Path) -> str:
    return p.relative_to(project).as_posix()


def _agent_files(project: Path, pattern: str) -> list[Path]:
    return sorted(p for p in project.glob(f"agents/*/{pattern}") if p.is_file())


def _lines(p: Path):
    return enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1)


def _env_values(p: Path):
    """(line number, name, value) of each KEY=VALUE line of a dotenv file."""
    for n, line in _lines(p):
        m = ENV_LINE.match(line)
        if m and not line.lstrip().startswith("#"):
            yield n, m.group(1), m.group(2).strip("\"'")


ADDITIONS = "project-additions.yaml"


def _merge(base, add):
    """Mappings merge key by key, lists append, anything else (a scalar, or mismatched types) is replaced by `add`."""
    if isinstance(base, dict) and isinstance(add, dict):
        return {**base, **{k: _merge(base[k], v) if k in base else v for k, v in add.items()}}
    if isinstance(base, list) and isinstance(add, list):
        return base + add
    return add


def _apply_additions(dest: Path) -> str | None:
    """Merge dest/project-additions.yaml into dest/project.yaml, then remove it. Returns a finding, or None."""
    f = dest / ADDITIONS
    if not f.is_file():
        return None
    try:
        add = yaml.safe_load(f.read_text(encoding="utf-8")) or {}      # an empty file is no additions
    except yaml.YAMLError as e:
        return f"{ADDITIONS}: not valid YAML: {str(e).splitlines()[0]}"
    if not isinstance(add, dict):
        return f"{ADDITIONS}: must be a mapping of project.yaml keys, not a {type(add).__name__}"
    f.unlink()
    (dest / "project.yaml").write_text(yaml.safe_dump(_merge(yaml.safe_load((dest / "project.yaml").read_text(encoding="utf-8")), add),
                                                      sort_keys=False), encoding="utf-8")
    return None


def _validate(project: Path, agent_deployment: Path) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "agent-deployment"
        shutil.copytree(agent_deployment, root, ignore=shutil.ignore_patterns(".git"))
        dest = root / "projects" / FIXTURE_NAME
        shutil.copytree(FIXTURE, dest)
        shutil.copytree(project, dest, dirs_exist_ok=True)
        for p in dest.rglob("*"):       # bytes, not text: keeps CRLF files CRLF
            if p.is_file():
                b = p.read_bytes()
                n = b.replace(b"<project>", FIXTURE_NAME.encode()).replace(b"<connection>", FIXTURE_CONNECTION.encode())
                if n != b:
                    p.write_bytes(n)
        if bad := _apply_additions(dest):       # the merged project would mean nothing, so validate is skipped
            return [bad]
        r = _run(root, "agent_pipeline.py", "validate")
        skills = _skills(root) if (dest / "skills").is_dir() else []
    if r.returncode == 0:
        return skills
    said = [f"validate: {x.strip()}" for x in r.stderr.splitlines() if x.strip() and not x.startswith("Validation failed")]
    # a non-zero exit that says nothing must not read as clean (a crash that wrote no message, or only the header)
    return (said or [f"validate: exited {r.returncode} and printed no message; run it by hand to see why"]) + skills


def _run(root: Path, script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", f"scripts/{script}", *args, FIXTURE_NAME], cwd=root, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


SKILLS_HEADERS = ("Skills validation failed", "Skills scan found problems", "Script tests failed")


def _skills(root: Path) -> list[str]:
    """The platform's own skills commands. `validate` writes its problems to stderr; `scan` (::error:: lines) and
    `test-scripts` ("- " lines) write theirs to stdout. test-scripts isolates each script with `unshare -rn`, so it needs Linux or WSL."""
    out = []
    for cmd in ("validate", "scan", "test-scripts"):
        r = _run(root, "skills_pipeline.py", cmd)
        if r.returncode:
            lines = [x for x in r.stderr.splitlines() if x.strip() and not x.startswith(SKILLS_HEADERS)]
            lines += [x for x in r.stdout.splitlines() if x.startswith(("::error::", "- "))]
            out += [f"skills {cmd}: {x.strip().removeprefix('::error::').removeprefix('- ')}" for x in lines]
    return out


def _rule_a(project: Path) -> list[str]:
    """No old GATEWAY_* setting in src/ or env/ (the platform sets AI_GATEWAY_URL; models go through FoundryChatClient)."""
    out = []
    for p in _agent_files(project, "src/**/*") + _agent_files(project, "env/*"):
        for n, line in _lines(p):
            if m := OLD_GATEWAY.search(line):
                out.append(f"{_rel(p, project)}:{n}: rule (a): {m.group()} is the old gateway setting; use FoundryChatClient")
    return out


def _from_env(node, var: str, assigns: dict) -> bool:
    """Is `node` a read of environment variable `var`: os.environ["VAR"], os.getenv("VAR"), or one variable set from such a read?"""
    if isinstance(node, ast.Name):
        node = assigns.get(node.id)
    return isinstance(node, (ast.Call, ast.Subscript)) and any(
        isinstance(n, ast.Constant) and n.value == var for n in ast.walk(node))


def _rule_b(project: Path) -> list[str]:
    """Every FoundryChatClient(...) takes project_endpoint from FOUNDRY_PROJECT_ENDPOINT and model from AZURE_AI_MODEL_DEPLOYMENT_NAME."""
    out = []
    for p in _agent_files(project, "src/**/*.py"):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue        # rule (h) reports it

        assigns = {t.id: n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
                   for t in n.targets if isinstance(t, ast.Name)}
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)
                     and "FoundryChatClient" in (getattr(n.func, "id", None), getattr(n.func, "attr", None))):
            kw = {k.arg: k.value for k in call.keywords}
            if not (_from_env(kw.get("project_endpoint"), "FOUNDRY_PROJECT_ENDPOINT", assigns)
                    and _from_env(kw.get("model"), "AZURE_AI_MODEL_DEPLOYMENT_NAME", assigns)):
                out.append(f"{_rel(p, project)}:{call.lineno}: rule (b): FoundryChatClient must take project_endpoint "
                           "from FOUNDRY_PROJECT_ENDPOINT and model from AZURE_AI_MODEL_DEPLOYMENT_NAME")
    return out


def _rule_c(project: Path) -> list[str]:
    """No value in env/*.env that looks like a secret (the platform checks names only). The value is never printed."""
    return [f"{_rel(p, project)}:{n}: rule (c): {name} looks like a secret (32 or more hex or base64 characters); "
            "secrets go in Key Vault, read with the agent's identity"
            for p in _agent_files(project, "env/*.env") for n, name, value in _env_values(p)
            if SECRET_VALUE.fullmatch(value)]


def _rule_d(project: Path) -> list[str]:
    """Every golden row is tagged synthetic, so a template's rows are greppable and never mistaken for the client's own.
    A line that is not JSON is skipped here: the platform's validate already reports it."""
    out = []
    for p in _agent_files(project, "eval/*.jsonl"):
        for n, line in _lines(p):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            tags = row.get("tags") if isinstance(row, dict) else None
            if not (isinstance(tags, list) and "synthetic" in tags):
                out.append(f"{_rel(p, project)}:{n}: rule (d): the row is not tagged \"synthetic\"")
    return out


def _rule_e(template: Path, project: Path) -> list[str]:
    """A template that sets Cosmos or Redis state must say in its README that the first run fails (the agent identity
    does not exist until Foundry creates the agent, so the role cannot be granted before the first gate)."""
    state = sorted({name for p in _agent_files(project, "env/*.env") for _, name, _ in _env_values(p) if STATE_VAR.match(name)})
    readme = template / "README.md"
    if state and FIRST_RUN not in (readme.read_text(encoding="utf-8", errors="replace") if readme.is_file() else ""):
        return [f"README.md: rule (e): env sets {', '.join(state)}, so the README must contain the line {FIRST_RUN}"]
    return []


def _shared_dir(template: Path) -> Path:
    """The _shared/ folder next to the template's ancestors (any depth: Python/HostedAgent/expert/<name> or <group>/<name>)."""
    return next((d / "_shared" for d in template.parents if (d / "_shared").is_dir()), template.parents[1] / "_shared")


def _rule_f(template: Path, project: Path) -> list[str]:
    """A file of _shared/shared-session-common/ that also sits in a template's src/ is byte-identical to it."""
    common = _shared_dir(template) / "shared-session-common"
    return [f"{_rel(copy, project)}: rule (f): differs from _shared/shared-session-common/{src.relative_to(common).as_posix()}"
            for src in sorted(p for p in common.rglob("*") if p.is_file())
            for copy in _agent_files(project, f"src/{src.relative_to(common).as_posix()}")
            if copy.read_bytes() != src.read_bytes()]


HOSTED_SRC = ("Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock", "uv.toml", "main.py")


def _is_hosted(agent_yaml: Path) -> bool:
    """kind: hosted in agent.yaml. A file that does not parse, or is not a mapping (a list, a bare string), is not hosted
    here: the platform's `validate` reports it, and the check must keep going and not die with a traceback."""
    try:
        raw = yaml.safe_load(agent_yaml.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return False
    return isinstance(raw, dict) and raw.get("kind") == "hosted"


def _hosted_srcs(project: Path) -> list[Path]:
    """The src/ folder of each hosted agent (kind: hosted in agent.yaml)."""
    return [a.parent / "src" for a in _agent_files(project, "agent.yaml") if _is_hosted(a)]


def _rule_g(project: Path) -> list[str]:
    """A hosted agent's src/ has every file the image build and the container start read. The platform's validate
    checks only Dockerfile and .dockerignore; the Dockerfile also copies pyproject.toml, uv.lock and uv.toml and runs main.py."""
    return [f"{_rel(src / n, project)}: rule (g): missing; the Dockerfile and the container start need it"
            for src in _hosted_srcs(project) for n in HOSTED_SRC if not (src / n).is_file()]


def _rule_h(project: Path) -> list[str]:
    """Every .py under a hosted src/ compiles. CI compiles each hosted src/ and a syntax error fails the pull request.
    compile() in process, not compileall: compileall would write __pycache__ into the template."""
    out = []
    for src in _hosted_srcs(project):
        for p in sorted(src.rglob("*.py")):
            try:
                compile(p.read_bytes(), str(p), "exec")
            except (SyntaxError, ValueError) as e:     # ValueError: a NUL byte in the source
                out.append(f"{_rel(p, project)}:{getattr(e, 'lineno', None) or 1}: rule (h): does not compile: {e.args[0]}")
    return out


def _rule_i(project: Path) -> list[str]:
    """Every smoke test has a non-blank input and a non-empty list must_contain_any. The pipeline's smoke step reads both
    on every entry, after the gateway has switched to the new version, and the platform's validate checks only that one
    entry exists."""
    out = []
    for p in _agent_files(project, "tests.yaml"):
        try:
            tests = yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue                    # the platform's validate reports unreadable YAML
        if not isinstance(tests, list):
            out.append(f"{_rel(p, project)}: rule (i): must be a list of smoke tests (- input: ... must_contain_any: [...])")
            continue
        for n, t in enumerate(tests, 1):
            t = t if isinstance(t, dict) else {}
            words = t.get("must_contain_any")
            if not (isinstance(t.get("input"), str) and t["input"].strip()):
                out.append(f"{_rel(p, project)}: rule (i): test {n} needs a non-blank input")
            if not (isinstance(words, list) and words and all(isinstance(w, str) and w for w in words)):
                out.append(f"{_rel(p, project)}: rule (i): test {n} needs must_contain_any: a non-empty list of words")
    return out


def _rule_j(project: Path) -> list[str]:
    """uv.lock matches pyproject.toml. The Dockerfile runs `uv sync --frozen`, so a dependency added without re-locking
    is not installed. Offline: a lock that is up to date needs no network. Skipped when a file is missing (rule (g))."""
    out = []
    for src in _hosted_srcs(project):
        if not ((src / "pyproject.toml").is_file() and (src / "uv.lock").is_file()):
            continue
        r = subprocess.run(["uv", "lock", "--check", "--offline"], cwd=src, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode:
            why = next((x.strip() for x in reversed((r.stderr or "").splitlines()) if x.strip() and not x.startswith("hint")), "")
            out.append(f"{_rel(src / 'uv.lock', project)}: rule (j): does not match pyproject.toml; run `uv lock` in src/ ({why[:120]})")
    return out


def _in_rule_k(template: Path) -> bool:
    """The novice onboarding template: a folder named *onboarding directly under a `novice` level folder."""
    return template.parent.name == "novice" and template.name.endswith("onboarding")


K_ROWS = ("Tracing", "Tokens", "Tool calls", "Errors", "Correlation", "Version", "Sampling and content", "Alerts", "Views")
K_PROVIDERS = {"template", "pipeline", "gateway", "project", "you"}


def _k_is_rule(line: str) -> bool:
    """The |---|---| line under a table header."""
    s = line.strip()
    return s.startswith("|") and s.endswith("|") and all(re.fullmatch(r":?-{3,}:?", c.strip()) for c in s[1:-1].split("|"))


def _k_cells(line: str) -> list[str] | None:
    """The cells of a markdown table row, or None for a line that is not one (prose, a bullet, the |---| rule)."""
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")) or _k_is_rule(line):
        return None
    return [c.strip() for c in s[1:-1].split("|")]


def _k_name(cell: str) -> str:
    return cell.replace("*", "").replace("`", "").strip().casefold()


def _rule_k(template: Path) -> list[str]:
    """novice/prompt-onboarding opens with the agent onboarding checklist: a table with one row per item and five cells per row
    (row, done when, provided by, how to prove it, where to look). The rule checks the form. It cannot tell whether the
    'provided by' value is the right one, or whether a row can really be proven."""
    if not _in_rule_k(template):
        return []
    readme = template / "README.md"
    rows: dict[str, list[str]] = {}
    in_table = False
    for line in (readme.read_text(encoding="utf-8", errors="replace") if readme.is_file() else "").splitlines():
        cells = _k_cells(line)
        if not in_table:
            in_table = bool(cells) and _k_name(cells[0]) == "row"      # the onboarding table starts at its header row
        elif cells:
            rows.setdefault(_k_name(cells[0]), cells)
        elif line.strip() and not _k_is_rule(line):                     # prose ends the table: a later table is not read
            break
    out = []
    for name in K_ROWS:
        cells = rows.get(name.casefold())
        if cells is None:
            out.append(f"README.md: rule (k): the onboarding table has no row '{name}'")
        elif len(cells) != 5 or not all(cells):
            out.append(f"README.md: rule (k): row '{name}' needs five filled cells (row, done when, provided by, how to prove, where to look)")
        elif cells[2].casefold() not in K_PROVIDERS:
            out.append(f"README.md: rule (k): row '{name}': 'provided by' must be one of {', '.join(sorted(K_PROVIDERS))}")
    return out


def _rule_l(project: Path) -> list[str]:
    """Every agent.yaml states a PII choice. `validate` accepts a missing `pii` (the platform's default is "not checked") and
    judges a block that is there; this rule only asks that a choice was written, so deleting it shows up in review.
    `mode: off` is a choice. A file that does not parse is left to `validate`."""
    out = []
    for p in _agent_files(project, "agent.yaml"):
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        if isinstance(raw, dict) and not raw.get("pii"):
            out.append(f"{_rel(p, project)}: rule (l): no pii block; write one, `pii: {{mode: off}}` if the agent should not be checked")
    return out


CONTENT_OFF = ("ENABLE_SENSITIVE_DATA", "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT")


def _rule_m(project: Path) -> list[str]:
    """A hosted agent keeps prompt and reply text out of traces. The platform's host records it on every span unless
    OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT is false or 0 (agentserver-core: default "true", off only for
    "false"/"0" after .lower(); the same line on hosting b260821 and b261106). `validate` turns every environment value
    into str(value), so a bare `false` reads as "False", which the host also accepts. Reads agent.yaml only: a stage may
    switch content on in env/<stage>.env on purpose. A file that does not parse is left to `validate`."""
    out = []
    for p in _agent_files(project, "agent.yaml"):
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        if not isinstance(raw, dict) or raw.get("kind") != "hosted":
            continue
        env = raw.get("environment") or {}
        for name in CONTENT_OFF:
            if name not in env:
                out.append(f"{_rel(p, project)}: rule (m): environment has no {name}; set it to \"false\" so prompts and replies stay out of traces")
            elif str(env[name]).lower() not in ("false", "0"):
                out.append(f"{_rel(p, project)}: rule (m): {name} is {str(env[name])!r}; the host only reads false or 0 as off, "
                           f"so prompts and replies are recorded")
    return out


def _rule_n(template: Path) -> list[str]:
    """A template's local/fake_model.py equals _shared/fake_model.py (line endings ignored: a Windows checkout must not
    fail). Each hosted template keeps its own copy because local/ is not copied by a client; nothing else stops the copies
    drifting apart. A template without a copy is out of scope."""
    copy = template / "local" / "fake_model.py"
    if not copy.is_file():
        return []
    shared = _shared_dir(template) / "fake_model.py"
    if not shared.is_file():
        return ["local/fake_model.py: rule (n): _shared/fake_model.py, the source of the copies, is missing"]
    if copy.read_bytes().replace(b"\r\n", b"\n") != shared.read_bytes().replace(b"\r\n", b"\n"):
        return ["local/fake_model.py: rule (n): differs from _shared/fake_model.py; copy that file over it"]
    return []


def check_template(template_dir: Path, agent_deployment: Path) -> list[str]:
    """Findings for one template (empty list: clean). template_dir is <repository root>/<Language>/<Type>/<level>/<template>."""
    project = template_dir / "project"
    return (_validate(project, agent_deployment) + _rule_a(project) + _rule_b(project) + _rule_c(project)
            + _rule_d(project) + _rule_e(template_dir, project) + _rule_f(template_dir, project)
            + _rule_g(project) + _rule_h(project) + _rule_i(project) + _rule_j(project) + _rule_k(template_dir)
            + _rule_l(project) + _rule_m(project) + _rule_n(template_dir))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Check platform templates against the platform's own validate.")
    ap.add_argument("templates", type=Path, help="the repository root (the folder that holds Python/, Rust/ and _shared/)")
    ap.add_argument("--agent-deployment", required=True, type=Path, help="a checkout of the agent-deployment repository")
    a = ap.parse_args(argv)
    if not (a.agent_deployment / "scripts" / "agent_pipeline.py").is_file():
        print(f"error: {a.agent_deployment} is not an agent-deployment checkout (scripts/agent_pipeline.py not found)",
              file=sys.stderr)
        return 2
    # A template is any folder, at any depth, that has a project/ folder (outside _shared and outside another project/).
    found = sorted(q.parent for q in a.templates.rglob("project") if q.is_dir()
                   and "_shared" not in q.relative_to(a.templates).parts
                   and "project" not in q.relative_to(a.templates).parts[:-1])
    if not found:
        print(f"nothing to check: no <template>/project/ under {a.templates}", file=sys.stderr)
        return 2
    bad = 0
    for t in found:
        findings = check_template(t, a.agent_deployment)
        bad += bool(findings)
        for f in findings:
            print(f"{t.relative_to(a.templates).as_posix()}: {f}")
    print(f"checked {len(found)} template(s), {bad} with findings")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
