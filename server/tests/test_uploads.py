import os

from conftest import wait_for

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def idle(c, chat_id):
    return wait_for(lambda: (lambda d: d if not d["chat"]["busy"] else None)(c.get(f"/chats/{chat_id}").json()))


def up(c, name, data, mime="application/octet-stream"):
    r = c.post("/uploads", files={"file": (name, data, mime)})
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_then_send_with_a_message(client, env, project):
    shot = up(client, "Screenshot 1.png", PNG)
    assert shot["id"].startswith("u_") and shot == {**shot, "name": "Screenshot 1.png", "mime": "image/png",
                                                    "size": len(PNG), "kind": "image"}
    notes = up(client, "../../etc/notes.txt", b"hello")
    assert notes["name"] == "notes.txt" and notes["kind"] == "file"
    # A screenshot from the keyboard has no extension: the bytes say what it is.
    bare = up(client, "image", PNG)
    assert bare["name"] == "image.png" and bare["kind"] == "image"
    r = client.get(f"/uploads/{shot['id']}")
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"

    chat = client.post("/chats", json={"project_id": project["id"], "text": "what is this?",
                                       "attachments": [shot["id"], notes["id"]]}).json()
    got = idle(client, chat["id"])
    assert got["messages"][0]["attachments"] == [shot, notes]
    prompt = env.runs()[-1]["prompt"]
    assert prompt.startswith("what is this?\n\n[Sent with this message")
    paths = [l[2:] for l in prompt.splitlines() if l.startswith("- ")]
    assert [os.path.basename(p) for p in paths] == ["Screenshot 1.png", "notes.txt"]
    assert open(paths[0], "rb").read() == PNG and open(paths[1], "rb").read() == b"hello"

    # Pictures alone are a message; its words are the files' names in the title's place.
    m = client.post(f"/chats/{chat['id']}/messages", json={"attachments": [bare["id"]]})
    assert m.status_code == 202 and m.json()["text"] == "" and m.json()["attachments"] == [bare]
    idle(client, chat["id"])
    assert env.runs()[-1]["prompt"].startswith("\n\n[Sent with this message")
    assert client.post(f"/chats/{chat['id']}/messages", json={"text": " "}).status_code == 400

    # Another chat cannot take them, a made-up id is refused, and they go with the chat.
    other = client.post("/chats", json={"project_id": project["id"]}).json()
    for bad in ([shot["id"]], ["u_000000000000"], ["../x"]):
        assert client.post(f"/chats/{other['id']}/messages", json={"text": "x", "attachments": bad}).status_code == 400
    assert client.delete(f"/chats/{chat['id']}").status_code == 204
    assert client.get(f"/uploads/{shot['id']}").status_code == 404 and not os.path.exists(paths[0])


def test_upload_refusals(client):
    assert client.post("/uploads", json={"file": "x"}).status_code == 415
    assert client.post("/uploads", files={"file": ("a.txt", b"")}).status_code == 400
    assert client.post("/uploads", files={"other": ("a.txt", b"x")}).status_code == 422
    assert client.get("/uploads/nope").status_code == 404


def test_effort_is_passed_to_claude(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi", "effort": "high"}).json()
    assert chat["effort"] == "high"
    idle(client, chat["id"])
    argv = env.runs()[-1]["argv"]
    assert argv[argv.index("--effort") + 1] == "high"
    assert client.patch(f"/chats/{chat['id']}", json={"effort": ""}).json()["effort"] == ""
    client.post(f"/chats/{chat['id']}/messages", json={"text": "again"})
    idle(client, chat["id"])
    assert "--effort" not in env.runs()[-1]["argv"]
    assert client.patch(f"/chats/{chat['id']}", json={"effort": "ultra"}).status_code == 400
    assert client.post("/chats", json={"project_id": project["id"], "effort": "ultra"}).status_code == 400
