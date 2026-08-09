"""Multiple Arvan accounts, each under a short alias.

Credentials come from the first source that yields anything:

    1. an explicit --accounts FILE, or ARVAN_ACCOUNTS_FILE
    2. ARVAN_ACCOUNTS holding the same JSON inline (handy in a container)
    3. ./accounts.json, then ~/.arvan-accounts.json
    4. per-alias variables, ARVAN_ACCOUNT_<ALIAS>_PANEL_TOKEN and friends
    5. the single-account variables ARVAN_API_KEY / ARVAN_PANEL_TOKEN

File format — a list, or a mapping keyed by alias:

    {
      "accounts": [
        {"alias": "classeh", "apiKey": "Apikey ...", "panelToken": "Bearer ..."},
        {"alias": "backup-acct", "apiKey": "Apikey ..."}
      ]
    }

    {
      "classeh":     {"apiKey": "Apikey ...", "panelToken": "Bearer ..."},
      "backup-acct": {"apiKey": "Apikey ..."}
    }

`baseUrl` and `panelUrl` are optional per account.
"""

from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass

DEFAULT_ALIAS = "default"
FILE_ENV = "ARVAN_ACCOUNTS_FILE"
INLINE_ENV = "ARVAN_ACCOUNTS"
SEARCH_PATHS = (
    pathlib.Path("accounts.json"),
    pathlib.Path.home() / ".arvan-accounts.json",
)


class AccountsError(Exception):
    pass


@dataclass
class Account:
    alias: str
    api_key: str = ""
    panel_token: str = ""
    base_url: str = ""
    panel_url: str = ""
    label: str = ""

    @property
    def title(self) -> str:
        """What to print as the account's name."""
        return self.label or self.alias


def _account_from_dict(alias: str, raw: dict) -> Account:
    if not isinstance(raw, dict):
        raise AccountsError(f"account {alias!r} must be an object")
    return Account(
        alias=alias,
        api_key=(raw.get("apiKey") or raw.get("api_key") or "").strip(),
        panel_token=(raw.get("panelToken") or raw.get("panel_token") or "").strip(),
        base_url=(raw.get("baseUrl") or raw.get("base_url") or "").strip(),
        panel_url=(raw.get("panelUrl") or raw.get("panel_url") or "").strip(),
        label=(raw.get("label") or raw.get("name") or "").strip(),
    )


def parse_accounts(data) -> list[Account]:
    """Accept either shape of the accounts document."""
    if isinstance(data, dict) and "accounts" in data:
        data = data["accounts"]

    out: list[Account] = []
    if isinstance(data, list):
        for i, raw in enumerate(data):
            if not isinstance(raw, dict):
                raise AccountsError(f"account #{i + 1} must be an object")
            alias = (raw.get("alias") or raw.get("name") or "").strip()
            if not alias:
                raise AccountsError(f"account #{i + 1} has no alias")
            out.append(_account_from_dict(alias, raw))
    elif isinstance(data, dict):
        for alias, raw in data.items():
            if isinstance(raw, str):  # {"alias": "Apikey ..."} shorthand
                out.append(Account(alias=alias, api_key=raw.strip()))
            else:
                out.append(_account_from_dict(alias, raw))
    else:
        raise AccountsError("accounts document must be a list or an object")

    seen = set()
    for acct in out:
        if acct.alias in seen:
            raise AccountsError(f"duplicate account alias: {acct.alias}")
        seen.add(acct.alias)
    return out


ENV_PREFIX = "ARVAN_ACCOUNT_"
ENV_SUFFIXES = {
    "_API_KEY": "api_key",
    "_PANEL_TOKEN": "panel_token",
    "_LABEL": "label",
    "_BASE_URL": "base_url",
    "_PANEL_URL": "panel_url",
}


def _from_suffixed_environment(env=None) -> list[Account]:
    """One account per alias, spelled out in separate variables.

        ARVAN_ACCOUNT_CLASSEH_PANEL_TOKEN=Bearer ...
        ARVAN_ACCOUNT_CLASSEH_API_KEY=Apikey ...
        ARVAN_ACCOUNT_CLASSEH_LABEL=کلاسه

    The alias is whatever sits between the prefix and the suffix, lowercased,
    with underscores turned into hyphens. This shape suits a .env file, where
    a single JSON blob would be unreadable.
    """
    env = os.environ if env is None else env
    found: dict[str, Account] = {}
    for name, value in env.items():
        if not name.startswith(ENV_PREFIX) or not value.strip():
            continue
        for suffix, field in ENV_SUFFIXES.items():
            if not name.endswith(suffix):
                continue
            raw_alias = name[len(ENV_PREFIX) : -len(suffix)]
            if not raw_alias:
                continue
            alias = raw_alias.lower().replace("_", "-")
            account = found.setdefault(alias, Account(alias=alias))
            setattr(account, field, value.strip())
            break
    return [found[alias] for alias in sorted(found)]


def _from_environment() -> list[Account]:
    suffixed = _from_suffixed_environment()
    if suffixed:
        return suffixed

    api_key = ""
    for var in ("ARVAN_API_KEY", "ARVAN_TOKEN", "ARVAN_STORAGE_API_KEY"):
        if os.environ.get(var):
            api_key = os.environ[var].strip()
            break
    panel_token = ""
    for var in ("ARVAN_PANEL_TOKEN", "ARVAN_PANEL_BEARER"):
        if os.environ.get(var):
            panel_token = os.environ[var].strip()
            break
    if not api_key and not panel_token:
        return []
    return [
        Account(
            alias=os.environ.get("ARVAN_ACCOUNT_ALIAS", DEFAULT_ALIAS).strip()
            or DEFAULT_ALIAS,
            api_key=api_key,
            panel_token=panel_token,
            base_url=os.environ.get("ARVAN_BASE_URL", "").strip(),
            panel_url=os.environ.get("ARVAN_PANEL_URL", "").strip(),
        )
    ]


def load_accounts(explicit_path: str | None = None) -> list[Account]:
    path = explicit_path or os.environ.get(FILE_ENV)
    if path:
        target = pathlib.Path(path).expanduser()
        if not target.exists():
            raise AccountsError(f"accounts file not found: {target}")
        return parse_accounts(_read_json(target))

    inline = os.environ.get(INLINE_ENV)
    if inline and inline.strip():
        try:
            return parse_accounts(json.loads(inline))
        except json.JSONDecodeError as exc:
            raise AccountsError(f"{INLINE_ENV} is not valid JSON: {exc}") from None

    for candidate in SEARCH_PATHS:
        if candidate.exists():
            return parse_accounts(_read_json(candidate))

    return _from_environment()


def _read_json(target: pathlib.Path):
    """Read an accounts file, turning any read/parse failure into AccountsError."""
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise AccountsError(f"could not read {target}: {exc}") from None
    if not text.strip():
        raise AccountsError(f"accounts file is empty: {target}")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AccountsError(f"{target} is not valid JSON: {exc}") from None


def select(accounts: list[Account], wanted: list[str] | None) -> list[Account]:
    """Filter by alias, preserving the order the user asked for."""
    if not wanted:
        return accounts
    by_alias = {a.alias.lower(): a for a in accounts}
    out, missing = [], []
    for name in wanted:
        found = by_alias.get(name.strip().lower())
        if found is None:
            missing.append(name)
        elif found not in out:
            out.append(found)
    if missing:
        known = ", ".join(a.alias for a in accounts) or "(هیچ حسابی تعریف نشده)"
        raise AccountsError(
            f"این alias‌ها پیدا نشدند: {', '.join(missing)}\nحساب‌های موجود: {known}"
        )
    return out


def require(accounts: list[Account], need: str) -> list[Account]:
    """Keep accounts that carry the credential this report needs."""
    field = "api_key" if need == "api" else "panel_token"
    return [a for a in accounts if getattr(a, field)]
