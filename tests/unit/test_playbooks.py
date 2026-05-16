"""Tests for Phase 5 — Playbook Generators (markdown, YAML, JSON).

Coverage targets:
- MarkdownPlaybookGenerator: format/extension, content correctness, edge cases
- YAMLPlaybookGenerator: format/extension, valid YAML, field presence
- JSONPlaybookGenerator: format/extension, valid JSON, field presence
- IPlaybookGenerator compliance for all three generators
- Shared edge cases: special chars, multiline content, step ordering
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
import yaml

from ewis.core.interfaces import IPlaybookGenerator
from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
)
from ewis.playbooks import (
    JSONPlaybookGenerator,
    MarkdownPlaybookGenerator,
    YAMLPlaybookGenerator,
)
from ewis.playbooks._serialization import workflow_to_dict

# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

_FIXED_TS = datetime(2026, 5, 16, 10, 0, 0, tzinfo=timezone.utc)
_FIXED_UUID = UUID("00000000-0000-0000-0000-000000000001")


def _make_step(
    sequence: int = 1,
    activity_type: ActivityType = ActivityType.TERMINAL_COMMAND,
    content: str = "echo hello",
    intent: str = "greet the system",
    duration_ms: int | None = 150,
    exit_code: int | None = 0,
) -> WorkflowStep:
    return WorkflowStep(
        sequence=sequence,
        activity_type=activity_type,
        content=content,
        intent=intent,
        timestamp=_FIXED_TS,
        duration_ms=duration_ms,
        exit_code=exit_code,
    )


@pytest.fixture
def rich_workflow() -> Workflow:
    """Workflow with all optional fields populated."""
    act_id = uuid4()
    return Workflow(
        id=_FIXED_UUID,
        name="Deploy Service",
        description="Deploys a microservice to production via kubectl.",
        steps=[
            _make_step(1, ActivityType.TERMINAL_COMMAND, "kubectl apply -f deploy.yaml", "apply deployment manifest"),
            _make_step(2, ActivityType.TERMINAL_COMMAND, "kubectl rollout status deploy/svc", "wait for rollout"),
        ],
        status=WorkflowStatus.VALIDATED,
        confidence=ConfidenceLevel.HIGH,
        tags=["deploy", "kubernetes", "production"],
        workspace="platform-team",
        metadata={"env": "production", "owner": "infra"},
        source_activities=[act_id],
        created_at=_FIXED_TS,
        updated_at=_FIXED_TS,
    )


@pytest.fixture
def minimal_workflow() -> Workflow:
    """Workflow with no optional fields — empty steps, no tags, no workspace."""
    return Workflow(
        id=_FIXED_UUID,
        name="Minimal",
        description="A bare minimum workflow",
        steps=[],
        workspace=None,
        tags=[],
        source_activities=[],
        metadata={},
        created_at=_FIXED_TS,
        updated_at=_FIXED_TS,
    )


@pytest.fixture
def md_gen() -> MarkdownPlaybookGenerator:
    return MarkdownPlaybookGenerator()


@pytest.fixture
def yaml_gen() -> YAMLPlaybookGenerator:
    return YAMLPlaybookGenerator()


@pytest.fixture
def json_gen() -> JSONPlaybookGenerator:
    return JSONPlaybookGenerator()


# ---------------------------------------------------------------------------
# TestMarkdownPlaybookGenerator
# ---------------------------------------------------------------------------


class TestMarkdownPlaybookGenerator:
    def test_format_property(self, md_gen: MarkdownPlaybookGenerator) -> None:
        assert md_gen.format == "markdown"

    def test_extension_property(self, md_gen: MarkdownPlaybookGenerator) -> None:
        assert md_gen.extension == "md"

    def test_implements_interface(self, md_gen: MarkdownPlaybookGenerator) -> None:
        assert isinstance(md_gen, IPlaybookGenerator)

    def test_generate_returns_string(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_generate_contains_h1_name(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "# Deploy Service" in result

    def test_generate_contains_description(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "Deploys a microservice to production via kubectl." in result

    def test_generate_contains_status(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "validated" in result

    def test_generate_contains_confidence(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "high" in result

    def test_generate_contains_tags(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "deploy" in result
        assert "kubernetes" in result
        assert "production" in result

    def test_generate_no_tags_shows_dash(self, md_gen: MarkdownPlaybookGenerator, minimal_workflow: Workflow) -> None:
        result = md_gen.generate(minimal_workflow)
        # Tags row should show — for empty tags
        assert "| Tags | — |" in result

    def test_generate_workspace_shown(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "platform-team" in result

    def test_generate_no_workspace_shows_dash(self, md_gen: MarkdownPlaybookGenerator, minimal_workflow: Workflow) -> None:
        result = md_gen.generate(minimal_workflow)
        assert "| Workspace | — |" in result

    def test_generate_step_intent(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "apply deployment manifest" in result
        assert "wait for rollout" in result

    def test_generate_step_content(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "kubectl apply -f deploy.yaml" in result
        assert "kubectl rollout status deploy/svc" in result

    def test_generate_step_activity_type(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "`terminal_command`" in result

    def test_generate_step_count_in_header(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "## Steps (2 total)" in result

    def test_generate_step_numbering(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "### Step 1 —" in result
        assert "### Step 2 —" in result

    def test_generate_step_ordering_by_sequence(self, md_gen: MarkdownPlaybookGenerator) -> None:
        # Insert steps in reverse sequence order
        wf = Workflow(
            name="Ordered",
            description="Test ordering",
            steps=[
                _make_step(3, content="step three", intent="third"),
                _make_step(1, content="step one", intent="first"),
                _make_step(2, content="step two", intent="second"),
            ],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        result = md_gen.generate(wf)
        pos1 = result.index("step one")
        pos2 = result.index("step two")
        pos3 = result.index("step three")
        assert pos1 < pos2 < pos3

    def test_generate_step_duration_ms_shown(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "150 ms" in result

    def test_generate_step_exit_code_shown(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "Exit code" in result
        assert "| Exit code | 0 |" in result

    def test_generate_step_no_optional_fields_no_property_table(self, md_gen: MarkdownPlaybookGenerator) -> None:
        wf = Workflow(
            name="No Props",
            description="Step with no optional fields",
            steps=[_make_step(1, duration_ms=None, exit_code=None)],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        result = md_gen.generate(wf)
        # Property table should not appear when both optional fields are None
        assert "| Duration |" not in result
        assert "| Exit code |" not in result

    def test_generate_empty_steps_shows_placeholder(self, md_gen: MarkdownPlaybookGenerator, minimal_workflow: Workflow) -> None:
        result = md_gen.generate(minimal_workflow)
        assert "_No steps recorded._" in result

    def test_generate_source_activities_listed(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "## Source Activities" in result
        # UUIDs formatted as inline code
        src_id = str(rich_workflow.source_activities[0])
        assert f"`{src_id}`" in result

    def test_generate_no_source_activities_no_section(self, md_gen: MarkdownPlaybookGenerator, minimal_workflow: Workflow) -> None:
        result = md_gen.generate(minimal_workflow)
        assert "## Source Activities" not in result

    def test_generate_metadata_json_block(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert "## Additional Metadata" in result
        assert "```json" in result
        assert '"env"' in result
        assert '"production"' in result

    def test_generate_no_metadata_no_section(self, md_gen: MarkdownPlaybookGenerator, minimal_workflow: Workflow) -> None:
        result = md_gen.generate(minimal_workflow)
        assert "## Additional Metadata" not in result

    def test_generate_is_deterministic(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        assert md_gen.generate(rich_workflow) == md_gen.generate(rich_workflow)

    def test_generate_workflow_id_in_metadata_table(self, md_gen: MarkdownPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = md_gen.generate(rich_workflow)
        assert str(rich_workflow.id) in result


# ---------------------------------------------------------------------------
# TestYAMLPlaybookGenerator
# ---------------------------------------------------------------------------


class TestYAMLPlaybookGenerator:
    def test_format_property(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        assert yaml_gen.format == "yaml"

    def test_extension_property(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        assert yaml_gen.extension == "yaml"

    def test_implements_interface(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        assert isinstance(yaml_gen, IPlaybookGenerator)

    def test_generate_returns_string(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = yaml_gen.generate(rich_workflow)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_generate_produces_valid_yaml(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = yaml_gen.generate(rich_workflow)
        parsed = yaml.safe_load(result)
        assert isinstance(parsed, dict)

    def test_generate_has_id(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert parsed["id"] == str(rich_workflow.id)

    def test_generate_has_name(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert parsed["name"] == "Deploy Service"

    def test_generate_has_description(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert "microservice" in parsed["description"]

    def test_generate_has_status(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert parsed["status"] == "validated"

    def test_generate_has_confidence(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert parsed["confidence"] == "high"

    def test_generate_tags_list(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert isinstance(parsed["tags"], list)
        assert "deploy" in parsed["tags"]
        assert "kubernetes" in parsed["tags"]

    def test_generate_empty_tags_is_empty_list(self, yaml_gen: YAMLPlaybookGenerator, minimal_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(minimal_workflow))
        assert parsed["tags"] == []

    def test_generate_workspace_present(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert parsed["workspace"] == "platform-team"

    def test_generate_workspace_none_is_null(self, yaml_gen: YAMLPlaybookGenerator, minimal_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(minimal_workflow))
        assert parsed["workspace"] is None

    def test_generate_steps_list(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert isinstance(parsed["steps"], list)
        assert len(parsed["steps"]) == 2

    def test_generate_step_fields_present(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        step = parsed["steps"][0]
        assert step["sequence"] == 1
        assert step["activity_type"] == "terminal_command"
        assert "apply deployment manifest" in step["intent"]
        assert "kubectl apply" in step["content"]

    def test_generate_steps_sorted_by_sequence(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        wf = Workflow(
            name="Sorted",
            description="Test ordering",
            steps=[
                _make_step(3, intent="third"),
                _make_step(1, intent="first"),
                _make_step(2, intent="second"),
            ],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = yaml.safe_load(yaml_gen.generate(wf))
        sequences = [s["sequence"] for s in parsed["steps"]]
        assert sequences == [1, 2, 3]

    def test_generate_source_activities_list(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert isinstance(parsed["source_activities"], list)
        assert len(parsed["source_activities"]) == 1
        assert parsed["source_activities"][0] == str(rich_workflow.source_activities[0])

    def test_generate_metadata_dict(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert parsed["metadata"] == {"env": "production", "owner": "infra"}

    def test_generate_is_deterministic(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        assert yaml_gen.generate(rich_workflow) == yaml_gen.generate(rich_workflow)

    def test_generate_timestamps_are_strings(self, yaml_gen: YAMLPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = yaml.safe_load(yaml_gen.generate(rich_workflow))
        assert isinstance(parsed["created_at"], str)
        assert isinstance(parsed["updated_at"], str)


# ---------------------------------------------------------------------------
# TestJSONPlaybookGenerator
# ---------------------------------------------------------------------------


class TestJSONPlaybookGenerator:
    def test_format_property(self, json_gen: JSONPlaybookGenerator) -> None:
        assert json_gen.format == "json"

    def test_extension_property(self, json_gen: JSONPlaybookGenerator) -> None:
        assert json_gen.extension == "json"

    def test_implements_interface(self, json_gen: JSONPlaybookGenerator) -> None:
        assert isinstance(json_gen, IPlaybookGenerator)

    def test_generate_returns_string(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = json_gen.generate(rich_workflow)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_generate_produces_valid_json(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = json_gen.generate(rich_workflow)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_generate_has_required_fields(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        for key in ("id", "name", "description", "status", "confidence", "tags", "steps"):
            assert key in parsed, f"Missing key: {key}"

    def test_generate_has_id(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert parsed["id"] == str(rich_workflow.id)

    def test_generate_has_name(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert parsed["name"] == "Deploy Service"

    def test_generate_has_status(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert parsed["status"] == "validated"

    def test_generate_tags_list(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert isinstance(parsed["tags"], list)
        assert "deploy" in parsed["tags"]

    def test_generate_empty_tags_is_empty_list(self, json_gen: JSONPlaybookGenerator, minimal_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(minimal_workflow))
        assert parsed["tags"] == []

    def test_generate_workspace_null(self, json_gen: JSONPlaybookGenerator, minimal_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(minimal_workflow))
        assert parsed["workspace"] is None

    def test_generate_workspace_present(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert parsed["workspace"] == "platform-team"

    def test_generate_steps_list(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert isinstance(parsed["steps"], list)
        assert len(parsed["steps"]) == 2

    def test_generate_step_fields_present(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        step = parsed["steps"][0]
        assert step["sequence"] == 1
        assert step["activity_type"] == "terminal_command"
        assert "kubectl apply" in step["content"]

    def test_generate_steps_sorted_by_sequence(self, json_gen: JSONPlaybookGenerator) -> None:
        wf = Workflow(
            name="Sorted",
            description="Test ordering",
            steps=[
                _make_step(3, intent="third"),
                _make_step(1, intent="first"),
                _make_step(2, intent="second"),
            ],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = json.loads(json_gen.generate(wf))
        sequences = [s["sequence"] for s in parsed["steps"]]
        assert sequences == [1, 2, 3]

    def test_generate_source_activities_strings(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert isinstance(parsed["source_activities"], list)
        for act_id in parsed["source_activities"]:
            assert isinstance(act_id, str)
            # Must be valid UUID format
            UUID(act_id)

    def test_generate_metadata_dict(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert parsed["metadata"] == {"env": "production", "owner": "infra"}

    def test_generate_is_indented(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        result = json_gen.generate(rich_workflow)
        # 2-space indented output spans multiple lines
        assert "\n" in result
        assert "  " in result

    def test_generate_is_deterministic(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        assert json_gen.generate(rich_workflow) == json_gen.generate(rich_workflow)

    def test_generate_timestamps_are_strings(self, json_gen: JSONPlaybookGenerator, rich_workflow: Workflow) -> None:
        parsed = json.loads(json_gen.generate(rich_workflow))
        assert isinstance(parsed["created_at"], str)
        assert isinstance(parsed["updated_at"], str)


# ---------------------------------------------------------------------------
# TestSharedEdgeCases — behaviour common across all three generators
# ---------------------------------------------------------------------------


class TestSharedEdgeCases:
    @pytest.mark.parametrize("gen_cls", [MarkdownPlaybookGenerator, YAMLPlaybookGenerator, JSONPlaybookGenerator])
    def test_all_generators_produce_non_empty_string(self, gen_cls: type, rich_workflow: Workflow) -> None:
        gen = gen_cls()
        result = gen.generate(rich_workflow)
        assert isinstance(result, str)
        assert len(result) > 0

    @pytest.mark.parametrize("gen_cls", [MarkdownPlaybookGenerator, YAMLPlaybookGenerator, JSONPlaybookGenerator])
    def test_all_generators_handle_minimal_workflow(self, gen_cls: type, minimal_workflow: Workflow) -> None:
        gen = gen_cls()
        result = gen.generate(minimal_workflow)
        assert isinstance(result, str)
        assert "Minimal" in result

    def test_special_chars_in_content_yaml(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        wf = Workflow(
            name="Special",
            description='Contains: colons, "quotes", and \\backslashes',
            steps=[_make_step(1, content='echo "hello: world"', intent="test special chars")],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        result = yaml_gen.generate(wf)
        parsed = yaml.safe_load(result)
        assert parsed["steps"][0]["content"] == 'echo "hello: world"'

    def test_special_chars_in_content_json(self, json_gen: JSONPlaybookGenerator) -> None:
        wf = Workflow(
            name="Special",
            description='Contains: colons, "quotes", and \\backslashes',
            steps=[_make_step(1, content='echo "hello: world"', intent="test special chars")],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        result = json_gen.generate(wf)
        parsed = json.loads(result)
        assert parsed["steps"][0]["content"] == 'echo "hello: world"'

    def test_multiline_content_yaml(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        multiline = "line 1\nline 2\nline 3"
        wf = Workflow(
            name="Multi",
            description="Multiline step content",
            steps=[_make_step(1, content=multiline, intent="run multiple lines")],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = yaml.safe_load(yaml_gen.generate(wf))
        assert parsed["steps"][0]["content"] == multiline

    def test_multiline_content_json(self, json_gen: JSONPlaybookGenerator) -> None:
        multiline = "line 1\nline 2\nline 3"
        wf = Workflow(
            name="Multi",
            description="Multiline step content",
            steps=[_make_step(1, content=multiline, intent="run multiple lines")],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = json.loads(json_gen.generate(wf))
        assert parsed["steps"][0]["content"] == multiline

    @pytest.mark.parametrize("confidence", list(ConfidenceLevel))
    def test_all_confidence_levels_yaml(self, yaml_gen: YAMLPlaybookGenerator, confidence: ConfidenceLevel) -> None:
        wf = Workflow(
            name="Conf Test",
            description="Testing confidence levels",
            steps=[],
            confidence=confidence,
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = yaml.safe_load(yaml_gen.generate(wf))
        assert parsed["confidence"] == confidence.value

    @pytest.mark.parametrize("status", list(WorkflowStatus))
    def test_all_statuses_json(self, json_gen: JSONPlaybookGenerator, status: WorkflowStatus) -> None:
        wf = Workflow(
            name="Status Test",
            description="Testing all statuses",
            steps=[],
            status=status,
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = json.loads(json_gen.generate(wf))
        assert parsed["status"] == status.value

    @pytest.mark.parametrize("activity_type", [
        ActivityType.TERMINAL_COMMAND,
        ActivityType.GIT_COMMIT,
        ActivityType.AI_CHAT,
        ActivityType.LOG_ENTRY,
        ActivityType.SCRIPT_EXECUTION,
    ])
    def test_activity_type_round_trips_json(self, json_gen: JSONPlaybookGenerator, activity_type: ActivityType) -> None:
        wf = Workflow(
            name="Act Type",
            description="Testing activity types",
            steps=[_make_step(1, activity_type=activity_type)],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = json.loads(json_gen.generate(wf))
        assert parsed["steps"][0]["activity_type"] == activity_type.value

    def test_step_none_duration_and_exit_code_yaml(self, yaml_gen: YAMLPlaybookGenerator) -> None:
        wf = Workflow(
            name="No Opts",
            description="Step with no optional fields",
            steps=[_make_step(1, duration_ms=None, exit_code=None)],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = yaml.safe_load(yaml_gen.generate(wf))
        step = parsed["steps"][0]
        assert step["duration_ms"] is None
        assert step["exit_code"] is None

    def test_step_none_duration_and_exit_code_json(self, json_gen: JSONPlaybookGenerator) -> None:
        wf = Workflow(
            name="No Opts",
            description="Step with no optional fields",
            steps=[_make_step(1, duration_ms=None, exit_code=None)],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        parsed = json.loads(json_gen.generate(wf))
        step = parsed["steps"][0]
        assert step["duration_ms"] is None
        assert step["exit_code"] is None

    def test_unicode_content_preserved_json(self, json_gen: JSONPlaybookGenerator) -> None:
        wf = Workflow(
            name="Unicode 日本語",
            description="Workflow with unicode: café, naïve, 中文",
            steps=[_make_step(1, content="echo 'héllo'", intent="unicode step")],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        result = json_gen.generate(wf)
        parsed = json.loads(result)
        assert "日本語" in parsed["name"]
        assert "café" in parsed["description"]
        # ensure_ascii=False: unicode should not be escaped
        assert "\\u" not in result or "日本語" in result


# ---------------------------------------------------------------------------
# TestWorkflowToDict — serialization helper
# ---------------------------------------------------------------------------


class TestWorkflowToDict:
    def test_id_is_string(self, rich_workflow: Workflow) -> None:
        d = workflow_to_dict(rich_workflow)
        assert isinstance(d["id"], str)
        UUID(d["id"])  # must be valid UUID string

    def test_steps_sorted_by_sequence(self) -> None:
        wf = Workflow(
            name="Sort",
            description="Test",
            steps=[_make_step(2), _make_step(1), _make_step(3)],
            created_at=_FIXED_TS,
            updated_at=_FIXED_TS,
        )
        d = workflow_to_dict(wf)
        assert [s["sequence"] for s in d["steps"]] == [1, 2, 3]

    def test_enums_are_strings(self, rich_workflow: Workflow) -> None:
        d = workflow_to_dict(rich_workflow)
        assert d["status"] == "validated"
        assert d["confidence"] == "high"
        assert d["steps"][0]["activity_type"] == "terminal_command"

    def test_datetimes_are_iso_strings(self, rich_workflow: Workflow) -> None:
        d = workflow_to_dict(rich_workflow)
        assert isinstance(d["created_at"], str)
        assert isinstance(d["updated_at"], str)
        # Must be parseable as ISO datetime
        datetime.fromisoformat(d["created_at"])

    def test_source_activities_are_strings(self, rich_workflow: Workflow) -> None:
        d = workflow_to_dict(rich_workflow)
        for act_id in d["source_activities"]:
            assert isinstance(act_id, str)
            UUID(act_id)
