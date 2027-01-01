"""Shared Brain plugin for Hermes.

Gives Hermes read/write access to one private GitHub repo that David's AI
team uses as a shared logbook (default ``David473443/shared-brain``).

Setup on the server (see README.md):
  1. ``hermes plugins install David473443/hermes-agent/plugins/shared-brain --enable``
     (prompts, hidden, for ``SHARED_BRAIN_TOKEN`` and saves it in ~/.hermes/.env)
  2. restart Hermes.

Config (environment, e.g. ~/.hermes/.env):
  SHARED_BRAIN_TOKEN      required. Fine-grained GitHub token, this repo only, Contents read/write.
  SHARED_BRAIN_REPO       optional. owner/repo, default David473443/shared-brain.
  SHARED_BRAIN_BRANCH     optional. default main.
  SHARED_BRAIN_AGENT_NAME optional. name used to sign notes, default Hermes.
"""

from __future__ import annotations

import logging
import re

from . import tools as _tools

logger = logging.getLogger(__name__)

_TRIGGER_RE = re.compile(r"(?i)shared[\s_-]*brain|\bbrain\b|\blog\.md\b|\bclaude\b|\bgrok\b|hand[\s-]?off|\btask file")


def _pre_llm_call(is_first_turn: bool = False, user_message: str = "", **_kwargs):
    """Fallback for Hermes builds without system-prompt sections."""
    if not _tools.check_available():
        return None
    if is_first_turn or _TRIGGER_RE.search(user_message or ""):
        return {"context": _tools.guidance_text()}
    return None


def register(ctx) -> None:
    for name, schema, handler, emoji in _tools.TOOLS:
        ctx.register_tool(
            name=name,
            toolset="shared_brain",
            schema=schema,
            handler=handler,
            check_fn=_tools.check_available,
            emoji=emoji,
        )

    if hasattr(ctx, "register_system_prompt_section"):
        try:
            ctx.register_system_prompt_section(
                "shared-brain.guidance",
                _tools.guidance_text,
                position="after_memory",
                max_chars=2000,
            )
            return
        except Exception as exc:  # fall back to per-turn context
            logger.warning("shared-brain: system prompt section unavailable (%s); using pre_llm_call", exc)
    ctx.register_hook("pre_llm_call", _pre_llm_call)
