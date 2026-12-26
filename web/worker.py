"""Runs one build for web.server: the prompt arrives on stdin, progress leaves on stdout.

Usage: python -m web.worker <project folder>
"""
import json
import pathlib
import sys
import traceback

# Keep stdout for progress events; the agent's own debug output goes to the log.
events = sys.stdout
sys.stdout = sys.stderr


def emit(**event):
    print(json.dumps(event), file=events, flush=True)


def explain(error: Exception) -> str:
    text = str(error)
    if "invalid_api_key" in text or "GROQ_API_KEY" in text or "api_key" in text:
        return "Groq didn't accept the API key. Check GROQ_API_KEY in the .env file."
    if "rate_limit_exceeded" in text:
        return "Groq's rate limit was reached and didn't clear in time. Wait a few minutes, or ask for something smaller."
    if "tool_use_failed" in text:
        return "The AI model kept making invalid tool calls. Try building again."
    if type(error).__name__ == "APIConnectionError":
        return "Couldn't reach Groq. Check your internet connection."
    return f"The build failed: {text[:300]}"


def progress(steps, index):
    if index < len(steps):
        emit(step=index + 1, total=len(steps), message=f"Writing {steps[index].filepath} ({index + 1} of {len(steps)})")


def build(project: pathlib.Path, prompt: str):
    from agent import tools
    tools.PROJECT_ROOT = project
    from agent.graph import agent

    steps = []
    for update in agent.stream({"user_prompt": prompt}, {"recursion_limit": 100}, stream_mode="updates"):
        if "planner" in update:
            emit(message="Working out the steps…")
        elif "architect" in update:
            steps = update["architect"]["task_plan"].implementation_steps
            progress(steps, 0)
        elif "coder" in update:
            progress(steps, update["coder"]["coder_state"].current_step_idx)

    if not any(p.is_file() for p in project.rglob("*")):
        raise RuntimeError("the AI model finished without writing any files. Try building again.")


def main():
    try:
        build(pathlib.Path(sys.argv[1]), sys.stdin.read())
    except Exception as error:
        traceback.print_exc()
        emit(status="error", message=explain(error))
        sys.exit(1)
    emit(status="done", message="Build finished.")


if __name__ == "__main__":
    main()
