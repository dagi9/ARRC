"""Adaptive Workflow Engine — workflow pattern library.

Provides a reusable, versioned library of workflow patterns. Patterns define
the structure of how an objective should be executed, including nodes,
dependencies, guards, checkpoints, and verification gates.

Patterns are composable: a complex objective may require combining several
patterns. Each pattern is a template that AWE instantiates into a concrete
WorkflowGraph for a specific objective.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class NodeType:
    ASSESS = "assess"
    DECOMPOSE = "decompose"
    PLAN = "plan"
    EXECUTE = "execute"
    VERIFY = "verify"
    QA = "qa"
    RECOVER = "recover"
    INTEGRATE = "integrate"
    DELIVER = "deliver"
    REQUEST_CLARIFICATION = "request_clarification"
    WAIT_FOR_APPROVAL = "wait_for_approval"
    INVESTIGATE = "investigate"
    ANALYZE = "analyze"
    DOCUMENT = "document"


@dataclass
class WorkflowNode:
    """A single node in a workflow graph."""

    node_id: str
    node_type: str
    title: str
    description: str = ""
    depends_on: list[str] = field(default_factory=list)
    required_capabilities: list[str] = field(default_factory=list)
    guard: Optional[str] = None  # condition expression
    checkpoint: bool = False
    timeout_seconds: float = 300.0
    retryable: bool = True
    max_retries: int = 3
    verification_required: bool = False
    parallel_safe: bool = True


@dataclass
class WorkflowPattern:
    """A reusable, versioned workflow pattern template.

    A pattern defines the structure of how a class of objectives should be
    executed. It is instantiated into a WorkflowGraph for a specific
    objective by AWE's planner.
    """

    pattern_id: str
    name: str
    description: str
    version: str = "1.0.0"
    purpose: str = ""
    applicability_conditions: list[str] = field(default_factory=list)
    required_inputs: list[str] = field(default_factory=list)
    expected_outputs: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    verification_gates: list[str] = field(default_factory=list)
    risk_considerations: list[str] = field(default_factory=list)
    resource_expectations: dict[str, Any] = field(default_factory=dict)
    adaptation_rules: list[str] = field(default_factory=list)

    # Template nodes (instantiated per-objective).
    nodes: list[WorkflowNode] = field(default_factory=list)
    node_dependencies: dict[str, list[str]] = field(
        default_factory=dict
    )  # node_id -> [dependency node_ids]

    def to_dict(self) -> dict[str, Any]:
        return {
            "pattern_id": self.pattern_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "purpose": self.purpose,
            "applicability_conditions": self.applicability_conditions,
            "required_inputs": self.required_inputs,
            "expected_outputs": self.expected_outputs,
            "dependencies": self.dependencies,
            "verification_gates": self.verification_gates,
            "risk_considerations": self.risk_considerations,
            "resource_expectations": self.resource_expectations,
            "adaptation_rules": self.adaptation_rules,
            "nodes": [n.__dict__ for n in self.nodes],
            "node_dependencies": self.node_dependencies,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkflowPattern":
        return cls(
            pattern_id=data["pattern_id"],
            name=data["name"],
            description=data["description"],
            version=data.get("version", "1.0.0"),
            purpose=data.get("purpose", ""),
            applicability_conditions=list(data.get("applicability_conditions", [])),
            required_inputs=list(data.get("required_inputs", [])),
            expected_outputs=list(data.get("expected_outputs", [])),
            dependencies=list(data.get("dependencies", [])),
            verification_gates=list(data.get("verification_gates", [])),
            risk_considerations=list(data.get("risk_considerations", [])),
            resource_expectations=data.get("resource_expectations", {}),
            adaptation_rules=list(data.get("adaptation_rules", [])),
            nodes=[WorkflowNode(**n) for n in data.get("nodes", [])],
            node_dependencies=data.get("node_dependencies", {}),
        )


# ------------------------------------------------------------------
# Built-in pattern library
# ------------------------------------------------------------------


def _node(node_id, node_type, title, description="", depends_on=None,
          required_capabilities=None, guard=None, checkpoint=False,
          timeout_seconds=300.0, retryable=True, max_retries=3,
          verification_required=False, parallel_safe=True):
    return WorkflowNode(
        node_id=node_id,
        node_type=node_type,
        title=title,
        description=description,
        depends_on=list(depends_on or []),
        required_capabilities=list(required_capabilities or []),
        guard=guard,
        checkpoint=checkpoint,
        timeout_seconds=timeout_seconds,
        retryable=retryable,
        max_retries=max_retries,
        verification_required=verification_required,
        parallel_safe=parallel_safe,
    )


def bug_fix_pattern() -> WorkflowPattern:
    """Pattern for bug fix work: investigate -> analyze -> implement -> test -> verify."""

    nodes = [
        _node("investigate", NodeType.INVESTIGATE, "Investigate the bug",
              "Reproduce and understand the reported issue",
              required_capabilities=["read_file", "search"]),
        _node("analyze", NodeType.ANALYZE, "Analyze root cause",
              "Determine the underlying cause of the bug",
              depends_on=["investigate"],
              required_capabilities=["read_file", "search"]),
        _node("implement", NodeType.EXECUTE, "Implement the fix",
              "Write code to fix the root cause",
              depends_on=["analyze"],
              required_capabilities=["write_file", "read_file"]),
        _node("test", NodeType.VERIFY, "Test the fix",
              "Run tests to verify the fix resolves the issue",
              depends_on=["implement"],
              required_capabilities=["bash.execute"],
              verification_required=True),
        _node("review", NodeType.QA, "QA review",
              "Review the fix for correctness and regressions",
              depends_on=["test"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver the fix",
              "Finalize and deliver the bug fix",
              depends_on=["review"]),
    ]
    deps = {
        "investigate": [],
        "analyze": ["investigate"],
        "implement": ["analyze"],
        "test": ["implement"],
        "review": ["test"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="bug-fix-v1",
        name="Bug Fix",
        description="Investigate, analyze, implement, test, review, deliver a bug fix",
        version="1.0.0",
        purpose="Fix a reported defect with minimal regression risk",
        applicability_conditions=[
            "Objective is a bug fix or defect correction",
            "Existing codebase is available",
        ],
        required_inputs=["bug_report", "reproduction_steps"],
        expected_outputs=["fixed_code", "test_results", "qa_approval"],
        dependencies=[],
        verification_gates=["test", "review"],
        risk_considerations=["regression_risk", "incomplete_fix"],
        resource_expectations={"agents": 1, "parallelism": "low"},
        adaptation_rules=[
            "If test fails, add a correction branch before review",
            "If root cause is unclear, add investigation depth",
        ],
        nodes=nodes,
        node_dependencies=deps,
    )


def feature_implementation_pattern() -> WorkflowPattern:
    """Pattern for feature implementation: plan -> scaffold -> implement -> test -> integrate -> verify."""

    nodes = [
        _node("plan", NodeType.PLAN, "Plan the feature",
              "Design the feature implementation approach",
              required_capabilities=["read_file", "search"]),
        _node("scaffold", NodeType.EXECUTE, "Scaffold the feature",
              "Create project structure and skeleton code",
              depends_on=["plan"],
              required_capabilities=["write_file", "read_file"]),
        _node("implement", NodeType.EXECUTE, "Implement the feature",
              "Write the feature code",
              depends_on=["scaffold"],
              required_capabilities=["write_file", "read_file"]),
        _node("test", NodeType.VERIFY, "Test the feature",
              "Run tests to verify the feature works",
              depends_on=["implement"],
              required_capabilities=["bash.execute"],
              verification_required=True),
        _node("integrate", NodeType.INTEGRATE, "Integrate the feature",
              "Integrate the feature into the codebase",
              depends_on=["test"],
              required_capabilities=["write_file", "read_file"]),
        _node("review", NodeType.QA, "QA review",
              "Review the feature for correctness",
              depends_on=["integrate"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver the feature",
              "Finalize and deliver the feature",
              depends_on=["review"]),
    ]
    deps = {
        "plan": [],
        "scaffold": ["plan"],
        "implement": ["scaffold"],
        "test": ["implement"],
        "integrate": ["test"],
        "review": ["integrate"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="feature-impl-v1",
        name="Feature Implementation",
        description="Plan, scaffold, implement, test, integrate, review, deliver a feature",
        version="1.0.0",
        purpose="Implement a new feature end-to-end",
        applicability_conditions=[
            "Objective is a new feature or capability",
        ],
        required_inputs=["feature_requirements", "acceptance_criteria"],
        expected_outputs=["feature_code", "test_results", "qa_approval"],
        dependencies=[],
        verification_gates=["test", "review"],
        risk_considerations=["scope_creep", "integration_conflicts"],
        resource_expectations={"agents": 1, "parallelism": "medium"},
        adaptation_rules=[
            "If test fails, add correction branch",
            "If integration conflicts, add resolution step",
        ],
        nodes=nodes,
        node_dependencies=deps,
    )


def greenfield_pattern() -> WorkflowPattern:
    """Pattern for greenfield development: assess -> scaffold -> implement -> test -> integrate -> verify -> deliver."""

    nodes = [
        _node("assess", NodeType.ASSESS, "Assess project needs",
              "Determine project structure and requirements",
              required_capabilities=["read_file", "search"]),
        _node("scaffold", NodeType.EXECUTE, "Scaffold the project",
              "Create project structure and configuration",
              depends_on=["assess"],
              required_capabilities=["write_file", "read_file"]),
        _node("implement", NodeType.EXECUTE, "Implement core functionality",
              "Write the core application code",
              depends_on=["scaffold"],
              required_capabilities=["write_file", "read_file"]),
        _node("test", NodeType.VERIFY, "Test the application",
              "Run tests to verify the application",
              depends_on=["implement"],
              required_capabilities=["bash.execute"],
              verification_required=True),
        _node("integrate", NodeType.INTEGRATE, "Integrate components",
              "Integrate all components into a working application",
              depends_on=["test"],
              required_capabilities=["write_file", "read_file"]),
        _node("review", NodeType.QA, "QA review",
              "Review the application for quality",
              depends_on=["integrate"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver the application",
              "Finalize and deliver the application",
              depends_on=["review"]),
    ]
    deps = {
        "assess": [],
        "scaffold": ["assess"],
        "implement": ["scaffold"],
        "test": ["implement"],
        "integrate": ["test"],
        "review": ["integrate"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="greenfield-v1",
        name="Greenfield Development",
        description="Assess, scaffold, implement, test, integrate, review, deliver a new application",
        version="1.0.0",
        purpose="Build a new application from scratch",
        applicability_conditions=[
            "Objective is greenfield development",
            "No existing codebase or minimal existing code",
        ],
        required_inputs=["requirements", "acceptance_criteria"],
        expected_outputs=["application_code", "test_results", "qa_approval"],
        dependencies=[],
        verification_gates=["test", "review"],
        risk_considerations=["scope_creep", "architecture_decisions"],
        resource_expectations={"agents": 1, "parallelism": "medium"},
        adaptation_rules=[
            "If test fails, add correction branch",
            "If requirements change, reassess",
        ],
        nodes=nodes,
        node_dependencies=deps,
    )


def refactoring_pattern() -> WorkflowPattern:
    """Pattern for refactoring: analyze -> plan -> implement -> test -> verify -> deliver."""

    nodes = [
        _node("analyze", NodeType.ANALYZE, "Analyze current code",
              "Understand the code to be refactored",
              required_capabilities=["read_file", "search"]),
        _node("plan", NodeType.PLAN, "Plan the refactor",
              "Design the refactored structure",
              depends_on=["analyze"],
              required_capabilities=["read_file"]),
        _node("implement", NodeType.EXECUTE, "Implement the refactor",
              "Apply the refactoring changes",
              depends_on=["plan"],
              required_capabilities=["write_file", "read_file"]),
        _node("test", NodeType.VERIFY, "Test the refactor",
              "Verify the refactored code still works",
              depends_on=["implement"],
              required_capabilities=["bash.execute"],
              verification_required=True),
        _node("review", NodeType.QA, "QA review",
              "Review the refactored code",
              depends_on=["test"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver the refactor",
              "Finalize and deliver the refactor",
              depends_on=["review"]),
    ]
    deps = {
        "analyze": [],
        "plan": ["analyze"],
        "implement": ["plan"],
        "test": ["implement"],
        "review": ["test"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="refactoring-v1",
        name="Refactoring",
        description="Analyze, plan, implement, test, review, deliver a refactoring",
        version="1.0.0",
        purpose="Restructure existing code without changing behavior",
        applicability_conditions=[
            "Objective is a refactoring or restructuring",
        ],
        required_inputs=["existing_code", "refactoring_goals"],
        expected_outputs=["refactored_code", "test_results"],
        dependencies=[],
        verification_gates=["test", "review"],
        risk_considerations=["behavior_change", "regression"],
        resource_expectations={"agents": 1, "parallelism": "low"},
        adaptation_rules=[
            "If test fails, add correction branch",
        ],
        nodes=nodes,
        node_dependencies=deps,
    )


def testing_pattern() -> WorkflowPattern:
    """Pattern for testing work: analyze -> write tests -> run tests -> verify -> deliver."""

    nodes = [
        _node("analyze", NodeType.ANALYZE, "Analyze test needs",
              "Determine what needs testing",
              required_capabilities=["read_file", "search"]),
        _node("write_tests", NodeType.EXECUTE, "Write tests",
              "Create test cases",
              depends_on=["analyze"],
              required_capabilities=["write_file", "read_file"]),
        _node("run_tests", NodeType.VERIFY, "Run tests",
              "Execute the test suite",
              depends_on=["write_tests"],
              required_capabilities=["bash.execute"],
              verification_required=True),
        _node("review", NodeType.QA, "QA review",
              "Review test quality and coverage",
              depends_on=["run_tests"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver tests",
              "Finalize and deliver the tests",
              depends_on=["review"]),
    ]
    deps = {
        "analyze": [],
        "write_tests": ["analyze"],
        "run_tests": ["write_tests"],
        "review": ["run_tests"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="testing-v1",
        name="Testing",
        description="Analyze, write tests, run tests, review, deliver testing",
        version="1.0.0",
        purpose="Create and execute tests for existing functionality",
        applicability_conditions=[
            "Objective is testing or test creation",
        ],
        required_inputs=["code_to_test", "test_criteria"],
        expected_outputs=["test_code", "test_results"],
        dependencies=[],
        verification_gates=["run_tests", "review"],
        risk_considerations=["incomplete_coverage", "flaky_tests"],
        resource_expectations={"agents": 1, "parallelism": "low"},
        adaptation_rules=[
            "If tests fail, add fix branch",
        ],
        nodes=nodes,
        node_dependencies=deps,
    )


def security_remediation_pattern() -> WorkflowPattern:
    """Pattern for security remediation: investigate -> threat_analyze -> remediate -> security_test -> verify -> deliver."""

    nodes = [
        _node("investigate", NodeType.INVESTIGATE, "Investigate the security issue",
              "Understand the security vulnerability",
              required_capabilities=["read_file", "search"]),
        _node("threat_analyze", NodeType.ANALYZE, "Threat analysis",
              "Analyze the threat model and impact",
              depends_on=["investigate"],
              required_capabilities=["read_file"]),
        _node("remediate", NodeType.EXECUTE, "Implement the remediation",
              "Apply the security fix",
              depends_on=["threat_analyze"],
              required_capabilities=["write_file", "read_file"]),
        _node("security_test", NodeType.VERIFY, "Security testing",
              "Test that the remediation addresses the vulnerability",
              depends_on=["remediate"],
              required_capabilities=["bash.execute"],
              verification_required=True),
        _node("review", NodeType.QA, "Security QA review",
              "Review the security remediation",
              depends_on=["security_test"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver the remediation",
              "Finalize and deliver the security fix",
              depends_on=["review"]),
    ]
    deps = {
        "investigate": [],
        "threat_analyze": ["investigate"],
        "remediate": ["threat_analyze"],
        "security_test": ["remediate"],
        "review": ["security_test"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="security-remediation-v1",
        name="Security Remediation",
        description="Investigate, threat-analyze, remediate, security-test, review, deliver",
        version="1.0.0",
        purpose="Remediate a security vulnerability",
        applicability_conditions=[
            "Objective is a security remediation",
        ],
        required_inputs=["vulnerability_report", "security_criteria"],
        expected_outputs=["remediated_code", "security_test_results"],
        dependencies=[],
        verification_gates=["security_test", "review"],
        risk_considerations=["incomplete_remediation", "new_vulnerabilities"],
        resource_expectations={"agents": 1, "parallelism": "low"},
        adaptation_rules=[
            "If security test fails, add deeper remediation",
        ],
        nodes=nodes,
        node_dependencies=deps,
    )


def documentation_pattern() -> WorkflowPattern:
    """Pattern for documentation work: analyze -> write -> review -> deliver."""

    nodes = [
        _node("analyze", NodeType.ANALYZE, "Analyze documentation needs",
              "Determine what documentation is needed",
              required_capabilities=["read_file", "search"]),
        _node("write", NodeType.EXECUTE, "Write documentation",
              "Create the documentation",
              depends_on=["analyze"],
              required_capabilities=["write_file", "read_file"]),
        _node("review", NodeType.QA, "Review documentation",
              "Review documentation for accuracy",
              depends_on=["write"],
              verification_required=True),
        _node("deliver", NodeType.DELIVER, "Deliver documentation",
              "Finalize and deliver the documentation",
              depends_on=["review"]),
    ]
    deps = {
        "analyze": [],
        "write": ["analyze"],
        "review": ["write"],
        "deliver": ["review"],
    }
    return WorkflowPattern(
        pattern_id="documentation-v1",
        name="Documentation",
        description="Analyze, write, review, deliver documentation",
        version="1.0.0",
        purpose="Create or update project documentation",
        applicability_conditions=[
            "Objective is documentation work",
        ],
        required_inputs=["documentation_requirements"],
        expected_outputs=["documentation"],
        dependencies=[],
        verification_gates=["review"],
        risk_considerations=["inaccurate_documentation"],
        resource_expectations={"agents": 1, "parallelism": "low"},
        adaptation_rules=[],
        nodes=nodes,
        node_dependencies=deps,
    )


# Registry of built-in patterns.
BUILTIN_PATTERNS: dict[str, WorkflowPattern] = {
    "bug-fix-v1": bug_fix_pattern(),
    "feature-impl-v1": feature_implementation_pattern(),
    "greenfield-v1": greenfield_pattern(),
    "refactoring-v1": refactoring_pattern(),
    "testing-v1": testing_pattern(),
    "security-remediation-v1": security_remediation_pattern(),
    "documentation-v1": documentation_pattern(),
}


def get_pattern(pattern_id: str) -> Optional[WorkflowPattern]:
    return BUILTIN_PATTERNS.get(pattern_id)


def list_patterns() -> list[WorkflowPattern]:
    return list(BUILTIN_PATTERNS.values())


def patterns_for_category(category: str) -> list[WorkflowPattern]:
    """Return patterns applicable to a work category."""
    mapping = {
        "bug_fix": ["bug-fix-v1"],
        "feature_implementation": ["feature-impl-v1"],
        "greenfield_development": ["greenfield-v1"],
        "refactoring": ["refactoring-v1"],
        "testing": ["testing-v1"],
        "security_remediation": ["security-remediation-v1"],
        "documentation": ["documentation-v1"],
        "architecture_change": ["greenfield-v1", "refactoring-v1"],
        "integration_work": ["feature-impl-v1"],
        "code_review": ["testing-v1"],
        "performance_optimization": ["refactoring-v1"],
        "investigation_diagnosis": ["bug-fix-v1"],
        "other": ["feature-impl-v1"],
    }
    ids = mapping.get(category, ["feature-impl-v1"])
    return [get_pattern(pid) for pid in ids if get_pattern(pid) is not None]
