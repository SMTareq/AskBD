from dataclasses import dataclass, field


class QueryFailed(Exception):
    """The database refused or could not finish the query. The message is safe to show the model."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    truncated: bool = False  # more rows existed than max_rows
    elapsed_ms: int = 0
    extra: dict = field(default_factory=dict)
