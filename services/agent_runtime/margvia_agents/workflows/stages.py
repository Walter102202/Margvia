"""Recorded model-stage adapter used by native ADK workflow nodes."""

from pydantic import BaseModel

from ..graph import StageInvoker, StageSpec
from ..recorder import RunRecorder


class RecordedStageAdapter:
    """Preserve schema repair and billing audit inside a workflow node."""

    def __init__(self, invoker: StageInvoker) -> None:
        self._invoker = invoker

    async def invoke(
        self,
        spec: StageSpec,
        context: dict,
        recorder: RunRecorder,
    ) -> BaseModel:
        session_id = await self._invoker.ensure_session(recorder.workflow_run_id)
        return await self._invoker.invoke(spec, session_id, context, recorder)
