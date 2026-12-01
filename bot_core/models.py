"""Shared bot configuration models."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ToolDef:
    tool_name: str
    description: str
    parameters_schema: Dict[str, Any]
    handler_type: str = "builtin"
    handler_config: Dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def to_groq_tool(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.tool_name,
                "description": self.description,
                "parameters": self.parameters_schema or {"type": "object", "properties": {}},
            },
        }


@dataclass
class ValidationRule:
    rule_name: str
    trigger_on: str
    rule_type: str
    rule_config: Dict[str, Any] = field(default_factory=dict)
    on_match: str = "continue"
    on_match_message: Optional[str] = None
    on_match_tool: Optional[str] = None
    on_no_match: Optional[str] = None
    on_no_match_message: Optional[str] = None
    enabled: bool = True
    sort_order: int = 0


@dataclass
class ValidationOutcome:
    matched: bool
    action: str = "continue"
    message: Optional[str] = None
    tool_name: Optional[str] = None
    tool_args: Dict[str, Any] = field(default_factory=dict)
    rule_name: Optional[str] = None
    stop_processing: bool = False

    @property
    def handled(self) -> bool:
        return self.stop_processing or self.action not in ("continue", "")


@dataclass
class ToolResult:
    success: bool
    message: Optional[str] = None
    action: str = "continue"
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BotConfig:
    bot_id: int
    prompt_id: Optional[str]
    bot_name: Optional[str]
    system_prompt: str
    runtime_prompt: str
    strict_policy: str
    models: Dict[str, Any] = field(default_factory=dict)
    voice_settings: Dict[str, Any] = field(default_factory=dict)
    variables: Dict[str, Any] = field(default_factory=dict)
    # Generic call-time personalization definitions (any names the bot author chooses).
    dynamic_variable_definitions: List[Dict[str, Any]] = field(default_factory=list)
    # Templates before runtime substitution ({{var}} / {var}).
    system_prompt_template: str = ""
    runtime_prompt_template: str = ""
    strict_policy_template: str = ""
    tools: List[ToolDef] = field(default_factory=list)
    validations: List[ValidationRule] = field(default_factory=list)
    rag_documents: List[Any] = field(default_factory=list)
    temperature: float = 0.3
    max_tokens: int = 120
    out_of_scope_response: str = "I don't have information about it."
    source: str = "db"

    @property
    def resolved_system_prompt(self) -> str:
        return (self.system_prompt or "").strip()

    def groq_tools(self) -> List[Dict[str, Any]]:
        return [tool.to_groq_tool() for tool in self.tools if tool.enabled]
