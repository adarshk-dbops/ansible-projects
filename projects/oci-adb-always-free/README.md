# Always Free Autonomous Database wallet deployment

Run this project on the private OCI Ansible controller. It creates or reuses one **Always Free Autonomous AI Transaction Processing database**, installs its mTLS wallet on one private Linux application server, and validates the wallet with a real SQL query. The examples use Ubuntu 24.04, Python 3.12, and a dedicated OS account named `adbapp`. The database uses a public endpoint outside the VCN and shares the controller's workload compartment. [Always Free limits](https://docs.oracle.com/en/cloud/paas/autonomous-database/serverless/adbsb/autonomous-always-free.html)

## 1. Configure OCI networking

Place both VMs in the same private subnet, each with a private IP and its own network security group (NSG). Use the tenancy home region. In the subnet route table, add `0.0.0.0/0` with the VCN's NAT Gateway as the target. Apply these stateful rules and allow the same connections through the VM firewalls.

| Source | Destination | Required traffic |
| --- | --- | --- |
| Controller NSG | App NSG on the private IP | TCP 22. Allow controller egress and app ingress. |
| Controller | Regional OCI Auth, Secrets and Database endpoints | TCP 443 through NAT for instance-principal authentication, Vault reads and Database API calls. |
| Controller and app VM | ADB public SQL listener | TCP 1522 through NAT. The controller bootstraps the limited probe account. The app VM runs the final SQL check. |

Both VMs need DNS. The controller's SDK also needs local access to OCI instance metadata. If the database exposes IP ACLs in your tenancy, restrict the database ACL to the NAT Gateway's reserved public IPv4 address. Keep mTLS required. Use approved package mirrors or pre-staged wheels if package repositories are restricted. [NAT Gateway](https://docs.oracle.com/en-us/iaas/Content/Network/Tasks/NATgateway.htm) · [Database ACLs](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/access-control-rules-autonomous.html) · [Instance principal setup](https://docs.oracle.com/en-us/iaas/Content/Identity/Tasks/callingservicesfrominstances.htm)

## 2. Bootstrap SSH and Vault secrets

On a trusted administrator workstation, generate a dedicated unattended SSH key.

~~~bash
umask 077
ssh-keygen -t ed25519 -N '' -f ./adb-wallet-deploy
~~~

Use existing administrative access to copy the resulting public key to `/tmp/adb-wallet-deploy.pub` on the app VM and create a new deployment account. For an existing account, append the public key using your authorized-key management process so existing entries are preserved.

~~~bash
sudo adduser --disabled-password --gecos '' adbapp
sudo install -d -o adbapp -g adbapp -m 0700 /home/adbapp/.ssh
sudo install -o adbapp -g adbapp -m 0600 \
  /tmp/adb-wallet-deploy.pub /home/adbapp/.ssh/authorized_keys
~~~

Obtain the app server's SSH host public key via a trusted mechanism, for example `/etc/ssh/ssh_host_ed25519_key.pub` from its console. On the controller, add it to `~/.ssh/known_hosts` for the exact private IP in `inventory.yml`, using a line such as `10.0.10.20 ssh-ed25519 <verified-host-public-key>`. Run Ansible under the account that owns that `known_hosts` file.

Create four separate secrets under an OCI standard Vault and encryption key. In the OCI Console, supply the original values as plaintext. When using an API field that expects Base64, encode the original value once.

| Key in config.yml | OCI secret payload |
| --- | --- |
| `ssh_private_key` | Entire deployment SSH private key, including header, footer and line breaks. |
| `admin_password` | ADB `ADMIN` password. Follow Oracle's 12–30 character password rules, including uppercase, lowercase and numeric characters. For an existing database, use its current password. |
| `wallet_password` | Separate wallet password. In commercial regions, use at least eight characters with a letter, number and special character. |
| `probe_password` | Password for the reserved ADB login `ADB_WALLET_CHECK`. Use 12–30 characters, including uppercase, lowercase and digits. The helper accepts letters, digits and the symbols `!`, `_`, `#` and `-`. |

Record each **secret OCID**. Keep secret values in Vault. Remove unnecessary workstation staging copies after you verify the import. [OCI secret retrieval](https://docs.oracle.com/en-us/iaas/Content/secret-management/Tasks/get-secrets-contents.htm) · [Wallet password requirements](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/connect-download-wallet.html) · [Vault Always Free quotas](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)

## 3. Allow the controller instance principal to call OCI

Create a dynamic group with this rule, replacing the placeholder with the controller **Compute instance OCID**.

~~~text
instance.id = '<controller-instance-ocid>'
~~~

Create a policy in the tenancy or an appropriate parent of the referenced compartments. Replace all placeholders. The two compartment OCIDs can be the same when Vault secrets live in the workload compartment.

~~~text
Allow dynamic-group id <dynamic-group-ocid> to read autonomous-databases in compartment id <workload-compartment-ocid>
Allow dynamic-group id <dynamic-group-ocid> to manage autonomous-databases in compartment id <workload-compartment-ocid> where request.permission = 'AUTONOMOUS_DATABASE_CREATE'
Allow dynamic-group id <dynamic-group-ocid> to use autonomous-databases in compartment id <workload-compartment-ocid> where request.operation = 'StartAutonomousDatabase'
Allow dynamic-group id <dynamic-group-ocid> to read secret-bundles in compartment id <secret-compartment-ocid> where target.secret.id = '<ssh-private-key-secret-ocid>'
Allow dynamic-group id <dynamic-group-ocid> to read secret-bundles in compartment id <secret-compartment-ocid> where target.secret.id = '<admin-password-secret-ocid>'
Allow dynamic-group id <dynamic-group-ocid> to read secret-bundles in compartment id <secret-compartment-ocid> where target.secret.id = '<wallet-password-secret-ocid>'
Allow dynamic-group id <dynamic-group-ocid> to read secret-bundles in compartment id <secret-compartment-ocid> where target.secret.id = '<probe-password-secret-ocid>'
~~~

The database read grant covers lookup, lifecycle polling and wallet generation. Ansible uses `auth_type: instance_principal` for all OCI calls. No OCI user signing key or profile is required. The app VM needs no OCI identity for this workflow. [Dynamic group setup](https://docs.oracle.com/en-us/iaas/Content/Identity/Tasks/managingdynamicgroups.htm) · [Policy subject syntax](https://docs.oracle.com/en-us/iaas/Content/Identity/policysyntax/subject.htm) · [ADB IAM permissions](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/autonomous-database-iam-policies.html)

## 4. Install dependencies and customize the files

On the **controller**, open this project's directory as the account with the verified host key. Copy the example files before filling in your environment settings.

~~~bash
cp inventory.example.yml inventory.yml
cp config.example.yml config.yml
~~~

Git ignores the local copies. The repository tracks the examples.

~~~bash
sudo apt-get update
sudo apt-get install -y python3-venv unzip openssh-client util-linux
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'ansible-core~=2.20.0' 'oci>=2.195.0,<3' 'oracledb>=3.4,<4'
ansible-galaxy collection install -r requirements.yml
~~~

On the **app VM**, run the following through your existing administrative access.

~~~bash
sudo apt-get update
sudo apt-get install -y python3-venv unzip openssh-server
sudo -H -u adbapp python3 -m venv /home/adbapp/.venv-adb
sudo -H -u adbapp /home/adbapp/.venv-adb/bin/python -m pip install 'oracledb>=3.4,<4'
~~~

In `inventory.yml`, set the private app IP and SSH login. In `config.yml`, set the home region, workload compartment OCID, four secret OCIDs, database name and TNS alias. The example alias is `freeatp_low`. For an existing instance, confirm the alias from its mTLS connection information. The wallet directory is dedicated to this database and owned by the SSH login. The application should run under that OS account or use permissions set explicitly for its own service account. [OCI Ansible collection setup](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/ansiblegetstarted.htm) · [python-oracledb Thin mTLS](https://python-oracledb.readthedocs.io/en/stable/user_guide/connection_handling.html)

## 5. Run the playbook and verify SQL

From the controller, run all three plays so the controller cleanup executes. The lock serializes runs under the same Linux account. If multiple controllers can target the same database, serialize by region, compartment and database name in your scheduler.

~~~bash
. .venv/bin/activate
ansible-playbook -i inventory.yml --syntax-check playbook.yml
umask 077
mkdir -p "$HOME/.cache/oci-adb-wallet"
flock "$HOME/.cache/oci-adb-wallet/deploy.lock" \
  ansible-playbook -i inventory.yml playbook.yml
~~~

1. The controller reads the current Vault secret bundles and checks for a matching database name. It creates ATP with `is_free_tier: true`, 2 ECPUs and 20 GB if absent. It starts a stopped match and polls until `AVAILABLE`. It rejects a paid or incompatible database.
2. The controller requests a `SINGLE` instance wallet and stages it in a private `/dev/shm` directory. It uses `ADMIN` locally to create or reuse `ADB_WALLET_CHECK` and grant `CREATE SESSION`. It verifies this limited login before deploying the wallet.
3. Ansible copies the wallet ZIP via SSH to a new private release directory, extracts `tnsnames.ora` and `ewallet.pem` with mode `0600`, and deletes the ZIP. The app VM gets the probe and wallet passwords via the SQL check's stdin. The `ADMIN` password stays on the controller.
4. The Python Thin client validates the mTLS descriptor, connects using the freshly installed wallet, and queries `DUAL` to verify SQL and a `tcps` session. Ansible switches the `current` symlink only after validation, then removes the controller's staged private key and wallet files. [OCI Ansible wallet action](https://docs.oracle.com/en-us/iaas/tools/oci-ansible-collection/5.5.0/collections/oracle/oci/oci_database_autonomous_database_actions_module.html) · [Oracle SQL session protocol check](https://docs.oracle.com/en/database/oracle/oracle-database/26/dbseg/configuring-transport-layer-security-encryption.html)

Expected success message:

~~~text
SQL over TCPS passed for freeatp_low. The active wallet directory is /home/adbapp/.local/share/adb-wallets/freeatp/current.
~~~

For the Python Thin application, set both `config_dir` and `wallet_location` to the `current` directory and `dsn` to the alias. Supply the wallet password and the application's own database credentials through its secret delivery mechanism. If another Oracle driver needs additional files, add their names to `app_wallet_files` and configure that client's wallet location. Keep the dedicated probe user restricted to connectivity checks.

## Reruns and troubleshooting

- **Reruns and rotation.** A matching Always Free database is reused. Each successful run installs a fresh wallet and leaves the previous release for rollback. Retire old releases under your retention policy. Reload application connections as needed. A Vault secret update alone does not change a database account's password or revoke an existing wallet.
- **Vault or OCI API errors.** Check secret OCIDs and stages, OCI HTTPS egress, instance metadata and IAM policy propagation. If OCI CLI is available on the controller, these checks show IDs or database names rather than password contents.

  ~~~bash
  oci secrets secret-bundle get --secret-id '<secret-ocid>' \
    --auth instance_principal --region '<home-region>' --query 'data."secret-id"' --raw-output
  oci db autonomous-database list --compartment-id '<compartment-ocid>' \
    --auth instance_principal --region '<home-region>' --query 'data[]."db-name"'
  ~~~
- **Create rejected.** Confirm the tenancy has an Always Free ATP slot in its home region. The playbook has no paid fallback.
- **SSH fails.** Check the private IP, known host key, SSH login, authorized public key and TCP 22 rules.
- **SQL fails.** Check DNS and TCP 1522 from both VMs, the exact TNS alias, the database ACL, the wallet password and the current database login passwords. The playbook returns a driver code or fixed error label while suppressing secret-bearing output.
- **Process killed or SSH disconnected during deployment.** Check for stale controller `adb-wallet-*` directories in `/dev/shm` or an incomplete app `release-*` directory. Before cleanup, confirm the job is no longer running and the staged release is not the `current` target.
