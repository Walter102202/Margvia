"""Native ADK wrapper for bounded objective compilation."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from google.adk.agents.invocation_context import new_invocation_context_id
from google.adk.apps import App, ResumabilityConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow import FunctionNode, Workflow
from google.genai import types

if TYPE_CHECKING:
    from ..runner import BoundedRunEngine

APP_NAME = "margvia_goal_compilation_workflow"
USER_ID = "agent"


class GoalCompilationWorkflowRuntime:
    """Execute objective compilation as a native bounded root workflow."""

    def __init__(self, engine: BoundedRunEngine) -> None:
        self._engine = engine
        self._sessions = InMemorySessionService()

    async def execute(
        self,
        source_text: str,
        store_id: str,
        *,
        guided: bool,
        messages: list[Any] | None,
        draft: dict[str, Any] | None,
        edited_fields: list[str] | None,
    ) -> dict[str, Any]:
        workflow_run_id = self._engine.new_run_id()

        async def compile_goal(node_input: Any) -> dict[str, Any]:
            del node_input
            return await self._engine._compile_goal_legacy(
                source_text,
                store_id,
                guided=guided,
                messages=messages,
                draft=draft,
                edited_fields=edited_fields,
                workflow_run_id=workflow_run_id,
            )

        workflow = Workflow(
            name="MargviaGoalCompilationWorkflow",
            max_concurrency=1,
            edges=[
                (
                    "START",
                    FunctionNode(
                        func=compile_goal,
                        name="ObjectiveCompilation",
                        rerun_on_resume=True,
                    ),
                )
            ],
        )
        if await self._sessions.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=workflow_run_id
        ) is None:
            await self._sessions.create_session(
                app_name=APP_NAME, user_id=USER_ID, session_id=workflow_run_id
            )
        runner = Runner(
            app=App(
                name=APP_NAME,
                root_agent=workflow,
                resumability_config=ResumabilityConfig(is_resumable=True),
            ),
            session_service=self._sessions,
        )
        output: Any = None
        invocation_id = new_invocation_context_id()
        try:
            async for event in runner.run_async(
                user_id=USER_ID,
                session_id=workflow_run_id,
                invocation_id=invocation_id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part.from_text(text="Compile the bounded Margvia goal.")],
                ),
            ):
                invocation_id = event.invocation_id or invocation_id
                if event.output is not None:
                    output = event.output
        finally:
            await self._engine._store.patch(
                "agent_runs", workflow_run_id, {"adk_invocation_id": invocation_id}
            )
        if not isinstance(output, dict):
            raise RuntimeError("goal compilation workflow completed without an output")
        return output


class DirectiveCompilationWorkflowRuntime:
    """Execute durable merchant-instruction compilation under an ADK root."""

    def __init__(self, processor: Any) -> None:
        self._processor = processor
        self._sessions = InMemorySessionService()

    async def execute(
        self, instruction_id: str, expected_version: int, attempt: int
    ) -> Any:
        workflow_run_id = self._processor._engine.new_run_id()

        async def compile_directive(node_input: Any) -> dict[str, Any]:
            del node_input
            result = await self._processor._compile_legacy(
                instruction_id,
                expected_version,
                attempt,
                workflow_run_id=workflow_run_id,
            )
            return {"instruction": result.instruction, "duplicate": result.duplicate}

        workflow = Workflow(
            name="MargviaDirectiveCompilationWorkflow",
            max_concurrency=1,
            edges=[
                (
                    "START",
                    FunctionNode(
                        func=compile_directive,
                        name="DirectiveCompilation",
                        rerun_on_resume=True,
                    ),
                )
            ],
        )
        if await self._sessions.get_session(
            app_name="margvia_directive_compilation_workflow",
            user_id=USER_ID,
            session_id=workflow_run_id,
        ) is None:
            await self._sessions.create_session(
                app_name="margvia_directive_compilation_workflow",
                user_id=USER_ID,
                session_id=workflow_run_id,
            )
        runner = Runner(
            app=App(
                name="margvia_directive_compilation_workflow",
                root_agent=workflow,
                resumability_config=ResumabilityConfig(is_resumable=True),
            ),
            session_service=self._sessions,
        )
        output: Any = None
        invocation_id = new_invocation_context_id()
        try:
            async for event in runner.run_async(
                user_id=USER_ID,
                session_id=workflow_run_id,
                invocation_id=invocation_id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part.from_text(text="Compile the merchant directive.")],
                ),
            ):
                invocation_id = event.invocation_id or invocation_id
                if event.output is not None:
                    output = event.output
        finally:
            run_doc = await self._processor._store.get("agent_runs", workflow_run_id)
            if run_doc is not None:
                await self._processor._store.patch(
                    "agent_runs",
                    workflow_run_id,
                    {"adk_invocation_id": invocation_id},
                )
        if not isinstance(output, dict):
            raise RuntimeError("directive compilation workflow completed without an output")
        actual_run_id = output["instruction"].get("compile_workflow_run_id")
        if (
            invocation_id
            and not output["duplicate"]
            and actual_run_id == workflow_run_id
        ):
            run_doc = await self._processor._store.get("agent_runs", actual_run_id)
            if run_doc is not None:
                await self._processor._store.patch(
                    "agent_runs", actual_run_id, {"adk_invocation_id": invocation_id}
                )
        from ..interventions import InstructionProcessingResult

        return InstructionProcessingResult(
            instruction=output["instruction"], duplicate=bool(output["duplicate"])
        )
