# Kestrel infrastructure policy, evaluated by OPA on `terraform show -json` plan output.
# Input: the plan JSON. Data: data.exceptions (approved exceptions by id).
# Each deny is an object so the review comment can cite rule, address and evidence.
package kestrel.iac

import rego.v1

required_tags := {"owner", "service", "cost_centre", "data_class"}

# Resources being created or updated (the after-values are what will exist).
changing contains rc if {
	some rc in input.resource_changes
	some a in rc.change.actions
	a in {"create", "update"}
}

attrs(rc) := rc.change.after.input

approved(a) if {
	some id, e in data.exceptions
	a.tags.public_exception == id
	e.status == "approved"
	e.resource == a.name
	# Expiry check added while writing the chapter (run 14), after the deterministic first run.
	time.parse_rfc3339_ns(concat("", [e.expires, "T23:59:59Z"])) > time.now_ns()
}

deny contains {"rule": "bucket-public", "address": rc.address, "evidence": sprintf("access=%v public_access_block=%v", [a.access, a.public_access_block])} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "bucket"
	not a.access == "private"
	not approved(a)
}

deny contains {"rule": "bucket-public", "address": rc.address, "evidence": "public_access_block=false"} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "bucket"
	a.public_access_block == false
	not approved(a)
}

deny contains {"rule": "required-tags", "address": rc.address, "evidence": sprintf("missing %v", [concat(",", sort(missing))])} if {
	some rc in changing
	a := attrs(rc)
	missing := {t | some t in required_tags; not a.tags[t]}
	count(missing) > 0
}

deny contains {"rule": "subnet-public-ip", "address": rc.address, "evidence": sprintf("map_public_ip=true on tier %v", [a.tier])} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "subnet"
	a.map_public_ip == true
	a.tier != "public"
}

deny contains {"rule": "flow-logs-off", "address": rc.address, "evidence": "flow_logs=false"} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "network"
	a.flow_logs == false
}

deny contains {"rule": "ingress-open-world", "address": rc.address, "evidence": sprintf("ingress from %v on port %v", [r.cidr, r.port])} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "security_group"
	some r in a.ingress
	r.cidr == "0.0.0.0/0"
}

deny contains {"rule": "storage-unencrypted", "address": rc.address, "evidence": "storage_encrypted=false"} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "database"
	a.storage_encrypted == false
}

deny contains {"rule": "deletion-protection-off", "address": rc.address, "evidence": "deletion_protection=false"} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "database"
	a.deletion_protection == false
}

deny contains {"rule": "password-not-managed", "address": rc.address, "evidence": "master_password set in code"} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "database"
	a.password_managed == false
}

# Post-hoc (run 14, added after the first recorded run): mutation testing in step K showed that a
# bucket with encryption = "none" passed policy. Nothing in the first set of rules covered it.
deny contains {"rule": "bucket-unencrypted", "address": rc.address, "evidence": sprintf("encryption=%v", [a.encryption])} if {
	some rc in changing
	a := attrs(rc)
	a.kind == "bucket"
	a.encryption != "kms"
}
