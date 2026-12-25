# Ansible projects

Each folder under `projects/` contains its own playbook, inventory example, requirements, and runbook.

| Project | Purpose |
| --- | --- |
| [OCI Always Free Autonomous Database](projects/oci-adb-always-free/README.md) | Provisions the database, retrieves secrets from OCI Vault using an instance principal, and deploys and validates the wallet over private SSH. |

[OCI architecture diagram](projects/oci-adb-always-free/architecture/oci-autonomous-always-free.png) · [Editable diagram](projects/oci-adb-always-free/architecture/oci-autonomous-wallet.drawio)

To add a project, create a folder under `projects/` and add it to the table. Keep environment-specific inventory and configuration in local copies and commit placeholder examples.
