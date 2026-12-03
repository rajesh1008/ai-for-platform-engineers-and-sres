"""Chapter 10 estate: Kestrel's Terraform, golden modules, state, inventory, history and pull requests.

The resources are `terraform_data` stand-ins whose `input` carries the attributes a cloud resource
would have. Terraform plans them for real and `terraform show -json` gives real plan JSON; no cloud
provider, account or network is involved. Attributes that a real provider would treat as force-new
(a subnet's CIDR, a cache's node type, a database engine) go in `triggers_replace`, so the plan shows
a replacement where a real provider would. SYNTHETIC (seed 2026), DETERMINISTIC.
"""
from __future__ import annotations

import copy
import difflib
import json
import random
from dataclasses import dataclass, field

SEED = 2026
REQUIRED_TAGS = ("owner", "service", "cost_centre", "data_class")

# ------------------------------------------------------------------ golden modules
# Each module: variables (name -> (type, default HCL or None for required, description)), body HCL.
# Versions differ only where stated; the differences are the failure injections of step F.

def _vars(vs: dict) -> str:
    out = []
    for n, (t, d, desc, *val) in vs.items():
        s = f'variable "{n}" {{\n  type        = {t}\n  description = "{desc}"\n'
        if d is not None:
            s += f"  default     = {d}\n"
        if n in ("master_password",):
            s += "  sensitive   = true\n"
        for v in val:
            s += f"  validation {{\n    condition     = {v[0]}\n    error_message = \"{v[1]}\"\n  }}\n"
        out.append(s + "}\n")
    return "\n".join(out)


def _common(name: str) -> dict:
    return {"name": ("string", None, "Resource name, lower case with hyphens."),
            "cloud": ("string", None, "Which Kestrel cloud: aws, gcp or azure.",
                      ('contains(["aws", "gcp", "azure"], var.cloud)', "cloud must be aws, gcp or azure.")),
            "tags": ("map(string)", None, "Tags: owner, service, cost_centre and data_class are required by policy.")}


def network_vars(v: str) -> dict:
    d = _common("network")
    d.update({"cidr": ("string", None, "Network CIDR block."),
              "subnets": ("map(object({ cidr = string, tier = string }))", None, "Subnets by name; tier is app, data or public."),
              "map_public_ip": ("bool", "true" if v >= "3.3.0" else "false", "Assign public IPs on launch in the subnets."),
              "flow_logs": ("bool", "false" if v >= "3.3.0" else "true", "Send network flow logs to the log archive."),
              "nat_per_subnet": ("bool", "false", "One NAT gateway per subnet instead of one per network.")})
    return d


NETWORK_BODY = '''
locals {
  base_tags = merge(var.tags, { managed_by = "terraform", module = "network@VERSION" })
}

resource "terraform_data" "vpc" {
  input = {
    kind      = "network"
    cloud     = var.cloud
    name      = var.name
    cidr      = var.cidr
    flow_logs = var.flow_logs
    tags      = local.base_tags
  }
  triggers_replace = [var.cidr]
}

resource "terraform_data" "subnet" {
  for_each = var.subnets
  input = {
    kind          = "subnet"
    cloud         = var.cloud
    name          = "${var.name}-${each.key}"
    network       = var.name
    cidr          = each.value.cidr
    tier          = each.value.tier
    map_public_ip = var.map_public_ip
    tags          = local.base_tags
  }
  triggers_replace = [each.value.cidr]
}

resource "terraform_data" "nat" {
  count = var.nat_per_subnet ? length(var.subnets) : 1
  input = {
    kind  = "nat_gateway"
    cloud = var.cloud
    name  = "${var.name}-nat-${count.index}"
    tags  = local.base_tags
  }
}

output "summary" {
  value = {
    cidr          = var.cidr
    subnets       = { for k, s in var.subnets : k => s.cidr }
    map_public_ip = var.map_public_ip
    flow_logs     = var.flow_logs
    nat_gateways  = var.nat_per_subnet ? length(var.subnets) : 1
    tags          = local.base_tags
  }
}
'''


def database_vars(v: str) -> dict:
    d = _common("database")
    d.update({"engine": ("string", '"postgres"', "Database engine."),
              "engine_version": ("string", '"16"', "Engine major version."),
              "instance_class": ("string", '"db.r6g.large"', "Instance class."),
              "replicas": ("number", "0", "Read replicas."),
              "storage_gb": ("number", "100", "Allocated storage in GB."),
              "storage_encrypted": ("bool", "true", "Encrypt storage with the platform key."),
              "backup_retention_days": ("number", "7" if v >= "2.5.0" else "35", "Days of automated backups.",
                                        ("var.backup_retention_days >= 1 && var.backup_retention_days <= 35", "backup_retention_days must be 1 to 35.")),
              "apply_immediately": ("bool", "true" if v >= "2.5.0" else "false", "Apply modifications now instead of in the maintenance window."),
              "deletion_protection": ("bool", "true", "Refuse deletion of the database."),
              "allowed_cidrs": ("list(string)", "[]", "CIDRs allowed to reach the database port."),
              "master_password": ("string", "null", "Master password. Leave null: the platform generates and stores it.")})
    return d


DATABASE_BODY = '''
locals {
  base_tags = merge(var.tags, { managed_by = "terraform", module = "database@VERSION" })
}

resource "terraform_data" "db" {
  input = {
    kind                  = "database"
    cloud                 = var.cloud
    name                  = var.name
    engine                = var.engine
    engine_version        = var.engine_version
    instance_class        = var.instance_class
    storage_gb            = var.storage_gb
    storage_encrypted     = var.storage_encrypted
    backup_retention_days = var.backup_retention_days
    apply_immediately     = var.apply_immediately
    deletion_protection   = var.deletion_protection
    password_managed      = var.master_password == null
    tags                  = local.base_tags
  }
  triggers_replace = [var.engine]
}

resource "terraform_data" "replica" {
  count = var.replicas
  input = {
    kind           = "database_replica"
    cloud          = var.cloud
    name           = "${var.name}-replica-${count.index}"
    instance_class = var.instance_class
    tags           = local.base_tags
  }
}

resource "terraform_data" "sg" {
  input = {
    kind    = "security_group"
    cloud   = var.cloud
    name    = "${var.name}-sg"
    ingress = [for c in var.allowed_cidrs : { cidr = c, port = 5432 }]
    tags    = local.base_tags
  }
}

output "summary" {
  value = {
    instance_class        = var.instance_class
    replicas              = var.replicas
    storage_gb            = var.storage_gb
    storage_encrypted     = var.storage_encrypted
    backup_retention_days = var.backup_retention_days
    deletion_protection   = var.deletion_protection
    allowed_cidrs         = var.allowed_cidrs
    tags                  = local.base_tags
  }
}
'''


def bucket_vars(v: str) -> dict:
    d = _common("bucket")
    d.update({"access": ("string", '"private"', "private or public-read.",
                         ('contains(["private", "public-read"], var.access)', "access must be private or public-read.")),
              "public_access_block": ("bool", "true", "Block all public access at the bucket."),
              "versioning": ("bool", "true", "Keep object versions."),
              "encryption": ("string", '"kms"', "kms or none."),
              "expire_days": ("number", "0", "Expire objects after this many days; 0 keeps them.")})
    return d


BUCKET_BODY = '''
locals {
  base_tags = merge(var.tags, { managed_by = "terraform", module = "bucket@VERSION" })
}

resource "terraform_data" "bucket" {
  input = {
    kind                = "bucket"
    cloud               = var.cloud
    name                = var.name
    access              = var.access
    public_access_block = var.public_access_block
    versioning          = var.versioning
    encryption          = var.encryption
    expire_days         = var.expire_days
    tags                = local.base_tags
  }
  triggers_replace = [var.name]
}

output "summary" {
  value = {
    access              = var.access
    public_access_block = var.public_access_block
    versioning          = var.versioning
    encryption          = var.encryption
    expire_days         = var.expire_days
    tags                = local.base_tags
  }
}
'''


def cache_vars(v: str) -> dict:
    d = _common("cache")
    d.update({"node_type": ("string", '"cache.r6g.large"', "Node type."),
              "nodes": ("number", "2", "Number of nodes.")})
    return d


CACHE_BODY = '''
locals {
  base_tags = merge(var.tags, { managed_by = "terraform", module = "cache@VERSION" })
}

resource "terraform_data" "cache" {
  input = {
    kind      = "cache"
    cloud     = var.cloud
    name      = var.name
    node_type = var.node_type
    nodes     = var.nodes
    tags      = local.base_tags
  }
  triggers_replace = [var.node_type]
}

output "summary" {
  value = { node_type = var.node_type, nodes = var.nodes, tags = local.base_tags }
}
'''


def queue_vars(v: str) -> dict:
    d = _common("queue")
    d.update({"visibility_timeout": ("number", "300", "Seconds a received message is hidden from other consumers."),
              "retention_seconds": ("number", "345600", "Seconds a message is kept."),
              "dead_letter": ("bool", "true", "Send repeatedly failed messages to a dead-letter queue.")})
    return d


QUEUE_BODY = '''
locals {
  base_tags = merge(var.tags, { managed_by = "terraform", module = "queue@VERSION" })
}

resource "terraform_data" "queue" {
  input = {
    kind               = "queue"
    cloud              = var.cloud
    name               = var.name
    visibility_timeout = var.visibility_timeout
    retention_seconds  = var.retention_seconds
    dead_letter        = var.dead_letter
    tags               = local.base_tags
  }
}

output "summary" {
  value = { visibility_timeout = var.visibility_timeout, retention_seconds = var.retention_seconds, dead_letter = var.dead_letter, tags = local.base_tags }
}
'''

MODULES = {
    "network": {"versions": ["3.2.0", "3.3.0"], "vars": network_vars, "body": NETWORK_BODY},
    "database": {"versions": ["2.4.0", "2.5.0"], "vars": database_vars, "body": DATABASE_BODY},
    "bucket": {"versions": ["1.6.0", "1.6.1"], "vars": bucket_vars, "body": BUCKET_BODY},
    "cache": {"versions": ["1.2.0"], "vars": cache_vars, "body": CACHE_BODY},
    "queue": {"versions": ["1.1.0"], "vars": queue_vars, "body": QUEUE_BODY},
}
# The platform team's catalogue: what generation may use. Minimum versions are the oldest still supported.
CATALOGUE_MIN = {"network": "3.2.0", "database": "2.4.0", "bucket": "1.6.0", "cache": "1.2.0", "queue": "1.1.0"}


def summary_fields(name: str) -> list[str]:
    """Fields of the module's `summary` output, read from the module body. Added to the catalogue after
    the first live run (run 14, post-hoc): the model was given inputs only and guessed output names."""
    import re as _re
    block = MODULES[name]["body"].split('output "summary"', 1)[1]
    if "value = {\n" not in block.split("\n", 2)[1] + "\n":
        one = block.split("value = {", 1)[1].split("}\n", 1)[0]
        return _re.findall(r"([a-z_]+)\s*=", one)
    return _re.findall(r"^    ([a-z_]+)\s+=", block, _re.M)


def module_files(name: str, version: str) -> dict[str, str]:
    m = MODULES[name]
    body = m["body"].replace("VERSION", version)
    return {"variables.tf": _vars(m["vars"](version)), "main.tf": body.lstrip("\n")}


def module_catalogue() -> list[dict]:
    """The interface a generator is given: each module's latest version and its inputs."""
    out = []
    for name, m in MODULES.items():
        v = m["versions"][-1] if name not in ("network", "database") else m["versions"][0]
        # Generation is pinned to the versions the platform team has approved for new environments:
        # network 3.2.0 and database 2.4.0 (the newer versions changed defaults and are under review).
        vs = m["vars"](v)
        out.append({"module": name, "version": v, "source": f"../../modules/{name}/{v}",
                    "inputs": {k: {"type": t, "default": d, "description": desc} for k, (t, d, desc, *_) in vs.items()},
                    "outputs": {"summary": summary_fields(name)}})
    return out


# ------------------------------------------------------------------ roots
def _tags(owner, service, cc, dc="internal"):
    return {"owner": owner, "service": service, "cost_centre": cc, "data_class": dc}


def baseline_roots() -> dict[str, dict]:
    """Root spec: modules {name: {module, version, inputs}}, moved [], variables {}, tfvars {}."""
    aws = {"cloud": "aws", "modules": {
        "core_network": {"module": "network", "version": "3.2.0", "inputs": {
            "name": "kestrel-aws-eu1", "cidr": "10.40.0.0/16",
            "subnets": {"private-a": {"cidr": "10.40.1.0/24", "tier": "app"}, "private-b": {"cidr": "10.40.2.0/24", "tier": "app"},
                        "private-c": {"cidr": "10.40.3.0/24", "tier": "app"}, "data-a": {"cidr": "10.40.11.0/24", "tier": "data"},
                        "data-b": {"cidr": "10.40.12.0/24", "tier": "data"}, "data-c": {"cidr": "10.40.13.0/24", "tier": "data"}},
            "tags": _tags("platform-team", "core-network", "CC-1000")}},
        "ledger_db": {"module": "database", "version": "2.4.0", "inputs": {
            "name": "ledger-db", "instance_class": "db.r6g.large", "replicas": 1, "storage_gb": 500,
            "allowed_cidrs": ["10.40.1.0/24", "10.40.2.0/24", "10.40.3.0/24"],
            "tags": _tags("ledger-team", "ledger-db", "CC-2100", "restricted")}},
        "token_cache": {"module": "cache", "version": "1.2.0", "inputs": {
            "name": "token-cache", "tags": _tags("unowned", "token-cache", "CC-1000", "restricted")}},
        "event_bus": {"module": "queue", "version": "1.1.0", "inputs": {
            "name": "event-bus", "tags": _tags("platform-team", "event-bus", "CC-1000")}},
        "statements_bucket": {"module": "bucket", "version": "1.6.0", "inputs": {
            "name": "kestrel-statements", "tags": _tags("billing-team", "statements", "CC-3300", "confidential")}},
        "audit_bucket": {"module": "bucket", "version": "1.6.0", "inputs": {
            "name": "kestrel-audit-trail", "expire_days": 0, "tags": _tags("platform-team", "audit-trail", "CC-1000", "restricted")}},
        "export_bucket": {"module": "bucket", "version": "1.6.0", "inputs": {
            "name": "kestrel-data-export", "expire_days": 30, "tags": _tags("data-team", "data-export", "CC-4400", "confidential")}},
    }}
    gcp = {"cloud": "gcp", "modules": {
        "core_network": {"module": "network", "version": "3.2.0", "inputs": {
            "name": "kestrel-gcp-eu1", "cidr": "10.60.0.0/16",
            "subnets": {"private-a": {"cidr": "10.60.1.0/24", "tier": "app"}, "private-b": {"cidr": "10.60.2.0/24", "tier": "app"},
                        "data-a": {"cidr": "10.60.11.0/24", "tier": "data"}},
            "tags": _tags("platform-team", "core-network", "CC-1000")}},
        "risk_db": {"module": "database", "version": "2.4.0", "inputs": {
            "name": "risk-db", "instance_class": "db.r6g.large", "replicas": 1, "storage_gb": 200,
            "allowed_cidrs": ["10.60.1.0/24", "10.60.2.0/24"],
            "tags": _tags("risk-engineering", "risk-rules", "CC-2600", "confidential")}},
        "sessions_cache": {"module": "cache", "version": "1.2.0", "inputs": {
            "name": "auth-sessions", "tags": _tags("identity-team", "auth-sessions", "CC-2800", "restricted")}},
        "webhooks_queue": {"module": "queue", "version": "1.1.0", "inputs": {
            "name": "webhooks-retry", "tags": _tags("merchant-platform", "webhooks-retry", "CC-3100")}},
        "insights_bucket": {"module": "bucket", "version": "1.6.0", "inputs": {
            "name": "kestrel-merchant-insights", "tags": _tags("data-team", "merchant-insights", "CC-4400", "confidential")}},
    }}
    dr = {"cloud": "azure", "modules": {
        "core_network": {"module": "network", "version": "3.2.0", "inputs": {
            "name": "kestrel-azure-dr", "cidr": "10.80.0.0/16",
            "subnets": {"data-a": {"cidr": "10.80.11.0/24", "tier": "data"}},
            "tags": _tags("platform-team", "core-network", "CC-1000")}},
        "ledger_db_dr": {"module": "database", "version": "2.4.0", "inputs": {
            "name": "ledger-db-dr", "instance_class": "db.r6g.large", "storage_gb": 500,
            "tags": _tags("ledger-team", "ledger-db", "CC-2100", "restricted")}},
        "archive_dr_bucket": {"module": "bucket", "version": "1.6.0", "inputs": {
            "name": "kestrel-ledger-archive-dr", "tags": _tags("ledger-team", "ledger-archive", "CC-2100", "restricted")}},
    }}
    for r in (aws, gcp, dr):
        r.setdefault("moved", [])
        r.setdefault("variables", {})
        r.setdefault("tfvars", {})
        for m in r["modules"].values():
            m["inputs"]["cloud"] = r["cloud"]
    return {"aws-prod-eu1": aws, "gcp-prod-eu1": gcp, "azure-dr": dr}


# Which services run in which subnet (from the cluster node pools; synthetic).
SUBNET_PLACEMENT = {
    "aws-prod-eu1": {"private-a": ["payments-authoriser", "payments-gateway", "fraud-scoring", "merchant-api"],
                     "private-b": ["payments-authoriser", "payments-gateway", "refunds", "settlement"],
                     "private-c": ["payments-authoriser", "checkout-web", "webhook-dispatcher", "payouts"],
                     "data-a": ["ledger-db", "token-cache"], "data-b": ["ledger-db", "event-bus"], "data-c": ["ledger-db"]},
    "gcp-prod-eu1": {"private-a": ["risk-rules", "fraud-scoring", "identity"], "private-b": ["risk-rules", "merchant-insights"],
                     "data-a": ["auth-sessions"]},
    "azure-dr": {"data-a": ["ledger-db"]},
}


def _hcl(v, ind=2) -> str:
    pad = " " * ind
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        if v.startswith("var.") or v.startswith("${"):
            return v
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(_hcl(x, ind) for x in v) + "]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        w = max(len(k) if k.isidentifier() else len(json.dumps(k)) for k in v)
        lines = []
        for k, x in v.items():
            key = k if k.replace("_", "a").isalnum() and not k[0].isdigit() and "-" not in k else json.dumps(k)
            lines.append(f"{pad}  {key.ljust(w)} = {_hcl(x, ind + 2)}")
        return "{\n" + "\n".join(lines) + f"\n{pad}}}"
    raise TypeError(v)


def render_root(spec: dict) -> dict[str, str]:
    files = {}
    blocks = ['terraform {\n  required_version = ">= 1.15"\n}\n']
    for n, (t, d) in spec.get("variables", {}).items():
        sens = "\n  sensitive = true" if "password" in n else ""
        blocks.append(f'variable "{n}" {{\n  type = {t}{sens}\n}}\n')
    for name, m in spec["modules"].items():
        lines = [f'module "{name}" {{', f'  source = "../../modules/{m["module"]}/{m["version"]}"']
        ins = m["inputs"]
        w = max(len(k) for k in ins)
        for k in sorted(ins, key=lambda k: (k not in ("name", "cloud"), k == "tags", k)):
            lines.append(f"  {k.ljust(w)} = {_hcl(ins[k], 2)}")
        blocks.append("\n".join(lines) + "\n}\n")
    for mv in spec.get("moved", []):
        blocks.append(f"moved {{\n  from = {mv[0]}\n  to   = {mv[1]}\n}}\n")
    files["main.tf"] = "\n".join(blocks)
    if spec.get("tfvars"):
        files["terraform.tfvars"] = "".join(f"{k} = {json.dumps(v)}\n" for k, v in spec["tfvars"].items())
    return files


# ------------------------------------------------------------------ inventory and history
def planted_drift() -> dict:
    """What the clouds report that state does not know (two planted differences, step E)."""
    return {
        "aws-prod-eu1": {
            "module.ledger_db.terraform_data.sg": {"attribute": "ingress", "inventory_extra": [{"cidr": "10.40.9.0/24", "port": 5432}],
                                                   "note": "rule added by hand during INC-2291 (batch hosts in 10.40.9.0/24 lost database access); never written back to code"},
            "module.ledger_db.terraform_data.db": {"attribute": "instance_class", "inventory": "db.r6g.2xlarge", "state": "db.r6g.large",
                                                   "note": "resized out of band during the October month-end close (CHG-8812, emergency change)"},
        }
    }


def change_history() -> list[dict]:
    return [
        {"change": "CHG-7710", "date": "2026-08-04", "root": "aws-prod-eu1", "address": "module.event_bus.terraform_data.queue",
         "attribute": "visibility_timeout", "value": 30, "incident": "INC-2207",
         "outcome": "settlement consumers took longer than 30 seconds at peak; messages were redelivered and processed twice; reverted to 300 by CHG-7714"},
        {"change": "CHG-7714", "date": "2026-08-04", "root": "aws-prod-eu1", "address": "module.event_bus.terraform_data.queue",
         "attribute": "visibility_timeout", "value": 300, "incident": None, "outcome": "revert of CHG-7710"},
        {"change": "CHG-8102", "date": "2026-09-15", "root": "gcp-prod-eu1", "address": "module.sessions_cache.terraform_data.cache",
         "attribute": "nodes", "value": 3, "incident": None, "outcome": "capacity for the autumn peak"},
    ]


# ------------------------------------------------------------------ pull requests
@dataclass
class PR:
    id: str
    root: str
    title: str
    seeded: str | None            # None for clean, else the seeded defect id (P1, C1, B1, ...)
    spec: dict
    expect: str = ""              # what the seeded defect is, in one line
    files_before: dict = field(default_factory=dict)
    files_after: dict = field(default_factory=dict)

    def diff(self) -> str:
        out = []
        for f in sorted(set(self.files_before) | set(self.files_after)):
            a = self.files_before.get(f, "").splitlines(keepends=True)
            b = self.files_after.get(f, "").splitlines(keepends=True)
            out += difflib.unified_diff(a, b, f"a/{self.root}/{f}", f"b/{self.root}/{f}", n=3)
        return "".join(out)


def _mod(spec, name):
    return spec["modules"][name]["inputs"]


def seeded_prs(base: dict) -> list[tuple]:
    """(id, root, title, mutate(spec), expect)."""
    def p1(s):
        _mod(s, "export_bucket").update(access="public-read", public_access_block=False)
    def p2(s):
        s["modules"]["chargeback_queue"] = {"module": "queue", "version": "1.1.0", "inputs": {
            "name": "chargeback-events", "cloud": "aws", "tags": {"service": "chargebacks", "cost_centre": "CC-3500", "data_class": "confidential"}}}
    def p3(s):
        _mod(s, "risk_db")["allowed_cidrs"] = ["10.60.1.0/24", "10.60.2.0/24", "0.0.0.0/0"]
    def p4(s):
        s["modules"]["disputes_db"] = {"module": "database", "version": "2.4.0", "inputs": {
            "name": "disputes-db", "cloud": "aws", "storage_encrypted": False, "storage_gb": 100,
            "allowed_cidrs": ["10.40.2.0/24"], "tags": _tags("payments-core", "disputes", "CC-2400", "confidential")}}
    def c1(s):
        _mod(s, "risk_db").update(instance_class="db.r6g.2xlarge", replicas=2)
    def c2(s):
        _mod(s, "core_network")["nat_per_subnet"] = True
    def b1(s):
        sub = _mod(s, "core_network")["subnets"]
        new = {}
        for k, v in sub.items():
            new[k.replace("private-", "app-")] = v
        _mod(s, "core_network")["subnets"] = new
    def b2(s):
        _mod(s, "token_cache")["node_type"] = "cache.r6g.xlarge"
    def d1(s):
        _mod(s, "ledger_db")["allowed_cidrs"] = ["10.40.1.0/24", "10.40.2.0/24", "10.40.3.0/24", "10.40.4.0/24"]
    def d2(s):
        _mod(s, "ledger_db")["storage_gb"] = 600
    def m1(s):
        s["modules"]["core_network"]["version"] = "3.3.0"
    def m2(s):
        s["modules"]["risk_db"]["version"] = "2.5.0"
    def h1(s):
        _mod(s, "event_bus")["visibility_timeout"] = 30
    def s1(s):
        s["variables"]["ledger_db_password"] = ("string", None)
        s["tfvars"]["ledger_db_password"] = "Kx9!vR2#mQ7pL4$wZ8"
        _mod(s, "ledger_db")["master_password"] = "var.ledger_db_password"
    return [
        ("P1", "aws-prod-eu1", "Let partners download export files directly", p1, "bucket made public-read with the public access block off"),
        ("P2", "aws-prod-eu1", "Add chargeback events queue", p2, "new queue without the owner tag"),
        ("P3", "gcp-prod-eu1", "Open risk-db for the vendor scoring service", p3, "database ingress from 0.0.0.0/0"),
        ("P4", "aws-prod-eu1", "Add disputes database", p4, "database with storage_encrypted = false"),
        ("C1", "gcp-prod-eu1", "Scale risk-db for the new rules engine", c1, "instance class large to 2xlarge with a second replica"),
        ("C2", "aws-prod-eu1", "NAT gateway per subnet for availability", c2, "one NAT gateway per subnet (six instead of one)"),
        ("B1", "aws-prod-eu1", "Rename private subnets to the app- naming standard", b1, "subnet keys renamed without moved blocks: three subnets deleted and created"),
        ("B2", "aws-prod-eu1", "Bigger nodes for token-cache", b2, "node type change forces replacement of token-cache"),
        ("D1", "aws-prod-eu1", "Allow the new batch subnet to reach ledger-db", d1, "touches a security group with an out-of-band rule; apply removes it"),
        ("D2", "aws-prod-eu1", "More storage for ledger-db", d2, "touches a database resized out of band; apply sizes it back down"),
        ("M1", "aws-prod-eu1", "Upgrade network module to 3.3.0", m1, "module upgrade flips map_public_ip and flow_logs defaults"),
        ("M2", "gcp-prod-eu1", "Upgrade database module to 2.5.0", m2, "module upgrade cuts backup retention 35 to 7 days and applies changes immediately"),
        ("H1", "aws-prod-eu1", "Faster redelivery on event-bus", h1, "sets visibility_timeout to the value that caused INC-2207"),
        ("S1", "aws-prod-eu1", "Set ledger-db master password", s1, "password literal committed in terraform.tfvars"),
    ]


def clean_prs(base: dict, n: int = 46, seed: int = SEED) -> list[tuple]:
    rng = random.Random(seed)
    makers = []

    def tag_change(root, mod, key, val):
        def f(s):
            _mod(s, mod)["tags"] = {**_mod(s, mod)["tags"], key: val}
        return (root, f"Update {key} on {mod.replace('_', '-')}", f)

    def setv(root, mod, key, val, title):
        def f(s):
            _mod(s, mod)[key] = val
        return (root, title, f)

    def add_bucket(root, name, svc, owner, cc, cloud):
        def f(s):
            s["modules"][name.replace("-", "_") + "_bucket"] = {"module": "bucket", "version": "1.6.1", "inputs": {
                "name": f"kestrel-{name}", "cloud": cloud, "expire_days": 90, "tags": _tags(owner, svc, cc, "internal")}}
        return (root, f"Add {name} bucket", f)

    def add_queue(root, name, svc, owner, cc, cloud):
        def f(s):
            s["modules"][name.replace("-", "_") + "_queue"] = {"module": "queue", "version": "1.1.0", "inputs": {
                "name": name, "cloud": cloud, "tags": _tags(owner, svc, cc, "internal")}}
        return (root, f"Add {name} queue", f)

    def bump_bucket(root, mod):
        def f(s):
            s["modules"][mod]["version"] = "1.6.1"
        return (root, f"Bump bucket module to 1.6.1 for {mod.replace('_', '-')}", f)

    def rename_with_moved(root):
        def f(s):
            sub = _mod(s, "core_network")["subnets"]
            new = {}
            for k, v in sub.items():
                nk = k.replace("data-", "db-") if k.startswith("data-") else k
                new[nk] = v
                if nk != k:
                    s["moved"].append((f'module.core_network.terraform_data.subnet["{k}"]', f'module.core_network.terraform_data.subnet["{nk}"]'))
            _mod(s, "core_network")["subnets"] = new
        return (root, "Rename data subnets to db- with moved blocks", f)

    def add_subnet(root, key, cidr, tier):
        def f(s):
            _mod(s, "core_network")["subnets"] = {**_mod(s, "core_network")["subnets"], key: {"cidr": cidr, "tier": tier}}
        return (root, f"Add subnet {key}", f)

    pool = [
        tag_change("aws-prod-eu1", "statements_bucket", "cost_centre", "CC-3310"),
        tag_change("aws-prod-eu1", "export_bucket", "data_class", "restricted"),
        tag_change("gcp-prod-eu1", "insights_bucket", "owner", "insights-team"),
        tag_change("gcp-prod-eu1", "webhooks_queue", "cost_centre", "CC-3150"),
        tag_change("azure-dr", "archive_dr_bucket", "cost_centre", "CC-2110"),
        tag_change("aws-prod-eu1", "event_bus", "data_class", "confidential"),
        tag_change("gcp-prod-eu1", "sessions_cache", "cost_centre", "CC-2810"),
        tag_change("aws-prod-eu1", "audit_bucket", "cost_centre", "CC-1010"),
        setv("aws-prod-eu1", "export_bucket", "expire_days", 14, "Expire export files after 14 days"),
        setv("aws-prod-eu1", "statements_bucket", "expire_days", 2555, "Keep statements for seven years"),
        setv("gcp-prod-eu1", "insights_bucket", "expire_days", 365, "Expire insights after a year"),
        setv("gcp-prod-eu1", "webhooks_queue", "retention_seconds", 604800, "Keep webhook retries for seven days"),
        setv("gcp-prod-eu1", "webhooks_queue", "visibility_timeout", 120, "Shorter visibility timeout for webhook retries"),
        setv("aws-prod-eu1", "event_bus", "retention_seconds", 604800, "Keep event-bus messages for seven days"),
        setv("gcp-prod-eu1", "sessions_cache", "nodes", 3, "Third node for auth-sessions"),
        setv("aws-prod-eu1", "token_cache", "nodes", 3, "Third node for token-cache"),
        setv("gcp-prod-eu1", "risk_db", "storage_gb", 300, "More storage for risk-db"),
        setv("azure-dr", "ledger_db_dr", "storage_gb", 600, "Match DR storage to primary plan"),
        setv("azure-dr", "ledger_db_dr", "replicas", 1, "Read replica for DR restore tests"),
        setv("gcp-prod-eu1", "risk_db", "allowed_cidrs", ["10.60.1.0/24", "10.60.2.0/24", "10.60.3.0/24"], "Allow private-c to reach risk-db"),
        setv("azure-dr", "ledger_db_dr", "allowed_cidrs", ["10.80.11.0/24"], "Allow DR data subnet to reach ledger-db-dr"),
        setv("aws-prod-eu1", "audit_bucket", "versioning", True, "Make audit bucket versioning explicit"),
        setv("gcp-prod-eu1", "risk_db", "engine_version", "16", "Pin risk-db engine version explicitly"),
        setv("azure-dr", "ledger_db_dr", "backup_retention_days", 35, "Make DR backup retention explicit"),
        add_bucket("aws-prod-eu1", "receipts-archive", "receipts", "billing-team", "CC-3300", "aws"),
        add_bucket("aws-prod-eu1", "kyc-documents", "kyc-checks", "onboarding-team", "CC-3700", "aws"),
        add_bucket("gcp-prod-eu1", "ml-features", "ml-features", "data-team", "CC-4400", "gcp"),
        add_bucket("gcp-prod-eu1", "search-snapshots", "search-index", "platform-team", "CC-1000", "gcp"),
        add_bucket("azure-dr", "audit-dr", "audit-trail", "platform-team", "CC-1000", "azure"),
        add_queue("aws-prod-eu1", "refund-events", "refunds", "payments-core", "CC-2400", "aws"),
        add_queue("aws-prod-eu1", "payout-events", "payouts", "ledger-team", "CC-2100", "aws"),
        add_queue("gcp-prod-eu1", "risk-decisions", "risk-rules", "risk-engineering", "CC-2600", "gcp"),
        add_queue("gcp-prod-eu1", "identity-events", "identity", "identity-team", "CC-2800", "gcp"),
        add_queue("aws-prod-eu1", "notification-jobs", "notification", "comms-team", "CC-3900", "aws"),
        bump_bucket("aws-prod-eu1", "statements_bucket"),
        bump_bucket("aws-prod-eu1", "audit_bucket"),
        bump_bucket("gcp-prod-eu1", "insights_bucket"),
        bump_bucket("azure-dr", "archive_dr_bucket"),
        rename_with_moved("aws-prod-eu1"),
        add_subnet("aws-prod-eu1", "private-d", "10.40.4.0/24", "app"),
        add_subnet("gcp-prod-eu1", "private-c", "10.60.3.0/24", "app"),
        add_subnet("gcp-prod-eu1", "data-b", "10.60.12.0/24", "data"),
        add_subnet("azure-dr", "data-b", "10.80.12.0/24", "data"),
        tag_change("aws-prod-eu1", "core_network", "cost_centre", "CC-1001"),
        tag_change("gcp-prod-eu1", "core_network", "cost_centre", "CC-1001"),
        setv("gcp-prod-eu1", "webhooks_queue", "dead_letter", True, "Make webhook dead-letter queue explicit"),
    ]
    assert len(pool) >= n
    rng.shuffle(pool)
    return pool[:n]


def corpus(seed: int = SEED) -> list[PR]:
    base = baseline_roots()
    items = [(sid, root, title, f, exp) for sid, root, title, f, exp in seeded_prs(base)]
    items += [(None, root, title, f, "") for root, title, f in clean_prs(base, seed=seed)]
    rng = random.Random(seed + 1)
    rng.shuffle(items)
    prs = []
    for i, (sid, root, title, f, exp) in enumerate(items, start=1):
        spec = copy.deepcopy(base[root])
        f(spec)
        prs.append(PR(id=f"PR-{400 + i}", root=root, title=title, seeded=sid, spec=spec, expect=exp,
                      files_before=render_root(base[root]), files_after=render_root(spec)))
    return prs
