"""Central configuration, loaded from environment / .env file."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _get(key: str, default: str | None = None, *, required: bool = False) -> str | None:
    value = os.environ.get(key)
    if not value and key == "SIMORGH_API_KEY":
        # DPAPI-encrypted store beats a plaintext .env for portability:
        # ciphertext is only decryptable by this Windows user.
        from . import secrets as _secrets

        value = _secrets.api_key()
    if not value:
        value = default
    if required and not value:
        raise SystemExit(
            f"Missing required environment variable {key}. "
            f"Copy .env.example to .env and fill it in (or run "
            f"`python -m simorgh setkey` to store it DPAPI-encrypted)."
        )
    return value


@dataclass(frozen=True)
class Config:
    api_key: str
    base_url: str
    model: str
    max_steps: int
    action_delay: float
    screenshot_width: int  # screenshots are downscaled to this width for the model
    dry_run: bool  # log actions instead of executing them
    guide: bool  # show the plan as on-screen overlays; never dispatch input
    verify: bool  # independent screenshot read-back after the agent says done
    verify_model: str  # stronger model for the read-back (falls back to model)

    @classmethod
    def load(cls) -> "Config":
        return cls(
            api_key=_get("SIMORGH_API_KEY", required=True) or "",
            base_url=_get("SIMORGH_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/") or "",
            model=_get("SIMORGH_MODEL", "gemini-flash-lite-latest") or "",
            max_steps=int(_get("SIMORGH_MAX_STEPS", "25") or 25),
            action_delay=float(_get("SIMORGH_ACTION_DELAY", "1.0") or 1.0),
            screenshot_width=int(_get("SIMORGH_SCREENSHOT_WIDTH", "1280") or 1280),
            dry_run=_get("SIMORGH_DRY_RUN", "0") == "1",
            guide=_get("SIMORGH_GUIDE", "0") == "1",
            verify=_get("SIMORGH_VERIFY", "1") == "1",
            verify_model=_get("SIMORGH_VERIFY_MODEL", "") or None,
        )
