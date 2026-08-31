"""Native one-stage workflow for the isolated daily Morning Brief."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from google.adk.agents.invocation_context import new_invocation_context_id
from google.adk.apps import App, ResumabilityConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow import FunctionNode, Workflow
from google.genai import types

from ..agents import morning_brief
from ..agents.schemas import MorningBrief
from .stages import RecordedStageAdapter

if TYPE_CHECKING:
    from ..recorder import RunRecorder
    from ..runner import BoundedRunEngine

APP_NAME = "margvia_morning_brief_workflow"
USER_ID = "agent"


class MorningBriefWorkflowRuntime:
    """Run merchant-facing prose separately from the day's decision graph."""

    def __init__(self, engine: BoundedRunEngine) -> None:
        self._sessions = InMemorySessionService()
        self._stages = RecordedStageAdapter(engine.stage_invoker)

    async def execute(
        self, context: dict[str, Any], recorder: RunRecorder
    ) -> tuple[MorningBrief, str | None]:
        async def write_brief(node_input: Any) -> dict[str, Any]:
            del node_input
            output = await self._stages.invoke(
                morning_brief.spec(context), context, recorder
            )
            assert isinstance(output, MorningBrief)
            return output.model_dump(mode="json")

        workflow = Workflow(
            name="MargviaMorningBriefWorkflow",
            max_concurrency=1,
            edges=[
                (
                    "START",
                    FunctionNode(
                        func=write_brief,
                        name="MorningBriefWriter",
                        rerun_on_resume=True,
                    ),
                )
            ],
        )
        if await self._sessions.get_session(
            app_name=APP_NAME,
            user_id=USER_ID,
            session_id=recorder.workflow_run_id,
        ) is None:
            await self._sessions.create_session(
                app_name=APP_NAME,
                user_id=USER_ID,
                session_id=recorder.workflow_run_id,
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
                session_id=recorder.workflow_run_id,
                invocation_id=invocation_id,
                new_message=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text="Write the bounded Margvia Morning Brief."
                        )
                    ],
                ),
            ):
                invocation_id = event.invocation_id or invocation_id
                if event.output is not None:
                    output = event.output
            if output is None:
                raise RuntimeError("Morning Brief workflow completed without an output")
        except Exception as exc:
            # The exception object belongs to this invocation, unlike mutable
            # runtime state shared by concurrent daily reviews.
            exc.adk_invocation_id = invocation_id  # type: ignore[attr-defined]
            raise
        return MorningBrief.model_validate(output), invocation_id
