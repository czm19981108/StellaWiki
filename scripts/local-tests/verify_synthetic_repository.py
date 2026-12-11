#!/usr/bin/env python3
"""Verify the public synthetic repository's deterministic StellaWiki evidence."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from stellawiki.analyzers import RepositoryProfiler  # noqa: E402
from stellawiki.business_facts import extract_business_facts  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "repository", nargs="?", default=str(ROOT / "test-projects" / "synthetic-revolution")
    )
    args = parser.parse_args()
    repository = Path(args.repository).resolve()
    profile = RepositoryProfiler().profile(repository)
    analysis = profile.java_analysis
    assert analysis is not None, "Java analysis is missing"
    assert profile.modules == ["synthetic-api", "synthetic-web"], profile.modules
    assert not profile.warnings and not analysis.warnings, (profile.warnings, analysis.warnings)

    endpoints = {(tuple(item.http_methods), item.path) for item in analysis.endpoints}
    assert endpoints == {
        (("GET",), "/api/v1/schedules/next"),
        (("POST",), "/api/v1/requests/actions"),
    }, endpoints
    statements = {(item.statement_id, item.command): set(item.tables)
                  for item in analysis.sql_statements}
    assert statements == {
        ("findNextDate", "SELECT"): {"synthetic_release_schedule"},
        ("findStatus", "SELECT"): {"synthetic_service_request"},
        ("insertActionAudit", "INSERT"): {"synthetic_action_audit"},
        ("insertReceipt", "INSERT"): {"synthetic_task_receipt"},
    }, statements
    assert [(item.protocol, item.direction, item.interface)
            for item in analysis.rpc_endpoints] == [
        ("dubbo", "consumer", "example.synthetic.api.RemoteFlowApi")
    ]
    assert [(item.broker, item.direction, item.destination)
            for item in analysis.message_endpoints] == [
        ("kafka", "consumer", "synthetic.task.created")
    ]
    relations = {(item.source, item.kind, item.target) for item in analysis.relations}
    assert (
        "example.synthetic.schedule.ReleaseDateController", "uses-mapper",
        "example.synthetic.schedule.ReleaseDateMapper",
    ) in relations
    assert (
        "example.synthetic.workflow.WorkflowServiceImpl", "uses-mapper",
        "example.synthetic.workflow.WorkflowMapper",
    ) in relations

    facts = extract_business_facts(repository, profile.modules)
    assert len(facts) >= 10, f"too few source-backed business facts: {len(facts)}"
    assert sum(item.fact_type == "process-step" for item in facts) == 4
    for item in [*analysis.endpoints, *analysis.sql_statements,
                 *analysis.rpc_endpoints, *analysis.message_endpoints, *facts]:
        evidence = getattr(item, "evidence", None)
        path = repository / (evidence.path if evidence else item.path)
        line = evidence.line_start if evidence else item.line_start
        assert path.is_file() and line and line <= len(path.read_text(encoding="utf-8").splitlines()), (
            path, line,
        )
    print(f"PASS: modules={len(profile.modules)} java_files={profile.languages['java'].files} "
          f"endpoints={len(analysis.endpoints)} sql={len(analysis.sql_statements)} "
          f"dubbo={len(analysis.rpc_endpoints)} kafka={len(analysis.message_endpoints)} "
          f"business_facts={len(facts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
