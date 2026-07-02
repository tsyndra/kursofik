from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def env_bool(key: str, default: bool) -> bool:
    v = os.environ.get(key)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _parse_secrets_txt(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    url_m = re.search(r"(https?://[^\s]+)", text)
    login_m = re.search(r"логин\s+(\S+)", text, re.IGNORECASE)
    pass_m = None
    for line in text.splitlines():
        if "пароль" in line.casefold():
            pass_m = re.search(r"пароль\s+(.+?)(?:\s+в\s+sha1)?\s*$", line, re.IGNORECASE)
            if pass_m:
                break
    if not url_m:
        raise ValueError(f"No URL found in {path}")
    out = {"IIKO_BASE_URL": url_m.group(1).rstrip("/")}
    if login_m:
        out["IIKO_LOGIN"] = login_m.group(1)
    if pass_m:
        out["IIKO_PASSWORD"] = pass_m.group(1).strip()
    tok_m = re.search(r"токен\s+бота\s+(\S+)", text, re.IGNORECASE)
    if tok_m:
        out["TELEGRAM_BOT_TOKEN"] = tok_m.group(1).strip()
    chat_m = re.search(r"chat\s+id\s+(-?\d+)", text, re.IGNORECASE)
    if chat_m:
        out["TELEGRAM_CHAT_ID"] = chat_m.group(1).strip()
    return out


@dataclass
class Settings:
    iiko_base_url: str
    iiko_base_urls: tuple[str, ...]
    iiko_login: str
    iiko_password: str | None
    iiko_password_sha1: str | None
    courses_config: Path
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    event_types: frozenset[str]
    require_waiter_attribute: bool
    data_dir: Path

    @staticmethod
    def load(project_root: Path | None = None) -> Settings:
        project_root = project_root or Path(__file__).resolve().parent.parent
        load_dotenv(project_root / ".env", override=False)

        secrets_file = os.environ.get("IIKO_SECRETS_FILE")
        if secrets_file:
            for k, v in _parse_secrets_txt(Path(secrets_file)).items():
                os.environ.setdefault(k, v)
        else:
            default_txt = project_root / "1.txt"
            if default_txt.is_file():
                for k, v in _parse_secrets_txt(default_txt).items():
                    os.environ.setdefault(k, v)

        base = os.environ.get("IIKO_BASE_URL", "").strip().rstrip("/")
        bases_raw = os.environ.get("IIKO_BASE_URLS", "").strip()
        bases: list[str] = []
        if bases_raw:
            for part in bases_raw.split(","):
                u = part.strip().rstrip("/")
                if u:
                    bases.append(u)
        if base and base not in bases:
            bases.insert(0, base)
        login = os.environ.get("IIKO_LOGIN", "").strip()
        pw = os.environ.get("IIKO_PASSWORD", "").strip() or None
        pw_sha = os.environ.get("IIKO_PASSWORD_SHA1", "").strip().lower() or None
        if (not base and not bases) or not login or (not pw and not pw_sha):
            raise ValueError(
                "Set IIKO_BASE_URL, IIKO_LOGIN, and IIKO_PASSWORD (or IIKO_PASSWORD_SHA1), "
                "or IIKO_SECRETS_FILE / 1.txt"
            )
        if not base and bases:
            base = bases[0]

        courses = Path(os.environ.get("COURSES_CONFIG", project_root / "config/courses.yaml"))
        if not courses.is_absolute():
            courses = project_root / courses

        types_raw = os.environ.get("IIKO_EVENT_TYPES", "addItemToOrder")
        event_types = frozenset(t.strip() for t in types_raw.split(",") if t.strip())

        # True (по умолчанию): в разбор попадают только события с непустым waiter — без официанта в отчёт не попадаем.
        # False: учитывать и строки без waiter (доставка/колл-центр часто без атрибута).
        require_waiter = env_bool("IIKO_REQUIRE_WAITER_ATTRIBUTE", True)

        data_dir = project_root / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        return Settings(
            iiko_base_url=base,
            iiko_base_urls=tuple(bases or [base]),
            iiko_login=login,
            iiko_password=pw,
            iiko_password_sha1=pw_sha,
            courses_config=courses,
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() or None,
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "").strip() or None,
            event_types=event_types,
            require_waiter_attribute=require_waiter,
            data_dir=data_dir,
        )
