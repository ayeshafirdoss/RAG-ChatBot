import json
import logging
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# /var/www/html/livekit/utils -> /var/www/html/livekit
REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "prompt_templates"


def _safe_read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Template JSON must be an object: {path}")
    return data


def load_prompt_template(template_id: Optional[str], agent_type: str = "voice") -> str:
    """
    Load prompt/instructions from JSON templates under prompt_templates/<agent_type>/.

    Supports:
    - filename-based: <template_id>.json
    - lookup by JSON "id" field (scan folder) if direct filename not found

    Returns:
        instructions string (template["content"])
    """
    if not template_id:
        raise ValueError("template_id is required")

    agent_dir = TEMPLATES_DIR / agent_type
    direct_path = agent_dir / f"{template_id}.json"

    # 1) Direct filename match: prompt_templates/<type>/<template_id>.json
    if direct_path.exists():
        data = _safe_read_json(direct_path)
        content = data.get("content")
        if isinstance(content, str) and content.strip():
            return content
        raise ValueError(f"Template missing non-empty 'content': {direct_path}")

    # 2) Fallback: scan for matching JSON "id"
    if agent_dir.exists():
        for path in sorted(agent_dir.glob("*.json")):
            try:
                data = _safe_read_json(path)
            except Exception:
                continue
            if data.get("id") == template_id:
                content = data.get("content")
                if isinstance(content, str) and content.strip():
                    return content
                raise ValueError(f"Template missing non-empty 'content': {path}")

    raise FileNotFoundError(
        f"Template not found: template_id={template_id!r}, agent_type={agent_type!r} "
        f"(looked for {direct_path})"
    )


