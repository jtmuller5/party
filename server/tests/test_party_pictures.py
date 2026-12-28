"""Pictures agents show in the feed (party_server/parties/pictures.py)."""
import io
import json
import os
import subprocess
import sys

from PIL import Image

from conftest import wait_for
from party_server.parties import prompts
from test_parties import plain, room  # noqa: F401 -- fixtures


def picture(path, size=(1600, 900), color="teal", **kw):
    Image.new("RGB", size, color).save(path, **kw)
    return str(path)


def test_shown_with_a_question(room, tmp_path):
    room.call("forum_post", kind="question", title="Which one?", body="A or B", to="user", options=["A", "B"],
              images=[picture(tmp_path / "a.png"), picture(tmp_path / "b.png")])
    [q] = room.c.get("/party-questions").json()
    assert [i["name"] for i in q["images"]] == ["a.png", "b.png"] and room.get()["questions"] == [q]
    assert room.c.get(f"/parties/{room.id}/images/{q['images'][1]['id']}").status_code == 200


def test_shown_with_a_post_and_a_comment(room, tmp_path):
    a, b = picture(tmp_path / "chart.png"), picture(tmp_path / "after.jpg", (600, 1200))
    room.call("forum_post", kind="progress", title="Look", body="Faster now", images=[a])
    [th] = room.get()["threads"]
    [one] = th["images"]
    assert (one["name"], one["w"], one["h"]) == ("chart.png", 1600, 900)
    os.remove(a)   # a worktree goes; the feed keeps its copy
    url = f"/parties/{room.id}/images/{one['id']}"
    full, small = room.c.get(url), room.c.get(url, params={"w": 400})
    assert full.headers["content-type"] == "image/png" and Image.open(io.BytesIO(full.content)).size == (1600, 900)
    assert small.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(small.content)).width == 480
    assert room.c.get(url, headers={"Authorization": ""}).status_code == 401
    # The feed has the newest ones, the thread each with what it was posted with.
    room.call("forum_comment", thread=th["id"], body="And after", images=[b])
    room.call("forum_comment", thread=th["id"], body="No picture")
    assert [i["name"] for i in room.get()["threads"][0]["images"]] == ["after.jpg"]
    got = room.thread(th["id"])
    assert [i["name"] for i in got["thread"]["images"]] == ["chart.png"]
    assert [[i["name"] for i in c["images"]] for c in got["comments"]] == [["after.jpg"], []]
    # Another agent is told where they are.
    read = room.call("forum_read", thread=th["id"])
    path = read.split("[image chart.png: ")[1].split("]")[0]
    assert os.path.isfile(path)
    room.c.delete(f"/parties/{room.id}")
    assert not os.path.exists(path) and room.c.get(url).status_code == 404


def test_what_is_not_shown(room, tmp_path):
    text = tmp_path / "secret.png"
    text.write_text("not a picture")
    good = picture(tmp_path / "a.png")
    for images, why in (([str(text)], "not a picture"), (["a.png"], "no file"), ([str(tmp_path / "gone.png")], "no file"),
                        ([good] * 7, "at most 6"), ("a.png", "a list"), ([picture(tmp_path / "a.bmp")], "BMP")):
        assert why in room.call("forum_post", code=409, kind="progress", title="Look", body="x", images=images)
    assert room.get()["threads"] == []
    for bad in ("..%2F..%2Fparty.db", "i_000000000000.png", "rounds"):
        assert room.c.get(f"/parties/{room.id}/images/{bad}").status_code == 404


def test_a_turned_photo_is_shown_upright(room, tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    p = picture(tmp_path / "photo.jpg", (800, 400), exif=exif)
    room.call("forum_post", kind="progress", title="Look", body="x", images=[p])
    [i] = room.get()["threads"][0]["images"]
    assert (i["w"], i["h"]) == (400, 800)
    assert Image.open(io.BytesIO(room.c.get(f"/parties/{room.id}/images/{i['id']}").content)).size == (400, 800)


def test_a_path_is_made_whole_in_the_agents_folder(tmp_path):
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import forum_mcp as f\n"
            "def no(req, timeout): print(req.data.decode()); raise OSError('x')\n"
            "f.urllib.request.urlopen = no; f.call('forum_post', {'images': ['shots/a.png', '/x/b.png']})")
    out = subprocess.run([sys.executable, "-c", code, str(prompts.TOOL.parent)], cwd=tmp_path, capture_output=True, text=True,
                         env={**os.environ, "PARTY_AGENT_URL": "http://127.0.0.1:1"})
    assert json.loads(out.stdout)["images"] == [str(tmp_path / "shots/a.png"), "/x/b.png"], out.stderr


def test_agents_are_told_to_show_things(room):
    for p in (prompts.COORDINATOR, prompts.MEMBER):
        assert "{show}" in p
    assert wait_for(lambda: room.runs("SHOW AND TELL"))
