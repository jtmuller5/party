from party_server import icons

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def put(root, rel, data=PNG):
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return rel


def test_scan_finds_the_best_icon_first(tmp_path):
    put(tmp_path, "public/favicon.png")
    put(tmp_path, "public/favicon.ico")                    # the phone cannot draw it
    put(tmp_path, "app/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png")
    put(tmp_path, "app/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_foreground.png")
    put(tmp_path, "app/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-1024x1024@1x.png")
    put(tmp_path, "node_modules/thing/icon.png")
    put(tmp_path, "a/b/c/icon.png")                        # too deep
    put(tmp_path, "icon.png")
    assert icons.scan(str(tmp_path)) == [
        "app/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-1024x1024@1x.png",
        "app/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",
        "icon.png",
        "public/favicon.png",
    ]
    assert icons.scan(str(tmp_path / "nowhere")) == []


def test_a_project_shows_its_icon_and_takes_a_choice(client, env, project):
    assert project["icon"] is None and project["icon_path"] == ""
    assert client.get(f"/projects/{project['id']}/icon").status_code == 404
    assert client.get(f"/projects/{project['id']}/icons").json() == {"icons": [], "icon_path": "", "shown": None}

    put(env.project_dir, "icon.png")
    big = put(env.project_dir, "sub/public/apple-touch-icon.png", PNG + b"big")
    got = client.get(f"/projects/{project['id']}/icons").json()     # looks again
    assert [i["path"] for i in got["icons"]] == [big, "icon.png"] and got["shown"] == big
    p = client.get("/projects").json()[0]
    assert p["icon"]
    r = client.get(f"/projects/{project['id']}/icon")
    assert r.status_code == 200 and r.content == PNG + b"big" and r.headers["content-type"] == "image/png"

    # The user's choice: another one, the letter tile, back to the best.
    p2 = client.patch(f"/projects/{project['id']}", json={"icon_path": "icon.png"}).json()
    assert p2["icon_path"] == "icon.png" and p2["icon"] and p2["icon"] != p["icon"]
    assert client.get(f"/projects/{project['id']}/icon").content == PNG
    assert client.get(f"/projects/{project['id']}/icon", params={"path": big}).content == PNG + b"big"
    assert client.patch(f"/projects/{project['id']}", json={"icon_path": "none"}).json()["icon"] is None
    assert client.get(f"/projects/{project['id']}/icon").status_code == 404
    assert client.patch(f"/projects/{project['id']}", json={"icon_path": ""}).json()["icon"] == p["icon"]

    # Only what the scan found, never a path the caller made up.
    for bad in ("../secret.png", "/etc/passwd", "sub/other.png"):
        assert client.patch(f"/projects/{project['id']}", json={"icon_path": bad}).status_code == 400
        assert client.get(f"/projects/{project['id']}/icon", params={"path": bad}).status_code == 404
    assert client.get("/projects/p_nope/icon").status_code == 404

    # A chosen file that goes away falls back to the best one found.
    client.patch(f"/projects/{project['id']}", json={"icon_path": "icon.png"})
    (env.project_dir / "icon.png").unlink()
    assert client.get(f"/projects/{project['id']}/icon").content == PNG + b"big"


def test_the_flutter_template_icon_is_not_an_icon(tmp_path, monkeypatch):
    import hashlib
    template = b"\x89PNG" + b"f" * 100
    monkeypatch.setitem(icons.TEMPLATE, len(template), hashlib.sha256(template).hexdigest())
    put(tmp_path, "ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-1024x1024@1x.png", template)
    put(tmp_path, "web/favicon.png", b"\x89PNG" + b"g" * 100)       # the same size, not the same file
    assert icons.scan(str(tmp_path)) == ["web/favicon.png"]


def test_a_large_icon_comes_small_when_asked(client, env, project):
    import io

    from PIL import Image
    url = f"/projects/{project['id']}/icon"
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), "teal").save(buf, "PNG")
    put(env.project_dir, "icon.png", buf.getvalue())
    client.get(f"/projects/{project['id']}/icons")     # looks again
    r = client.get(url, params={"size": 144})
    assert r.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(r.content)).size == (144, 144)
    assert client.get(url).content == buf.getvalue()
    assert client.get(url, params={"size": 1024}).content == buf.getvalue()     # small enough as it is
    assert client.get(url, params={"size": 9999}).status_code == 422
    put(env.project_dir, "icon.png")                   # not a picture: sent as it is
    assert client.get(url, params={"size": 144}).content == PNG
