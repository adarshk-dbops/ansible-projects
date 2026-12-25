"""Bootstrap and exercise a least-privilege ADB login over a Thin mTLS wallet."""

import json
import re
import sys
from pathlib import Path

import oracledb


PROBE_USER = "ADB_WALLET_CHECK"


class WalletCheckError(Exception):
    """An error with a fixed label that is safe to show in Ansible."""


def connect(wallet, alias, username, password, wallet_password):
    params = oracledb.ConnectParams(
        config_dir=str(wallet),
        wallet_location=str(wallet),
        wallet_password=wallet_password,
        ssl_server_dn_match=True,
        tcp_connect_timeout=10,
    )
    params.parse_connect_string(alias)
    if params.protocol != "tcps" or params.port != 1522 or not params.ssl_server_dn_match:
        raise WalletCheckError("INVALID_WALLET")
    # Wallet descriptors can specify many retries. Keep validation bounded.
    params.set(retry_count=0)
    return oracledb.connect(user=username, password=password, params=params)


def bootstrap_probe(cursor, password):
    cursor.execute("select count(*) from dba_users where username = :name", name=PROBE_USER)
    created = cursor.fetchone()[0] == 0
    if created:
        # Oracle DDL cannot bind an IDENTIFIED BY password. The allowlist
        # excludes quotes and control characters before building the DDL.
        if not re.fullmatch(r"[A-Za-z0-9!_#-]{12,30}", password):
            raise WalletCheckError("INVALID_PROBE_PASSWORD")
        cursor.execute(f'create user {PROBE_USER} identified by "{password}"')
    cursor.execute(
        "select count(*) from dba_sys_privs where grantee = :name and privilege = 'CREATE SESSION'",
        name=PROBE_USER,
    )
    granted = cursor.fetchone()[0] == 0
    if granted:
        cursor.execute(f"grant create session to {PROBE_USER}")
    return created or granted


def validate_probe(wallet, alias, credentials):
    with connect(wallet, alias, PROBE_USER, credentials["probe_password"], credentials["wallet_password"]) as db:
        db.call_timeout = 10000
        with db.cursor() as cursor:
            cursor.execute("select 1, sys_context('USERENV', 'NETWORK_PROTOCOL') from dual")
            value, protocol = cursor.fetchone()
            if value != 1 or protocol.lower() != "tcps":
                raise WalletCheckError("SQL_CHECK_FAILED")


def main():
    mode, wallet_path, alias = sys.argv[1:]
    credentials = json.load(sys.stdin)
    wallet = Path(wallet_path)
    for filename in ("tnsnames.ora", "ewallet.pem"):
        if not (wallet / filename).is_file() or (wallet / filename).stat().st_size == 0:
            raise WalletCheckError("INVALID_WALLET")

    changed = False
    if mode == "bootstrap":
        with connect(wallet, alias, "ADMIN", credentials["admin_password"], credentials["wallet_password"]) as db:
            db.call_timeout = 10000
            with db.cursor() as cursor:
                changed = bootstrap_probe(cursor, credentials["probe_password"])
    elif mode != "check":
        raise WalletCheckError("CLIENT_ERROR")

    validate_probe(wallet, alias, credentials)
    print("BOOTSTRAPPED" if changed else "OK")


if __name__ == "__main__":
    try:
        main()
    except WalletCheckError as error:
        print(error)
        sys.exit(1)
    except oracledb.Error as error:
        info = error.args[0]
        code = getattr(info, "full_code", "")
        print(code if re.fullmatch(r"(?:ORA-\d{5}|DPY-\d{4})", code or "") else "CLIENT_ERROR")
        sys.exit(1)
    except Exception:
        print("CLIENT_ERROR")
        sys.exit(1)
