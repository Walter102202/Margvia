"""Outer ADK App/Runner for native bounded decision workflows."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from google.adk.agents.invocation_context import new_invocation_context_id
from google.adk.apps import App, ResumabilityConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .decision import DecisionExecution, build_decision_workflow
from .models import WorkflowOutcome

if TYPE_CHECKING:
    from ..context import RunContext
    from ..recorder import RunRecorder
    from ..runner import BoundedRunEngine, TriggerPayload

APP_NAME = "margvia_decision_workflow"
USER_ID = "agent"


class DecisionWorkflowRuntime:
    """Execute one graph invocation while the coordinator owns run lifecycle."""

    def __init__(
        self,
        engine: BoundedRunEngine,
        session_service: InMemorySessionService | None = None,
    ) -> None:
        self._engine = engine
        self._sessions = session_service or InMemorySessionService()

    async def execute(
        self,
        trigger: TriggerPayload,
        recorder: RunRecorder,
        loaded: list[RunContext],
    ) -> WorkflowOutcome:
        session = await self._sessions.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=recorder.workflow_run_id
        )
        if session is None:
            await self._sessions.create_session(
                app_name=APP_NAME,
                user_id=USER_ID,
                session_id=recorder.workflow_run_id,
            )
        execution = DecisionExecution(self._engine, trigger, recorder, loaded)
        workflow = build_decision_workflow(execution.handlers())
        app = App(
            name=APP_NAME,
            root_agent=workflow,
            resumability_config=ResumabilityConfig(is_resumable=True),
        )
        runner = Runner(app=app, session_service=self._sessions)
        final_output: Any = None
        invocation_id = new_invocation_context_id()
        await recorder.record_adk_invocation(invocation_id)
        async for event in runner.run_async(
            user_id=USER_ID,
            session_id=recorder.workflow_run_id,
            invocation_id=invocation_id,
            new_message=types.Content(
                role="user",
                parts=[types.Part.from_text(text="Run the bounded Margvia decision.")],
            ),
        ):
            recorder.summary.adk_invocation_id = (
                event.invocation_id or recorder.summary.adk_invocation_id
            )
            if event.output is not None:
                final_output = event.output
        if final_output is None:
            raise RuntimeError("native decision workflow completed without an output")
        return WorkflowOutcome.model_validate(final_output)
