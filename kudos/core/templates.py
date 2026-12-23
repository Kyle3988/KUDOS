"""Named chat templates: bundled presets plus user-authored templates.

A template bundles everything New Chat needs: a display name, conversation
mode (1:1 or Scene), the system/scene prompt, and (for Scene) the starting
persona cast. User templates persist as JSON in the per-user data directory
(``templates.json``) with atomic writes; bundled presets remain read-only
package resources under ``kudos/presets/`` and appear as 1:1 templates.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from kudos import paths
from kudos.config import (
    CUSTOM_PROMPT,
    DEFAULT_PROMPT,
    DEFAULT_TEMPLATE,
    ScenePersona,
    Settings,
    parse_bool,
    resolve_settings_path,
)
from kudos.core.presets import list_presets
from kudos.core.prompts import list_prompts
from kudos.core.session import MODE_CHAT, MODE_SCENE

TEMPLATES_VERSION = 1


def normalize_template_name(name: Any) -> str:
    """Trim a template name and collapse internal whitespace."""
    return " ".join(str(name or "").split())


@dataclass
class ChatTemplate:
    """One selectable new-chat template (bundled or user-authored)."""

    name: str
    mode: str = MODE_CHAT
    prompt: str = ""
    personas: list[ScenePersona] = field(default_factory=list)
    builtin: bool = False
    ai_opens: bool = False
    """When True, new chats start with the AI speaking first (see ``opening_prompt``)."""
    opening_prompt: str = ""
    """Predefined opening text. Empty (with ``ai_opens``) means the AI generates
    its own opening; non-empty means this exact text is the first AI message."""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "mode": self.mode,
            "prompt": self.prompt,
            "personas": [persona.to_dict() for persona in self.personas],
            "ai_opens": self.ai_opens,
            "opening_prompt": self.opening_prompt,
        }

    @classmethod
    def from_dict(cls, data: Any) -> ChatTemplate | None:
        if not isinstance(data, dict):
            return None
        name = normalize_template_name(data.get("name"))
        if not name:
            return None
        mode = str(data.get("mode") or MODE_CHAT)
        if mode not in (MODE_CHAT, MODE_SCENE):
            mode = MODE_CHAT
        personas: list[ScenePersona] = []
        seen: set[str] = set()
        raw_personas = data.get("personas", data.get("scene_personas"))
        if isinstance(raw_personas, list):
            for item in raw_personas:
                persona = ScenePersona.from_dict(item)
                if persona is None:
                    continue
                key = persona.name.casefold()
                if key in seen:
                    continue
                seen.add(key)
                personas.append(persona)
        return cls(
            name=name,
            mode=mode,
            prompt=str(data.get("prompt") or "").strip(),
            personas=personas,
            builtin=False,
            ai_opens=parse_bool(data.get("ai_opens"), False),
            opening_prompt=str(data.get("opening_prompt") or "").strip(),
        )


def _resolve_templates_path(path: Path | None = None) -> Path:
    return Path(path) if path is not None else paths.get_templates_path()


def builtin_templates() -> list[ChatTemplate]:
    """Read-only templates backing the bundled preset Markdown files."""
    return [
        ChatTemplate(
            name=preset.name,
            mode=preset.mode,
            prompt=preset.content.strip(),
            personas=list(preset.personas),
            builtin=True,
        )
        for preset in list_presets()
    ]


def _bundled_name_map() -> dict[str, str]:
    return {template.name.casefold(): template.name for template in builtin_templates()}


def is_bundled_name(name: str) -> bool:
    return normalize_template_name(name).casefold() in _bundled_name_map()


def list_user_templates(path: Path | None = None) -> list[ChatTemplate]:
    """Load user templates defensively; malformed or shadowed entries are skipped."""
    resolved = _resolve_templates_path(path)
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(raw, dict):
        items = raw.get("templates")
    elif isinstance(raw, list):
        items = raw
    else:
        return []
    if not isinstance(items, list):
        return []
    bundled = _bundled_name_map()
    templates: list[ChatTemplate] = []
    seen: set[str] = set()
    for item in items:
        template = ChatTemplate.from_dict(item)
        if template is None:
            continue
        key = template.name.casefold()
        if key in seen or key in bundled:
            continue
        seen.add(key)
        templates.append(template)
    templates.sort(key=lambda template: template.name.casefold())
    return templates


def list_templates(path: Path | None = None) -> list[ChatTemplate]:
    """Bundled templates first (alphabetical), then user templates (alphabetical)."""
    return builtin_templates() + list_user_templates(path)


def template_by_name(name: str, path: Path | None = None) -> ChatTemplate | None:
    wanted = normalize_template_name(name)
    if not wanted:
        return None
    for template in list_templates(path):
        if template.name == wanted:
            return template
    return None


def _write_user_templates(templates: list[ChatTemplate], path: Path | None = None) -> Path:
    resolved = _resolve_templates_path(path)
    ordered = sorted(templates, key=lambda template: template.name.casefold())
    payload = {
        "version": TEMPLATES_VERSION,
        "templates": [template.to_dict() for template in ordered],
    }
    resolved.parent.mkdir(parents=True, exist_ok=True)
    temporary = resolved.with_name(resolved.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    if os.name == "posix":
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
    os.replace(temporary, resolved)
    return resolved


def save_template(
    template: ChatTemplate,
    original_name: str | None = None,
    path: Path | None = None,
) -> ChatTemplate:
    """Create or update a user template; validates and writes atomically."""
    name = normalize_template_name(template.name)
    if not name:
        raise ValueError("Template name must not be empty.")
    bundled = _bundled_name_map()
    if name.casefold() in bundled:
        raise ValueError(
            f"'{bundled[name.casefold()]}' is a bundled preset and cannot be "
            "modified. Duplicate it under a new name instead."
        )
    if template.mode not in (MODE_CHAT, MODE_SCENE):
        raise ValueError("Conversation mode must be 1:1 chat or Scene.")
    prompt = template.prompt.strip()
    if template.mode == MODE_CHAT and not prompt:
        raise ValueError("System prompt must not be empty for a 1:1 template.")
    personas: list[ScenePersona] = []
    seen_personas: set[str] = set()
    for persona in template.personas:
        persona_name = normalize_template_name(persona.name)
        if not persona_name:
            continue
        key = persona_name.casefold()
        if key in seen_personas:
            continue
        seen_personas.add(key)
        personas.append(
            ScenePersona(name=persona_name, description=persona.description.strip())
        )

    existing = list_user_templates(path)
    original = (
        normalize_template_name(original_name) if original_name is not None else None
    )
    remaining: list[ChatTemplate] = []
    for stored in existing:
        if original is not None and stored.name == original:
            continue
        if stored.name.casefold() == name.casefold():
            raise ValueError(f"A template named '{stored.name}' already exists.")
        remaining.append(stored)
    saved = ChatTemplate(
        name=name,
        mode=template.mode,
        prompt=prompt,
        personas=personas,
        builtin=False,
        ai_opens=bool(template.ai_opens),
        opening_prompt=template.opening_prompt.strip(),
    )
    remaining.append(saved)
    _write_user_templates(remaining, path)
    return saved


def delete_template(name: str, path: Path | None = None) -> bool:
    """Delete a user template; bundled presets and missing names return False."""
    wanted = normalize_template_name(name)
    if not wanted or is_bundled_name(wanted):
        return False
    existing = list_user_templates(path)
    remaining = [template for template in existing if template.name != wanted]
    if len(remaining) == len(existing):
        return False
    _write_user_templates(remaining, path)
    return True


def suggested_copy_name(name: str, path: Path | None = None) -> str:
    """Return a unique ``<name> copy`` template name."""
    existing = {template.name.casefold() for template in list_templates(path)}
    base = normalize_template_name(f"{name} copy") or "Template copy"
    candidate = base
    counter = 2
    while candidate.casefold() in existing:
        candidate = f"{base} {counter}"
        counter += 1
    return candidate


def _legacy_personas(raw: Any) -> list[ScenePersona]:
    if not isinstance(raw, list):
        return []
    personas: list[ScenePersona] = []
    seen: set[str] = set()
    for item in raw:
        persona = ScenePersona.from_dict(item)
        if persona is None:
            continue
        key = persona.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        personas.append(persona)
    return personas


def _unique_name(base: str, taken: set[str]) -> str:
    candidate = base
    counter = 2
    while candidate.casefold() in taken:
        candidate = f"{base} {counter}"
        counter += 1
    taken.add(candidate.casefold())
    return candidate


def migrate_legacy_templates(
    settings: Settings,
    settings_path: Path | None = None,
    prompts_dir: Path | None = None,
    templates_path: Path | None = None,
) -> Settings:
    """One-time import of legacy prompts and scene/custom settings.

    Runs only when ``templates.json`` does not exist yet. Legacy files are
    never deleted. Returns settings with a valid ``default_template``.
    """
    resolved = _resolve_templates_path(templates_path)
    if resolved.exists():
        return settings

    taken = {template.name.casefold() for template in builtin_templates()}
    user_templates: list[ChatTemplate] = []

    try:
        legacy_prompts = list_prompts(prompts_dir)
    except OSError:
        legacy_prompts = []
    for prompt in legacy_prompts:
        name = normalize_template_name(prompt.name)
        content = prompt.content.strip()
        if not name or not content or name.casefold() in taken:
            continue
        taken.add(name.casefold())
        user_templates.append(
            ChatTemplate(name=name, mode=MODE_CHAT, prompt=content, personas=[])
        )

    raw_path = Path(settings_path) if settings_path is not None else resolve_settings_path()
    try:
        loaded = json.loads(raw_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        loaded = {}
    raw: dict[str, Any] = loaded if isinstance(loaded, dict) else {}

    migrated_default: str | None = None
    legacy_mode = str(raw.get("mode") or MODE_CHAT)
    if legacy_mode not in (MODE_CHAT, MODE_SCENE):
        legacy_mode = MODE_CHAT
    scene_prompt = str(raw.get("scene_prompt") or "").strip()
    scene_personas = _legacy_personas(raw.get("scene_personas"))
    legacy_default_prompt = str(raw.get("default_prompt") or "").strip()
    legacy_default_text = str(raw.get("default_prompt_text") or "")
    legacy_system_prompt = str(raw.get("system_prompt") or "")

    has_legacy_scene = (
        bool(scene_prompt) or bool(scene_personas) or legacy_mode == MODE_SCENE
    )
    custom_text = ""
    if "default_prompt" not in raw and legacy_system_prompt.strip():
        custom_text = legacy_system_prompt.strip()
    elif legacy_default_prompt in (CUSTOM_PROMPT, "Custom"):
        custom_text = (legacy_default_text or legacy_system_prompt).strip()

    if has_legacy_scene:
        name = _unique_name(
            "Default scene" if legacy_mode == MODE_SCENE else "Default prompt",
            taken,
        )
        user_templates.append(
            ChatTemplate(
                name=name,
                mode=legacy_mode,
                prompt=scene_prompt,
                personas=scene_personas,
            )
        )
        migrated_default = name
    elif custom_text:
        name = _unique_name("Default prompt", taken)
        user_templates.append(
            ChatTemplate(name=name, mode=MODE_CHAT, prompt=custom_text, personas=[])
        )
        migrated_default = name

    _write_user_templates(user_templates, resolved)

    updated = (
        replace(settings, default_template=migrated_default)
        if migrated_default
        else settings
    )
    available = {template.name.casefold() for template in builtin_templates()} | {
        template.name.casefold() for template in user_templates
    }
    if updated.default_template.casefold() not in available:
        if DEFAULT_TEMPLATE.casefold() in available:
            fallback = DEFAULT_TEMPLATE
        else:
            all_templates = builtin_templates() + sorted(
                user_templates, key=lambda template: template.name.casefold()
            )
            fallback = all_templates[0].name if all_templates else DEFAULT_PROMPT
        updated = replace(updated, default_template=fallback)
    return updated
