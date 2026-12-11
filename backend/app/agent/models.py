from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolOutcome:
    """What a tool gives back to the agent loop."""

    ok: bool
    error: str = ""
    text: str = ""  # describe_table output
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    elapsed_ms: int = 0
    sql: str = ""  # the query that actually ran


class Tools(Protocol):
    def run_sql(self, sql: str, question: str) -> ToolOutcome: ...

    def describe_table(self, table: str, question: str) -> ToolOutcome: ...


@dataclass
class Step:
    tool: str
    input: str
    ok: bool
    error: str = ""
    row_count: int | None = None
    elapsed_ms: int | None = None


@dataclass
class AgentResult:
    status: str  # ok | failed | error
    answer: str
    steps: list[Step] = field(default_factory=list)
    sql: str = ""  # last query that ran successfully
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    provider: str = ""
    llm_calls: int = 0
    elapsed_ms: int = 0
