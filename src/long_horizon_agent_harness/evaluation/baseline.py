"""Iterative conversation control for a fresh, single-submission evaluation."""

from pydantic import JsonValue

from ..engine import (
    POLICY,
    REVIEW_INSTRUCTION,
    REVIEW_POLICIES,
    SINGLE_CALL_POLICY,
    WINDOW,
    ContextFull,
    Engine,
)
from ..providers import Message, ProviderRequest
from ..repository import Conflict
from ..state import Run, canonical
from ..workspace import ToolFailure


class NaiveLoop(Engine):
    """Share admission, validation and dispatch. Coordinate through chat history."""

    def resume(self) -> Run:
        raise Conflict("Baseline trials start from a fresh workspace")

    def _context(
        self, repair: str
    ) -> tuple[ProviderRequest, int, dict[str, JsonValue]]:
        run = self.repo.run()
        now = self.now()
        deadline = min(run.budget.deadline_us, now + self.config.timeout_s * 1_000_000)
        policy = self._submission_policy(run)
        submission = self._submission_context(policy)
        review = policy in REVIEW_POLICIES and not submission["missing_deliverables"]
        prefix = (
            Message(
                role="system",
                content=SINGLE_CALL_POLICY
                if policy in REVIEW_POLICIES
                else policy or POLICY,
            ),
            Message(
                role="user",
                content=canonical(
                    {
                        **submission,
                        "goal": run.goal,
                        "deliverables": self._target(self._active()).model_dump(
                            mode="json"
                        ),
                        "artifact_digests": {
                            a.path: a.digest for a in self.repo.artifacts()
                        },
                        "remaining_steps": self.config.max_steps - run.budget.steps,
                        "remaining_tokens": self.config.max_tokens - run.budget.tokens,
                        "remaining_time_us": run.budget.deadline_us - now,
                        "correction": repair,
                    }
                ),
            ),
        )
        # Group each assistant proposal with its observations so FIFO eviction
        # never detaches a tool result from the proposal that produced it.
        turns: list[list[Message]] = []
        for attempt in self.repo.attempts():
            result = attempt.result or {}
            operation = self.repo.operation(attempt.operation_id)
            if operation.kind == "model":
                response = result.get("response")
                if isinstance(response, dict):
                    action = response.get("tool_calls") or response.get("content")
                    turns.append([Message(role="assistant", content=canonical(action))])
            elif turns:
                observation = canonical(result)
                turns[-1].append(
                    Message(
                        role="user",
                        content=canonical(
                            {
                                "untrusted_tool_result": observation[:1024],
                                "length": len(observation),
                                "truncated": len(observation) > 1024,
                                "tool": operation.name,
                                "attempt": attempt.id,
                                "status": attempt.status.value,
                            }
                        ),
                    )
                )
        # A repair follows the rejected assistant proposal in conversation order.
        correction = (
            (Message(role="user", content=repair),)
            if repair and policy in (SINGLE_CALL_POLICY, *REVIEW_POLICIES)
            else ()
        )
        tools = self.registry.definitions()
        while True:
            request = ProviderRequest(
                model=self.config.model,
                messages=prefix
                + tuple(m for turn in turns for m in turn)
                + (
                    (Message(role="user", content=REVIEW_INSTRUCTION),)
                    if review
                    else ()
                )
                + correction,
                submission_review=review,
                tools=tools,
                max_output_tokens=self.config.max_output_tokens,
                deadline_utc_us=deadline,
            )
            bound = (
                len(request.model_dump_json().encode())
                + 1024
                + request.max_output_tokens
            )
            if bound <= self.window:
                break
            if len(turns) <= 1:
                raise ContextFull(
                    "Task and latest exchange exceed baseline context window"
                )
            turns.pop(0)
        data = request.model_dump(mode="json")
        if self.registry.credentials.redact(data) != data:
            raise ToolFailure("Sensitive context")
        hold = (
            WINDOW + request.max_output_tokens
            if self.config.provider == "ollama"
            else bound
        )
        return (
            request,
            hold,
            {
                "window": self.window,
                "submission": True,
                "request_deadline": deadline,
                "history_turns": len(turns),
            },
        )
