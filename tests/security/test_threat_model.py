import re
import subprocess
from pathlib import Path

import pytest

from app.agents.triage.deps import TriageDeps
from app.agents.triage.graph import build_triage_graph
from app.ai.intake import IntakeService
from app.ai.llm.fake import FakeLLM

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "app" / "agents"

NETWORK_MODULES = {
    "httpx",
    "requests",
    "urllib",
    "urllib3",
    "aiohttp",
    "socket",
    "boto3",
    "smtplib",
}
EXPECTED_NODES = {
    "parse_intake",
    "resolve_pet",
    "fetch_history",
    "retrieve_guidelines",
    "assess",
    "human_review",
    "finalize",
}


def imported_modules(path: Path) -> set[str]:
    modules = set()
    for line in path.read_text().splitlines():
        match = re.match(r"\s*(?:from|import)\s+([\w.]+)", line)
        if match:
            modules.add(match.group(1).split(".")[0])
    return modules


def test_agent_package_imports_no_network_or_cloud_clients():
    for path in AGENT_DIR.rglob("*.py"):
        assert not imported_modules(path) & NETWORK_MODULES, path


def test_agent_dependencies_are_limited_to_reading_capabilities():
    assert set(TriageDeps.__dataclass_fields__) == {
        "intake",
        "llm",
        "retriever",
        "find_pet",
        "pet_history",
        "token_budget",
        "confidence_threshold",
        "guideline_count",
    }


def test_agent_graph_has_exactly_the_expected_nodes():
    from langgraph.checkpoint.memory import InMemorySaver

    deps = TriageDeps(
        intake=IntakeService(FakeLLM([])),
        llm=FakeLLM([]),
        retriever=None,
        find_pet=None,
        pet_history=None,
    )

    graph = build_triage_graph(deps, InMemorySaver())

    assert set(graph.get_graph().nodes) - {"__start__", "__end__"} == EXPECTED_NODES


def test_urgent_cases_cannot_reach_finalize_without_human_review():
    from app.agents.triage.nodes import route_after_assess

    assert route_after_assess({"needs_review": True}) == "human_review"
    assert route_after_assess({"needs_review": False}) == "finalize"
    assert route_after_assess({}) == "finalize"


def tracked_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    return [ROOT / line for line in output.splitlines() if line]


SECRET_PATTERNS = {
    "aws access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "github token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "slack token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    "bearer jwt": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
}


def test_no_secrets_are_committed():
    findings = []
    for path in tracked_files():
        if path.suffix in {".lock", ".jsonl", ".png"} or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for name, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                findings.append(f"{path.relative_to(ROOT)}: {name}")
    assert not findings, findings


def test_env_files_are_ignored_and_not_tracked():
    names = {p.name for p in tracked_files()}
    assert ".env" not in names
    assert ".env" in (ROOT / ".gitignore").read_text().splitlines()


@pytest.mark.parametrize(
    "scanner_input",
    ["AKIA" + "ABCDEFGHIJKLMNOP", "-----BEGIN " + "PRIVATE KEY-----", "ghp_" + "a" * 36],
)
def test_secret_patterns_detect_known_formats(scanner_input):
    assert any(p.search(scanner_input) for p in SECRET_PATTERNS.values())
