import uuid
from dataclasses import dataclass, field


@dataclass
class ToolContext:
    """What the server knows about the request. Never comes from the model."""

    session_id: uuid.UUID | None = None  # None in quick_chat and the __main__ samples
    client_ip: str = "unknown"
    user_messages: list[str] = field(default_factory=list)  # everything the user typed in this session
