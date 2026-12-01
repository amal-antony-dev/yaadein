"""The build's steps, one module per step as each slice of M3a lands (docs/proposals/m3a-builder.md §6).
A step not built yet stops the build with a clear reason instead of pretending."""

from yaadein.builder.orchestrator import BuildFailed, StepContext, StepHandler
from yaadein.builder.state import STEPS


def _not_built(step: str) -> StepHandler:
    async def handler(ctx: StepContext) -> None:
        raise BuildFailed(f"the {step} step isn't built yet")
    return handler


STEP_HANDLERS: dict[str, StepHandler] = {step: _not_built(step) for step in STEPS}


def _register() -> None:
    from yaadein.builder import author, design, letter, match, package, script, verify
    STEP_HANDLERS["design"] = design.step
    STEP_HANDLERS["match"] = match.step
    STEP_HANDLERS["build_components"] = author.build_components
    STEP_HANDLERS["script"] = script.step
    STEP_HANDLERS["texts"] = letter.step
    STEP_HANDLERS["verify"] = verify.step
    STEP_HANDLERS["package"] = package.step


_register()
