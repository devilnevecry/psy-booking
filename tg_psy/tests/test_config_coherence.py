"""Cross-file configuration coherence: PHP and Python must agree."""

import re
import subprocess
import sys
from pathlib import Path

from bot import config

REPO_ROOT = Path(__file__).resolve().parents[2]
TG_ROOT = Path(__file__).resolve().parents[1]

SHARED_EXAMPLE_KEYS = {
    "DB_PATH",
    "SITE_TZ",
    "TELEGRAM_BOT_URL",
    "VK_BOT_URL",
    "MAX_BOT_URL",
    "MAX_WEBHOOK_SECRET",
    "MAX_SPOOL_DIR",
}


def _example_keys(rel: str) -> set[str]:
    keys = set()
    for line in (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0].strip())
    return keys


def test_consent_version_matches_between_php_and_python():
    php = (REPO_ROOT / "app" / "bootstrap.php").read_text(encoding="utf-8")
    match = re.search(r"const\s+CONSENT_VERSION\s*=\s*'([^']+)'", php)
    assert match, "CONSENT_VERSION not found in app/bootstrap.php"
    assert match.group(1) == config.CONSENT_VERSION


def test_env_examples_share_required_keys():
    app_keys = _example_keys("app/.env.example")
    bot_keys = _example_keys("tg_psy/.env.example")
    assert SHARED_EXAMPLE_KEYS <= app_keys, SHARED_EXAMPLE_KEYS - app_keys
    assert SHARED_EXAMPLE_KEYS <= bot_keys, SHARED_EXAMPLE_KEYS - bot_keys


def test_telegram_fallback_url_matches_between_php_and_python():
    php = (REPO_ROOT / "site" / "api" / "links.php").read_text(encoding="utf-8")
    py = (TG_ROOT / "bot" / "config.py").read_text(encoding="utf-8")
    php_urls = set(re.findall(r"https://t\.me/[A-Za-z0-9_]+", php))
    py_urls = set(re.findall(r"https://t\.me/[A-Za-z0-9_]+", py))
    assert php_urls and php_urls == py_urls


def _run_checker(app_text: str, bot_text: str, tmp_path: Path) -> subprocess.CompletedProcess:
    app_env = tmp_path / "app.env"
    bot_env = tmp_path / "bot.env"
    app_env.write_text(app_text, encoding="utf-8")
    bot_env.write_text(bot_text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(TG_ROOT / "deploy" / "check_config.py"),
         "--app-env", str(app_env), "--bot-env", str(bot_env)],
        capture_output=True, text=True, timeout=30,
    )


def test_check_config_accepts_agreeing_envs(tmp_path):
    good = "DB_PATH=/srv/data/bookings.db\nMAX_SPOOL_DIR=/srv/spool\nTELEGRAM_BOT_URL=https://t.me/example\n"
    result = _run_checker(good, good, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


def test_check_config_reports_mismatch_without_values(tmp_path):
    app_text = "DB_PATH=/srv/real-secret-path/bookings.db\nMAX_SPOOL_DIR=/srv/spool\n"
    bot_text = "DB_PATH=/srv/other-path/bookings.db\nMAX_SPOOL_DIR=/srv/spool\n"
    result = _run_checker(app_text, bot_text, tmp_path)
    assert result.returncode == 1
    assert "DB_PATH" in result.stdout
    assert "/srv/real-secret-path" not in result.stdout
    assert "/srv/other-path" not in result.stdout
