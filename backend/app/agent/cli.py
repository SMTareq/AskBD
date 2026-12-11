"""Ask from the terminal, no web UI needed:

    docker compose exec backend python -m app.agent.cli "Which 5 customers spent the most?"
"""

import sys

from app.agent.runtime import ask, build_runtime


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit('usage: python -m app.agent.cli "your question"')
    result = ask(build_runtime(), " ".join(sys.argv[1:]))
    for i, step in enumerate(result.steps, 1):
        print(f"[{i}] {'ok ' if step.ok else 'ERR'} {step.tool}: {step.input}")
        if step.error:
            print(f"      {step.error}")
    print()
    print(f"status={result.status} provider={result.provider} llm_calls={result.llm_calls} {result.elapsed_ms}ms")
    print(result.answer)


if __name__ == "__main__":
    main()
