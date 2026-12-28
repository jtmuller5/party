"""Screenshot reports from apps (reports.py): the token, the client -> project map, the chat."""
import base64
import os

from fastapi.testclient import TestClient

from conftest import wait_for

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
REPORTS = "reports-secret"


def mapped(env, client_name="gus"):
    party = env.project_dir / ".party"
    party.mkdir(exist_ok=True)
    (party / "project.yaml").write_text(f"name: Proj\nkind: app\nreport_client: {client_name}\n")


def app_client(env, owner):
    """The app's side: no owner token, only the reports token."""
    return TestClient(owner.app)


def test_a_report_starts_a_chat_in_the_mapped_project_with_the_screenshot(env, project):
    owner = env.client(reports_token=REPORTS)
    owner.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"})
    mapped(env)
    app = app_client(env, owner)
    body = {"client": "gus", "text": "The **Save** button overlaps the list",
            "screenshot": base64.b64encode(PNG).decode(), "context": {"version": "1.2.3", "screen": "Home"}}
    r = app.post("/reports", json=body, headers={"X-Report-Token": REPORTS})
    assert r.status_code == 201, r.text
    got = r.json()
    chat = wait_for(lambda: (lambda d: d if not d["chat"]["busy"] else None)(owner.get(f"/chats/{got['chat_id']}").json()))
    assert chat["chat"]["title"].startswith("Report: The **Save** button")
    shot = chat["messages"][0]["attachments"][0]
    assert shot["kind"] == "image" and shot["name"].startswith("gus-report-") and shot["name"].endswith(".png")
    prompt = env.runs()[-1]["prompt"]
    assert "A report from the gus app (version 1.2.3, screen Home)" in prompt
    assert "What Joe wrote: The **Save** button overlaps the list" in prompt
    assert "ship it right away" in prompt and "Don't wait for my approval" in prompt
    path = [l[2:] for l in prompt.splitlines() if l.startswith("- ")][0]
    assert open(path, "rb").read() == PNG and os.path.basename(path) == shot["name"]


def test_the_reports_token_is_needed_and_is_not_the_owners(env, project):
    owner = env.client(reports_token=REPORTS)
    mapped(env)
    app = app_client(env, owner)
    body = {"client": "gus", "text": "hi"}
    assert app.post("/reports", json=body).status_code == 401
    assert app.post("/reports", json=body, headers={"X-Report-Token": "wrong"}).status_code == 401
    assert app.post("/reports", json=body, headers={"X-Report-Token": "test-token"}).status_code == 401
    # The reports token opens nothing else.
    assert app.get("/projects", headers={"X-Report-Token": REPORTS}).status_code == 401
    assert app.get("/projects", headers={"Authorization": f"Bearer {REPORTS}"}).status_code == 401


def test_off_without_a_token_and_unknown_clients_and_bad_images_are_refused(env, project):
    off = env.client()
    assert TestClient(off.app).post("/reports", json={"client": "gus", "text": "x"},
                                    headers={"X-Report-Token": "anything"}).status_code == 404
    owner = env.client(reports_token=REPORTS)
    mapped(env)
    app = app_client(env, owner)
    h = {"X-Report-Token": REPORTS}
    r = app.post("/reports", json={"client": "muller", "text": "x"}, headers=h)
    assert r.status_code == 404 and "report_client: muller" in r.json()["detail"]
    assert app.post("/reports", json={"client": "gus", "screenshot": base64.b64encode(b"GIF89a...").decode()},
                    headers=h).status_code == 400
    assert app.post("/reports", json={"client": "gus"}, headers=h).status_code == 400


def test_only_the_owner_reads_the_reports_token(env, project):
    owner = env.client(reports_token=REPORTS)
    assert owner.get("/reports/config").json() == {"token": REPORTS}
    app = app_client(env, owner)
    assert app.get("/reports/config").status_code == 401
    assert app.get("/reports/config", headers={"X-Report-Token": REPORTS}).status_code == 401


def test_no_reports_token_means_reports_are_off(env, project):
    assert env.client().get("/reports/config").status_code == 404


def test_without_report_client_the_folder_name_is_the_client(env, project):
    owner = env.client(reports_token=REPORTS)
    owner.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"})
    app, head = app_client(env, owner), {"X-Report-Token": REPORTS}
    body = {"client": env.project_dir.name, "text": "Bigger title"}
    assert app.post("/reports", json=body, headers=head).status_code == 201
    mapped(env, "another-name")   # the setting wins over the folder
    assert app.post("/reports", json=body, headers=head).status_code == 404
