### Infrastructure review: CLEAN
PR-450 Rename data subnets to db- with moved blocks (aws-prod-eu1)

Changes: 3 resources | cost delta +0.00 USD a month (placeholder prices) | deletes or replacements: 0

**info**
- [blast] `module.core_network.terraform_data.subnet["db-a"]`: moved from module.core_network.terraform_data.subnet["data-a"]; no delete _(source: plan previous_address)_
- [blast] `module.core_network.terraform_data.subnet["db-b"]`: moved from module.core_network.terraform_data.subnet["data-b"]; no delete _(source: plan previous_address)_
- [blast] `module.core_network.terraform_data.subnet["db-c"]`: moved from module.core_network.terraform_data.subnet["data-c"]; no delete _(source: plan previous_address)_


_Not covered: whether the change is a good idea; apply-time behaviour of a real provider; module source beyond its interface; anything Terraform does not manage._
