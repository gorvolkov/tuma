"""End-to-end smoke test for Tuma using a temporary server and database."""

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import websockets


ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = 5


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def api(base_url, method, path, body=None, token=None):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        base_url + path, data=data, headers=headers, method=method
    )
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            status = response.status
            raw = response.read()
    except HTTPError as exc:
        status = exc.code
        raw = exc.read()
    payload = json.loads(raw) if raw else None
    return status, payload


def expect(response, status=200):
    actual, payload = response
    require(actual == status, f"Expected HTTP {status}, got {actual}: {payload}")
    return payload


def read_log(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def wait_for_server(process, base_url, log_path):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Server exited with code {process.returncode}:\n{read_log(log_path)}"
            )
        try:
            with urlopen(base_url + "/healthz", timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.1)
    raise RuntimeError(f"Server did not start:\n{read_log(log_path)}")


async def receive(ws, predicate):
    async def loop():
        while True:
            message = json.loads(await ws.recv())
            if predicate(message):
                return message

    return await asyncio.wait_for(loop(), timeout=TIMEOUT)


async def receive_type(ws, message_type, target=None):
    return await receive(
        ws,
        lambda message: message.get("type") == message_type
        and (target is None or message.get("target") == target),
    )


async def receive_online(ws, target, users):
    return await receive(
        ws,
        lambda message: message.get("type") == "online"
        and message.get("target") == target
        and set(message.get("users", [])) == set(users)
        and len(message.get("users", [])) == len(users),
    )


async def open_ws(base_url, token):
    ws_url = base_url.replace("http://", "ws://", 1) + "/ws?token=" + quote(
        token, safe=""
    )
    ws = await websockets.connect(
        ws_url, open_timeout=TIMEOUT, close_timeout=2
    )
    hello = await receive_type(ws, "hello")
    return ws, hello


async def run_checks(base_url, database_path):
    with urlopen(base_url + "/", timeout=TIMEOUT) as response:
        html = response.read().decode("utf-8")
        require(response.status == 200 and "<html" in html.lower(), "Index is unavailable")

    alice = expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {"login": "smoke_alice", "password": "secret1"},
        )
    )
    require(alice["user"]["id"] == 1, "First user must be the admin")
    require(
        alice["user"]["login"] == "smoke_alice" and "display_name" not in alice["user"],
        "User DTO must contain login only",
    )
    alice_token = alice["access_token"]

    admin_delete = expect(
        api(
            base_url,
            "DELETE",
            "/auth/account",
            {"password": "secret1"},
            token=alice_token,
        ),
        403,
    )
    require(
        "суперпользователя" in admin_delete["detail"],
        "Admin deletion must have a clear forbidden error",
    )
    expect(api(base_url, "GET", "/auth/me", token=alice_token))

    expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {"login": "smoke_bob", "password": "secret2"},
        ),
        400,
    )

    invite = expect(api(base_url, "POST", "/invites", {}, token=alice_token))
    require(invite["url"] == f"/?invite={invite['code']}", "Wrong invite URL")
    active_invites = expect(api(base_url, "GET", "/invites", token=alice_token))
    require(
        any(
            item["code"] == invite["code"] and item["status"] == "active"
            for item in active_invites
        ),
        "New invite is not active",
    )

    bob = expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {
                "login": "smoke_bob",
                "password": "secret2",
                "invite_code": invite["code"],
            },
        )
    )
    alice_id = alice["user"]["id"]
    bob_id = bob["user"]["id"]
    bob_token = bob["access_token"]
    require(bob_id != 1, "Only the first user can be admin")

    expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {
                "login": "smoke_charlie",
                "password": "secret3",
                "invite_code": invite["code"],
            },
        ),
        400,
    )
    expect(api(base_url, "GET", "/invites", token=bob_token), 403)
    used_invites = expect(api(base_url, "GET", "/invites", token=alice_token))
    used_invite = next(item for item in used_invites if item["code"] == invite["code"])
    require(
        used_invite["status"] == "used" and used_invite["used_by"] == bob_id,
        "Invite was not marked as used",
    )
    expect(api(base_url, "DELETE", f"/invites/{invite['id']}", token=alice_token), 409)

    revoked = expect(api(base_url, "POST", "/invites", {}, token=alice_token))
    expect(api(base_url, "DELETE", f"/invites/{revoked['id']}", token=alice_token), 204)
    expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {
                "login": "smoke_charlie",
                "password": "secret3",
                "invite_code": revoked["code"],
            },
        ),
        400,
    )

    third_invite = expect(api(base_url, "POST", "/invites", {}, token=alice_token))
    charlie = expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {
                "login": "smoke_charlie",
                "password": "secret3",
                "invite_code": third_invite["code"],
            },
        )
    )
    require(charlie["user"]["id"] == 3, "Unexpected third user id")
    limit_invite = expect(api(base_url, "POST", "/invites", {}, token=alice_token))
    expect(
        api(
            base_url,
            "POST",
            "/auth/register",
            {
                "login": "smoke_dave",
                "password": "secret4",
                "invite_code": limit_invite["code"],
            },
        ),
        403,
    )

    login = expect(
        api(
            base_url,
            "POST",
            "/auth/login",
            {"login": "smoke_alice", "password": "secret1"},
        )
    )
    alice_token = login["access_token"]
    me = expect(api(base_url, "GET", "/auth/me", token=alice_token))
    require(me["id"] == alice_id, "Wrong user returned by /auth/me")
    require(me["login"] == "smoke_alice" and "display_name" not in me, "Profile must contain login only")

    room = expect(
        api(
            base_url,
            "POST",
            "/rooms",
            {"name": "Smoke Room"},
            token=alice_token,
        )
    )
    room_target = f"room:{room['id']}"
    rooms = expect(api(base_url, "GET", "/rooms"))
    require(any(item["id"] == room["id"] for item in rooms), "Room was not listed")

    alice_ws, alice_hello = await open_ws(base_url, alice_token)
    bob_ws, bob_hello = await open_ws(base_url, bob_token)
    require(alice_hello["user_id"] == alice_id, "Wrong Alice WebSocket identity")
    require(bob_hello["user_id"] == bob_id, "Wrong Bob WebSocket identity")
    require(
        alice_hello["login"] == "smoke_alice" and "display" not in alice_hello,
        "WebSocket hello must contain login only",
    )

    try:
        await alice_ws.send(json.dumps({"type": "join", "target": room_target}))
        await receive_type(alice_ws, "history", room_target)
        await receive_type(alice_ws, "join", room_target)
        await receive_online(alice_ws, room_target, {alice_id})

        await bob_ws.send(json.dumps({"type": "join", "target": room_target}))
        await receive_type(bob_ws, "history", room_target)
        await receive_type(bob_ws, "join", room_target)
        await receive_online(bob_ws, room_target, {alice_id, bob_id})
        await receive_type(alice_ws, "join", room_target)
        await receive_online(alice_ws, room_target, {alice_id, bob_id})

        expect(
            api(
                base_url,
                "PATCH",
                f"/rooms/{room['id']}",
                {"name": "Bob cannot rename"},
                token=bob_token,
            ),
            403,
        )
        expect(
            api(
                base_url,
                "PATCH",
                f"/rooms/{room['id']}",
                {"name": "   "},
                token=alice_token,
            ),
            400,
        )
        renamed_room = expect(
            api(
                base_url,
                "PATCH",
                f"/rooms/{room['id']}",
                {"name": "Renamed Smoke Room"},
                token=alice_token,
            )
        )
        require(renamed_room["name"] == "Renamed Smoke Room", "Room was not renamed")
        for ws in (alice_ws, bob_ws):
            updated_room = await receive_type(ws, "room_updated", room_target)
            require(updated_room["name"] == "Renamed Smoke Room", "Wrong room update event")
        room["name"] = renamed_room["name"]

        room_message_ids = []
        for text in ("first room message", "second room message", "third room message"):
            await alice_ws.send(
                json.dumps({"type": "chat", "target": room_target, "text": text})
            )
            for ws in (alice_ws, bob_ws):
                message = await receive_type(ws, "chat", room_target)
                require(message["text"] == text, "Room message was not delivered")
                require(message["from_id"] == alice_id, "Wrong room message sender")
                require(
                    message["from_login"] == "smoke_alice" and "from_display" not in message,
                    "Chat message must contain from_login only",
                )
            room_message_ids.append(message["id"])

        expect(
            api(
                base_url,
                "PATCH",
                f"/messages/{room_message_ids[0]}",
                {"text": "Bob cannot edit"},
                token=bob_token,
            ),
            403,
        )
        expect(
            api(
                base_url,
                "PATCH",
                f"/messages/{room_message_ids[0]}",
                {"text": "   "},
                token=alice_token,
            ),
            400,
        )
        edited_room_text = "first room message (edited)"
        edited_message = expect(
            api(
                base_url,
                "PATCH",
                f"/messages/{room_message_ids[0]}",
                {"text": edited_room_text},
                token=alice_token,
            )
        )
        require(
            edited_message["message_id"] == room_message_ids[0]
            and edited_message["text"] == edited_room_text
            and edited_message["is_edited"] is True
            and edited_message["edited_at"],
            "Message update response is incomplete",
        )
        for ws in (alice_ws, bob_ws):
            updated_message = await receive_type(ws, "message_updated", room_target)
            require(
                updated_message["message_id"] == room_message_ids[0]
                and updated_message["text"] == edited_room_text
                and updated_message["is_edited"] is True,
                "Wrong message update event",
            )

        await bob_ws.send(
            json.dumps(
                {
                    "type": "history",
                    "target": room_target,
                    "before": room_message_ids[2],
                    "limit": 1,
                }
            )
        )
        page = await receive_type(bob_ws, "history", room_target)
        require(
            [message["text"] for message in page["messages"]]
            == ["second room message"],
            "History pagination returned the wrong page",
        )
        require(page["has_more"] is True, "History has_more should be true")
        require(
            page["messages"][0]["from_login"] == "smoke_alice"
            and "from_display" not in page["messages"][0],
            "History messages must contain from_login only",
        )

        await bob_ws.send(
            json.dumps({"type": "leave_target", "target": room_target})
        )
        leave = await receive_type(alice_ws, "leave", room_target)
        require(leave["user_id"] == bob_id, "Wrong leave event")
        await receive_online(alice_ws, room_target, {alice_id})

        low_id, high_id = sorted((alice_id, bob_id))
        canonical_dm = f"dm:{low_id}:{high_id}"
        reversed_dm = f"dm:{high_id}:{low_id}"
        await alice_ws.send(json.dumps({"type": "join", "target": reversed_dm}))
        await receive_type(alice_ws, "history", canonical_dm)
        await receive_type(alice_ws, "join", canonical_dm)
        await receive_online(alice_ws, canonical_dm, {alice_id})

        await bob_ws.send(json.dumps({"type": "join", "target": canonical_dm}))
        await receive_type(bob_ws, "history", canonical_dm)
        await receive_type(bob_ws, "join", canonical_dm)
        await receive_online(bob_ws, canonical_dm, {alice_id, bob_id})
        await receive_type(alice_ws, "join", canonical_dm)
        await receive_online(alice_ws, canonical_dm, {alice_id, bob_id})

        await alice_ws.send(
            json.dumps({"type": "chat", "target": reversed_dm, "text": "private hello"})
        )
        for ws in (alice_ws, bob_ws):
            message = await receive_type(ws, "chat", canonical_dm)
            require(message["text"] == "private hello", "DM was not delivered")
            require(message["target"] == canonical_dm, "DM target was not canonicalized")

        dm_message_id = message["id"]
        expect(
            api(
                base_url,
                "POST",
                f"/messages/{dm_message_id}/reactions",
                {"emoji": "❤️"},
                token=charlie["access_token"],
            ),
            403,
        )

        for token, partner_id in ((alice_token, bob_id), (bob_token, alice_id)):
            dialogs = expect(api(base_url, "GET", "/dialogs", token=token))
            require(
                any(item["partner_id"] == partner_id for item in dialogs),
                "DM was not listed in dialogs",
            )
            require(
                all("partner_display" not in item for item in dialogs),
                "Dialogs must contain partner_login only",
            )

        await bob_ws.close()
        leave = await receive_type(alice_ws, "leave", canonical_dm)
        require(leave["user_id"] == bob_id, "Disconnect did not produce leave")
        await receive_online(alice_ws, canonical_dm, {alice_id})

        bob_login = expect(
            api(
                base_url,
                "POST",
                "/auth/login",
                {"login": "smoke_bob", "password": "secret2"},
            )
        )
        bob_ws, _ = await open_ws(base_url, bob_login["access_token"])
        await bob_ws.send(json.dumps({"type": "join", "target": reversed_dm}))
        history = await receive_type(bob_ws, "history", canonical_dm)
        require(
            any(message["text"] == "private hello" for message in history["messages"]),
            "DM history was not restored after reconnect",
        )

        await bob_ws.send(json.dumps({"type": "join", "target": room_target}))
        history = await receive_type(bob_ws, "history", room_target)
        require(
            [message["text"] for message in history["messages"]]
            == [edited_room_text, "second room message", "third room message"],
            "Room history was not restored after reconnect",
        )
        require(
            history["messages"][0]["is_edited"] is True
            and history["messages"][0]["edited_at"],
            "Edited flag was not restored in history",
        )

        # Replies retain their original target and a snapshot for deleted originals.
        await bob_ws.send(
            json.dumps(
                {
                    "type": "chat",
                    "target": room_target,
                    "text": "reply to second",
                    "reply_to_id": room_message_ids[1],
                }
            )
        )
        reply_message = None
        for ws in (alice_ws, bob_ws):
            reply_message = await receive_type(ws, "chat", room_target)
            require(reply_message["text"] == "reply to second", "Reply was not delivered")
            require(
                reply_message["reply_to_id"] == room_message_ids[1]
                and reply_message["reply"]["text"] == "second room message"
                and reply_message["reply"]["from_login"] == "smoke_alice"
                and reply_message["reply_deleted"] is False,
                "Reply payload is incomplete",
            )
            require(reply_message["reactions"] == [], "New message must start without reactions")
        reply_id = reply_message["id"]

        # Reactions toggle on and off and are broadcast to both participants.
        reaction = expect(
            api(
                base_url,
                "POST",
                f"/messages/{room_message_ids[0]}/reactions",
                {"emoji": "❤️"},
                token=bob_login["access_token"],
            )
        )
        require(
            reaction["active"] is True
            and reaction["reactions"][0]["count"] == 1
            and reaction["reactions"][0]["user_ids"] == [bob_id],
            "Reaction was not added",
        )
        for ws in (alice_ws, bob_ws):
            updated_reaction = await receive_type(ws, "reaction_updated", room_target)
            require(
                updated_reaction["message_id"] == room_message_ids[0]
                and updated_reaction["reactions"][0]["emoji"] == "❤️",
                "Wrong reaction update event",
            )
        removed_reaction = expect(
            api(
                base_url,
                "POST",
                f"/messages/{room_message_ids[0]}/reactions",
                {"emoji": "❤️"},
                token=bob_login["access_token"],
            )
        )
        require(
            removed_reaction["active"] is False
            and removed_reaction["reactions"] == [],
            "Reaction was not removed",
        )
        for ws in (alice_ws, bob_ws):
            await receive_type(ws, "reaction_updated", room_target)

        # Typing is relayed only to other participants and is not persisted.
        await alice_ws.send(json.dumps({"type": "typing", "target": room_target}))
        typing = await receive_type(bob_ws, "typing", room_target)
        require(
            typing["user_id"] == alice_id and typing["login"] == "smoke_alice",
            "Wrong typing event",
        )

        # A message owned by somebody else cannot be deleted by Bob.
        expect(
            api(base_url, "DELETE", f"/messages/{room_message_ids[1]}", token=bob_login["access_token"]),
            403,
        )
        expect(
            api(base_url, "DELETE", f"/messages/{room_message_ids[1]}", token=alice_token),
            204,
        )
        for ws in (alice_ws, bob_ws):
            deleted = await receive_type(ws, "message_deleted", room_target)
            require(deleted["message_id"] == room_message_ids[1], "Wrong deleted message id")
        await alice_ws.send(json.dumps({"type": "history", "target": room_target}))
        history = await receive_type(alice_ws, "history", room_target)
        require(
            room_message_ids[1] not in {message["id"] for message in history["messages"]},
            "Deleted message is still present in history",
        )
        deleted_reply = next(
            message for message in history["messages"] if message["id"] == reply_id
        )
        require(
            deleted_reply["reply_to_id"] is None
            and deleted_reply["reply_deleted"] is True
            and deleted_reply["reply"]["deleted"] is True
            and deleted_reply["reply"]["text"] == "second room message",
            "Deleted original reply marker was not preserved",
        )

        # Only the creator or admin can delete a room; all connected clients get the event.
        disposable_room = expect(
            api(
                base_url,
                "POST",
                "/rooms",
                {"name": "Disposable Smoke Room"},
                token=bob_login["access_token"],
            )
        )
        disposable_target = f"room:{disposable_room['id']}"
        expect(
            api(base_url, "DELETE", f"/rooms/{disposable_room['id']}", token=charlie["access_token"]),
            403,
        )
        await bob_ws.send(json.dumps({"type": "join", "target": disposable_target}))
        await receive_type(bob_ws, "history", disposable_target)
        await receive_type(bob_ws, "join", disposable_target)
        await receive_online(bob_ws, disposable_target, {bob_id})
        await bob_ws.send(
            json.dumps({"type": "chat", "target": disposable_target, "text": "disposable message"})
        )
        disposable_message = await receive_type(bob_ws, "chat", disposable_target)
        await bob_ws.send(
            json.dumps(
                {
                    "type": "chat",
                    "target": disposable_target,
                    "text": "reply in disposable room",
                    "reply_to_id": disposable_message["id"],
                }
            )
        )
        await receive_type(bob_ws, "chat", disposable_target)
        expect(
            api(base_url, "DELETE", f"/rooms/{disposable_room['id']}", token=bob_login["access_token"]),
            204,
        )
        for ws in (alice_ws, bob_ws):
            deleted_room = await receive_type(ws, "room_deleted")
            require(deleted_room["room_id"] == disposable_room["id"], "Wrong deleted room id")
            require(deleted_room["target"] == disposable_target, "Wrong deleted room target")
        await alice_ws.send(json.dumps({"type": "join", "target": disposable_target}))
        room_error = await receive_type(alice_ws, "error", disposable_target)
        require("не найдена" in room_error["message"].lower(), "Deleted room is still joinable")
        connection = sqlite3.connect(database_path)
        try:
            remaining = connection.execute(
                "SELECT COUNT(*) FROM messages WHERE chat_target = ?",
                (disposable_target,),
            ).fetchone()[0]
        finally:
            connection.close()
        require(remaining == 0, "Room deletion did not cascade to messages")

        # Account deletion requires the current password and invalidates the session.
        expect(
            api(
                base_url,
                "DELETE",
                "/auth/account",
                {"password": "wrong-password"},
                token=bob_login["access_token"],
            ),
            400,
        )
        expect(api(base_url, "GET", "/auth/me", token=bob_login["access_token"]))
        await bob_ws.send(
            json.dumps({"type": "chat", "target": room_target, "text": "bob room message"})
        )
        for ws in (alice_ws, bob_ws):
            bob_message = await receive_type(ws, "chat", room_target)
            require(bob_message["text"] == "bob room message", "Bob message was not delivered")
        expect(
            api(
                base_url,
                "DELETE",
                "/auth/account",
                {"password": "secret2"},
                token=bob_login["access_token"],
            ),
            204,
        )
        user_deleted = await receive_type(alice_ws, "user_deleted")
        require(user_deleted["user_id"] == bob_id, "Wrong deleted user id")
        await asyncio.wait_for(bob_ws.wait_closed(), timeout=TIMEOUT)
        expect(api(base_url, "GET", "/auth/me", token=bob_login["access_token"]), 401)
        expect(
            api(
                base_url,
                "POST",
                "/auth/login",
                {"login": "smoke_bob", "password": "secret2"},
            ),
            401,
        )
        await alice_ws.send(json.dumps({"type": "history", "target": room_target}))
        history = await receive_type(alice_ws, "history", room_target)
        shadow_message = next(
            message for message in history["messages"] if message["text"] == "bob room message"
        )
        require(
            shadow_message["from_id"] is None and shadow_message["from_login"] == "Тень Тумы",
            "Deleted user's message was not preserved as shadow text",
        )
        dialogs = expect(api(base_url, "GET", "/dialogs", token=alice_token))
        require(
            any(
                item["partner_id"] == bob_id and item["partner_login"] == "Тень Тумы"
                for item in dialogs
            ),
            "Deleted user's dialog was not preserved",
        )
    finally:
        for ws in (alice_ws, bob_ws):
            with suppress(Exception):
                await ws.close()

    for path, body in (
        ("/auth/register", {"login": "x", "password": "x"}),
        ("/auth/login", {"login": "missing", "password": "wrong"}),
    ):
        status = None
        for _attempt in range(10):
            status, _payload = api(base_url, "POST", path, body)
            if status == 429:
                break
        require(status == 429, f"Rate limit did not return HTTP 429 for {path}")


def main():
    with tempfile.TemporaryDirectory(prefix="tuma-smoke-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        database_path = temporary_path / "smoke.db"
        log_path = temporary_path / "server.log"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        environment = os.environ.copy()
        environment.update(
            {
                "DB_PATH": database_path.as_posix(),
                "SECRET": "smoke-test-secret-only",
                "MAX_USERS": "3",
                "PYTHONUNBUFFERED": "1",
            }
        )
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--workers",
            "1",
        ]
        with log_path.open("w", encoding="utf-8") as log_file:
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                env=environment,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_server(process, base_url, log_path)
                asyncio.run(run_checks(base_url, database_path))
            except Exception:
                log_file.flush()
                details = read_log(log_path)
                if details:
                    print(details, file=sys.stderr)
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
        print(
            "Smoke test: OK (migrations, invites, auth, rate limits, rooms, "
            "WebSocket, DM, history, replies, reactions, typing, message editing/deletion, "
            "room renaming/deletion, account deletion protection)"
        )


if __name__ == "__main__":
    main()
