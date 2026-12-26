# 🛠️ Code Builder

**Code Builder** is an AI-powered coding assistant built with [LangGraph](https://github.com/langchain-ai/langgraph).  
It works like a multi-agent development team that can take a natural language request and transform it into a complete, working project — file by file — using real developer workflows.

Use it from the terminal, or from a web page with a code editor and live preview:

<div style="text-align: center;">
    <img src="resources/web_editor.png" alt="Code Builder web page: file list, code editor, and a live preview of a generated tic-tac-toe game" width="90%"/>
</div>

---

## 🏗️ Architecture

- **Planner Agent** – Analyzes your request and generates a detailed project plan.
- **Architect Agent** – Breaks down the plan into specific engineering tasks with explicit context for each file.
- **Coder Agent** – Implements each task, writes directly into files, and uses available tools like a real developer.

<div style="text-align: center;">
    <img src="resources/code_builder_diagram.png" alt="Code Builder Architecture" width="90%"/>
</div>

---

## 🚀 Getting Started
### Prerequisites
- Make sure you have uv installed, follow the instructions [here](https://docs.astral.sh/uv/getting-started/installation/) to install it.
- Ensure that you have created a groq account and have your API key ready. Create an API key [here](https://console.groq.com/keys).

### ⚙️ **Installation and Startup**
- Create a virtual environment using: `uv venv`, then activate it:
  - macOS/Linux: `source .venv/bin/activate`
  - Windows (PowerShell): `.venv\Scripts\Activate.ps1`
- Install the dependencies using: `uv pip install -r pyproject.toml`
- Create a `.env` file and add the variables and their respective values mentioned in the `.sample_env` file

Now that we are done with all the set-up & installation steps we can start the application using the following command:
  ```bash
    python main.py
  ```
Enter your prompt when asked. The files are written to `generated_project/`; running it again reuses that folder, so copy out anything you want to keep.

### 🖥️ Web Page with Code Editor
To build, edit and preview apps in your browser instead, run:
  ```bash
    python -m web.server
  ```
Then open http://localhost:8765, describe an app and click **Build**. The status bar at the bottom shows progress, and **Stop** ends a build early, keeping the files written so far. Press `Ctrl+C` in the terminal to stop the server.

Files with unsaved changes are marked with a dot in the file list:

<div style="text-align: center;">
    <img src="resources/web_editor_unsaved.png" alt="Editing style.css, with the file marked as unsaved" width="90%"/>
</div>

- Each build gets its own folder in `projects/`, which is not committed to git.
- Save with `Ctrl+S`; the preview refreshes after each save.
- The preview runs HTML/CSS/JS apps. Python or React projects can be edited, but not run.
- Switch between earlier builds with the project menu at the top left.
- Ports 8765 (editor) and 8766 (preview) must both be free. To use others, change `EDITOR_PORT` and `PREVIEW_PORT` in `web/server.py`.
- If a build fails, its full log is in `projects/.logs/`.
- Run the tests with `python -m unittest discover tests`.

### 🧪 Example Prompts
- Create a to-do list application using html, css, and javascript.
- Create a simple calculator web application.
- Create a simple blog API in FastAPI with a SQLite database.

