"""Run with: python -m unittest discover tests"""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.testclient import TestClient

from web import server

EDITOR = f"http://localhost:{server.EDITOR_PORT}"
ORIGIN = {"Origin": EDITOR}


class WebTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.projects = self.base / "projects"
        self.demo = self.projects / "demo"
        self.demo.mkdir(parents=True)
        (self.demo / "index.html").write_bytes(b"<h1>Hi</h1>\n")
        (self.base / "secret.txt").write_text("secret")
        for name, value in [("PROJECTS", self.projects), ("LOGS", self.projects / ".logs"), ("current_build", None)]:
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(server.app, base_url=EDITOR)

    def put(self, path="index.html", content="new", headers=ORIGIN):
        return self.client.put("/api/projects/demo/file", params={"path": path}, json={"content": content}, headers=headers)

    # Files

    def test_lists_reads_and_saves(self):
        self.assertEqual(self.client.get("/api/projects").json(), ["demo"])
        project = self.client.get("/api/projects/demo").json()
        self.assertEqual(project["files"], ["index.html"])
        self.assertEqual(project["preview"], "http://demo.localhost:8766/index.html")
        self.assertEqual(self.put(content="héllo\n").status_code, 200)
        self.assertEqual((self.demo / "index.html").read_bytes(), "héllo\n".encode())
        self.assertEqual([p.name for p in self.demo.iterdir()], ["index.html"])

    def test_keeps_windows_line_endings(self):
        (self.demo / "index.html").write_bytes(b"a\r\nb\r\n")
        self.put(content="a\nc\n")
        self.assertEqual((self.demo / "index.html").read_bytes(), b"a\r\nc\r\n")

    def test_blocks_paths_outside_the_project(self):
        absolute = str(self.base / "secret.txt")
        for path in ["../../secret.txt", "..\\..\\secret.txt", absolute, absolute.replace("\\", "/"),
                     "/index.html", "index.html:stream", "index.html.", "a/../index.html", "", "\0"]:
            with self.subTest(path=path):
                got = self.client.get("/api/projects/demo/file", params={"path": path})
                self.assertEqual(got.status_code, 400)
                self.assertEqual(self.put(path).status_code, 400)
        self.assertEqual((self.base / "secret.txt").read_text(), "secret")

    def test_blocks_bad_project_names(self):
        for name in ["..", "%2e%2e", ".logs", "nul", "Demo", "missing"]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(f"/api/projects/{name}/file?path=secret.txt").status_code, 404)

    def test_binary_file_is_not_opened(self):
        (self.demo / "a.png").write_bytes(b"\x89PNG\xff")
        self.assertEqual(self.client.get("/api/projects/demo/file?path=a.png").status_code, 415)

    # Who may use the API

    def test_rejects_changes_from_other_pages(self):
        for headers in [{}, {"Origin": "http://evil.example"}, {"Origin": "http://demo.localhost:8766"}, {"Origin": "null"}]:
            with self.subTest(headers=headers):
                self.assertEqual(self.put(headers=headers).status_code, 403)
                self.assertEqual(self.client.post("/api/build", json={"prompt": "x"}, headers=headers).status_code, 403)
        self.assertEqual((self.demo / "index.html").read_bytes(), b"<h1>Hi</h1>\n")

    def test_rejects_unknown_hosts(self):
        self.assertEqual(self.client.get("/api/projects", headers={"Host": "evil.example:8765"}).status_code, 403)

    # Preview

    def test_preview_serves_only_the_project(self):
        preview = TestClient(server.app, base_url="http://demo.localhost:8766")
        page = preview.get("/")
        self.assertEqual((page.status_code, page.text), (200, "<h1>Hi</h1>\n"))
        self.assertNotEqual(preview.get("/%2e%2e/%2e%2e/secret.txt").status_code, 200)
        self.assertEqual(preview.get("/api/projects").status_code, 404)
        self.assertEqual(preview.get("/", headers={"Host": "evil.example"}).status_code, 403)

    # Builds

    def start(self, worker, prompt="Create a simple snake game"):
        script = self.base / "worker.py"
        script.write_text("import sys, json, time, pathlib\nfolder = pathlib.Path(sys.argv[1])\n" + worker)
        with patch.object(server, "WORKER_CMD", [sys.executable, str(script)]):
            response = self.client.post("/api/build", json={"prompt": prompt}, headers=ORIGIN)
        if response.status_code == 200:
            self.addCleanup(server.current_build.stop)
        return response

    def wait(self):
        server.current_build.thread.join(20)
        return self.client.get("/api/build").json()

    def test_build_reports_progress_and_result(self):
        self.start("(folder / 'prompt.txt').write_text(sys.stdin.read())\n"
                   "print('noise')\n"
                   "print(json.dumps({'step': 2, 'total': 3}))\n"
                   "print(json.dumps({'status': 'done', 'message': 'Build finished.'}))\n")
        state = self.wait()
        self.assertEqual((state["status"], state["project"], state["total"]), ("done", "snake-game", 3))
        self.assertEqual((self.projects / "snake-game" / "prompt.txt").read_text(), "Create a simple snake game")

    def test_crashed_build_is_an_error(self):
        self.start("sys.exit(3)")
        self.assertEqual(self.wait()["status"], "error")

    def test_stop_ends_the_worker_and_blocks_a_second_build(self):
        self.start("while True:\n    (folder / 'tick').write_text(str(time.time()))\n    time.sleep(0.05)\n")
        tick = self.projects / "snake-game" / "tick"
        deadline = time.time() + 20
        while not tick.exists() and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.start("").status_code, 409)
        save = self.client.put("/api/projects/snake-game/file?path=tick", json={"content": "x"}, headers=ORIGIN)
        self.assertEqual(save.status_code, 409)
        self.client.post("/api/build/stop", headers=ORIGIN)
        self.assertEqual(self.wait()["status"], "stopped")
        last = tick.read_text()
        time.sleep(0.4)
        self.assertEqual(tick.read_text(), last)

    def test_same_prompt_gets_its_own_folder(self):
        self.assertEqual([server.new_project("Snake game"), server.new_project("Snake game")], ["snake-game", "snake-game-2"])
        self.assertEqual(server.new_project("Create a web page"), "project")

    def test_empty_prompt_is_refused(self):
        self.assertEqual(self.client.post("/api/build", json={"prompt": "  "}, headers=ORIGIN).status_code, 400)


if __name__ == "__main__":
    unittest.main()
