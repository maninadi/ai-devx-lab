
from pathlib import Path

from agent.claim_review import LiteralFactIndex

from agent.evidence import (
    search_repository,
    read_file_range,
)

from agent.tools import (
    list_files,
    read_file,
)

from agent.tool_contracts import (
    canonical_tool_contracts,
)

from agent.tool_registry import ToolRegistry


def build_repository_registry(
    repo_root: Path,
    literal_index: LiteralFactIndex,
) -> ToolRegistry:

    registry = ToolRegistry()

    handlers = {
        "list_files": (
            lambda args: list_files(repo_root)
        ),

        "read_file": (
            lambda args: read_file(
                repo_root,
                args["path"],
            )
        ),

        "search_repository": (
            lambda args: search_repository(
                repo_root=repo_root,
                query=args["query"],
            )
        ),

        "read_file_range": (
            lambda args: read_file_range(
                repo_root=repo_root,
                path=args["path"],
                start_line=args["start_line"],
                end_line=args["end_line"],
            )
        ),

        "review_constant": (
            lambda args: literal_index.review(
                name=args["name"],
                expected_literal=(
                    args["expected_literal"]
                ),
            )
        ),
    }

    capabilities = {
        "list_files": "repository.read",
        "read_file": "repository.read",
        "search_repository": "repository.search",
        "read_file_range": "repository.read",
        "review_constant": "evidence.review",
    }

    contracts = canonical_tool_contracts()

    declared_names = {
        contract["name"]
        for contract in contracts
    }

    if not (
        declared_names
        == handlers.keys()
        == capabilities.keys()
    ):
        raise RuntimeError(
            "Repository tool configuration mismatch"
        )

    for contract in contracts:

        name = contract["name"]

        registry.register(
            contract=contract,
            handler=handlers[name],
            capability=capabilities[name],
            source="local",
            read_only=True,
        )

    return registry
