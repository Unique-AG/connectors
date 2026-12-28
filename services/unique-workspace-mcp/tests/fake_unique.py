"""unique-api in memory, as far as the tools use it: folders, files, spaces and chats, seen by
one company. Built from the API's own contract, not recorded from it.
"""

import asyncio
from collections.abc import Callable
import itertools
import json
import re
from typing import cast

import httpx2

type Json = dict[str, object]

WRITE_URL = "https://storage.example.com/upload"


class FakeUnique:
    def __init__(self) -> None:
        self.folders: dict[str, Json] = {}
        self.files: dict[str, Json] = {}
        self.stored: dict[str, bytes] = {}
        self.chunks: dict[str, list[Json]] = {}
        self.passages: list[Json] = []
        self.spaces: list[Json] = []
        self.chats: dict[str, list[Json]] = {}
        self.versions: dict[str, list[Json]] = {}
        self.homes: dict[str, str] = {}
        self.memory: str = "---\nturn_count: 7\n---\n\n## Identity\n- Ada"
        self.schedules: dict[str, Json] = {}
        self.memory_flag: bool = True
        self.schedules_flag: bool = True
        self.user_metadata: Json = {}
        self.requests: list[httpx2.Request] = []
        self.failing: dict[str, int] = {}
        self.preparing: int = 0
        self.before: dict[str, Callable[[], object]] = {}
        self.held: dict[str, asyncio.Event] = {}
        self.stopped: list[str] = []
        self.answer_after: int = 1
        self._ids: itertools.count[int] = itertools.count(1)
        self._reads: dict[str, int] = {}
        self._routes: list[tuple[str, str, Callable[..., httpx2.Response]]] = [
            ("GET", r"/folder/info", self._folder_info),
            ("GET", r"/folder/infos", self._folder_infos),
            ("GET", r"/folder/(\w+)/path", self._folder_path),
            ("POST", r"/folder/(\w+)/move", self._move_folder),
            ("POST", r"/folder", self._create_folders),
            ("PATCH", r"/folder/(\w+)", self._patch_folder),
            ("DELETE", r"/folder/(\w+)", self._delete_folder),
            ("POST", r"/content/info", self._content_info),
            ("POST", r"/content/infos", self._content_infos),
            ("POST", r"/content/upsert", self._upsert),
            ("POST", r"/content/search", self._content_search),
            ("POST", r"/search/search", self._search),
            ("GET", r"/content/(\w+)/versions", self._list_versions),
            ("POST", r"/content/versions/(\w+)/restore", self._restore),
            ("GET", r"/content/(\w+)/file", self._content_file),
            ("PATCH", r"/content/(\w+)", self._patch_content),
            ("DELETE", r"/content/(\w+)", self._delete_content),
            ("PUT", r"/upload", self._put_bytes),
            ("GET", r"/users/([\w-]+)", self._user),
            ("GET", r"/context-memory", self._read_memory),
            ("PATCH", r"/context-memory", self._write_memory),
            ("GET", r"/scheduled-tasks", self._list_schedules),
            ("POST", r"/scheduled-tasks", self._create_schedule),
            ("PATCH", r"/scheduled-tasks/(\w+)", self._change_schedule),
            ("DELETE", r"/scheduled-tasks/(\w+)", self._delete_schedule),
            ("POST", r"/users-service", self._user_settings),
            ("POST", r"/flags-service", self._flags),
            ("GET", r"/space", self._list_spaces),
            ("POST", r"/space/chat", self._create_chat),
            ("POST", r"/space/message", self._create_message),
            ("GET", r"/space/chat/(\w+)/messages", self._chat_messages),
            ("POST", r"/message/(\w+)/stop", self._stop),
        ]

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        self.requests.append(request)
        path = request.url.path
        for method, pattern, answer in self._routes:
            match = re.fullmatch(pattern, path)
            if match is not None and method == request.method:
                if (happens := self.before.pop(f"{method} {path}", None)) is not None:
                    _ = happens()
                status = self.failing.get(f"{method} {path}")
                if status is not None:
                    return httpx2.Response(status, json={"message": "internal detail"})
                payload = body if method == "PUT" else json.loads(body or b"{}")
                response = answer(request, payload, *match.groups())
                if (released := self.held.get(f"{method} {path}")) is not None:
                    _ = await released.wait()
                return response
        return httpx2.Response(404, json={"message": f"no route {request.method} {path}"})

    def add_folder(self, path: str) -> str:
        parent: str | None = None
        for name in path.strip("/").split("/"):
            known = next(
                (
                    key
                    for key, folder in self.folders.items()
                    if folder["parentId"] == parent and folder["name"] == name
                ),
                None,
            )
            if known is None:
                known = f"scope_f{next(self._ids)}"
                self.folders[known] = {"id": known, "name": name, "parentId": parent}
            parent = known
        assert parent is not None
        return parent

    def add_file(
        self, path: str, content: bytes, *, mime_type: str = "text/plain", key: str | None = None
    ) -> str:
        folder, _, name = path.rpartition("/")
        content_id = f"cont_c{next(self._ids)}"
        self.files[content_id] = {
            "id": content_id,
            "key": key or name,
            "title": name,
            "ownerId": self.add_folder(folder),
            "mimeType": mime_type,
            "byteSize": len(content),
            "ingestionState": "FINISHED",
        }
        self.stored[content_id] = content
        return content_id

    def add_passage(self, content_id: str, text: str, **details: object) -> None:
        file = self.files[content_id]
        self.passages.append(
            {
                "id": content_id,
                "chunkId": f"chunk_k{next(self._ids)}",
                "key": file["key"],
                "title": file["title"],
                "text": text,
                "metadata": {"folderIdPath": self._id_path(cast(str, file["ownerId"]))},
                **details,
            }
        )

    def add_space(self, name: str, **details: object) -> str:
        space_id = f"assistant_s{next(self._ids)}"
        self.spaces.append({"id": space_id, "name": name, "isDraft": False, **details})
        return space_id

    def paths(self) -> list[str]:
        files = [
            f"{self.path_of(cast(str, file['ownerId']))}/{file['title']}"
            for file in self.files.values()
        ]
        return sorted([*(f"{self.path_of(key)}/" for key in self.folders), *files])

    def sent(self, method: str, path: str) -> list[Json]:
        return [
            cast(Json, json.loads(request.content or b"{}"))
            for request in self.requests
            if request.method == method and request.url.path.endswith(path)
        ]

    def path_of(self, folder_id: str) -> str:
        folder = self.folders[folder_id]
        parent = cast(str | None, folder["parentId"])
        return f"{self.path_of(parent) if parent else ''}/{folder['name']}"

    def _folder_info(self, request: httpx2.Request, _: Json) -> httpx2.Response:
        wanted = request.url.params["folderPath"]
        if (home := self.homes.get(wanted)) is not None:
            return httpx2.Response(200, json=self.folders[home])
        for key, folder in self.folders.items():
            if self.path_of(key) == wanted:
                return httpx2.Response(200, json=folder)
        return _missing()

    def _folder_infos(self, request: httpx2.Request, _: Json) -> httpx2.Response:
        parent = cast(str | None, request.url.params.get("parentId"))
        found = [folder for folder in self.folders.values() if folder["parentId"] == parent]
        skip, take = int(request.url.params["skip"]), int(request.url.params["take"])
        return httpx2.Response(
            200, json={"folderInfos": found[skip : skip + take], "totalCount": len(found)}
        )

    def _folder_path(self, _: httpx2.Request, _body: Json, folder_id: str) -> httpx2.Response:
        if folder_id not in self.folders:
            return _missing()
        return httpx2.Response(200, json={"folderPath": self.path_of(folder_id)})

    def _create_folders(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        paths = cast(
            list[str],
            body.get("paths")
            or [
                f"{self.path_of(cast(str, body['parentScopeId']))}/{name}"
                for name in cast(list[str], body["relativePaths"])
            ],
        )
        ids = [self.add_folder(path) for path in paths]
        return httpx2.Response(201, json={"createdFolders": [self.folders[key] for key in ids]})

    def _move_folder(self, _: httpx2.Request, body: Json, folder_id: str) -> httpx2.Response:
        self.folders[folder_id]["parentId"] = body["newParentId"]
        return httpx2.Response(200, json={"scopeId": folder_id})

    def _patch_folder(self, _: httpx2.Request, body: Json, folder_id: str) -> httpx2.Response:
        self.folders[folder_id]["name"] = body["name"]
        return httpx2.Response(200, json=self.folders[folder_id])

    def _delete_folder(self, _: httpx2.Request, _body: Json, folder_id: str) -> httpx2.Response:
        gone = {key for key in self.folders if self._below(key, folder_id)}
        self.folders = {key: value for key, value in self.folders.items() if key not in gone}
        self.files = {k: v for k, v in self.files.items() if v["ownerId"] not in gone}
        return httpx2.Response(200, json={"successFolders": [], "failedFolders": []})

    def _content_info(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        file = self.files.get(cast(str, body["contentId"]))
        return httpx2.Response(200, json={"contentInfo": [file] if file else []})

    def _content_infos(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        wanted = cast(Json, body["metadataFilter"])
        found = [file for file in self.files.values() if self._matches(file, wanted)]
        skip, take = cast(int, body["skip"]), cast(int, body["take"])
        return httpx2.Response(
            200, json={"contentInfos": found[skip : skip + take], "totalCount": len(found)}
        )

    def _matches(self, file: Json, wanted: Json) -> bool:
        if "and" in wanted:
            return all(self._matches(file, part) for part in cast(list[Json], wanted["and"]))
        if "or" in wanted:
            return any(self._matches(file, part) for part in cast(list[Json], wanted["or"]))
        field, value = cast(list[str], wanted["path"])[0], cast(str, wanted["value"])
        actual = (
            self._id_path(cast(str, file["ownerId"]))
            if field in {"folderId", "folderIdPath"}
            else str(file[field])
        )
        match wanted["operator"]:
            case "equals":
                return actual == value
            case "isNotNull":
                return True
            case "contains":
                return re.search(value, actual) is not None
            case "notContains":
                return re.search(value, actual) is None
            case other:
                raise AssertionError(f"unknown operator {other}")

    def _id_path(self, folder_id: str) -> str:
        parent = cast(str | None, self.folders[folder_id]["parentId"])
        return f"{self._id_path(parent)}/{folder_id}" if parent else f"uniquepathid://{folder_id}"

    def _below(self, folder_id: str, top: str) -> bool:
        return top in self._id_path(folder_id).removeprefix("uniquepathid://").split("/")

    def _upsert(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        given = cast(Json, body["input"])
        found = next(
            (
                file
                for file in self.files.values()
                if file["key"] == given["key"] and file["ownerId"] == body["scopeId"]
            ),
            None,
        )
        if found is None:
            content_id = f"cont_c{next(self._ids)}"
            found = {"id": content_id, "ownerId": body["scopeId"], "ingestionState": "QUEUED"}
            self.files[content_id] = found
        elif body.get("fileUrl") and body.get("versioningEnabled") and "byteSize" in found:
            self._archive(found)
        found |= given
        url = f"{WRITE_URL}?key={found['id']}"
        return httpx2.Response(201, json={**found, "writeUrl": url, "readUrl": f"{url}&read=1"})

    def _archive(self, file: Json) -> None:
        kept = self.versions.setdefault(cast(str, file["id"]), [])
        kept.insert(
            0,
            {
                "id": f"contv_v{next(self._ids)}",
                "versionNumber": len(kept) + 1,
                "archivedAt": "2026-12-01T10:00:00Z",
                **{field: file[field] for field in ("title", "key", "byteSize", "ownerId")},
            },
        )

    def _list_versions(self, request: httpx2.Request, _: Json, content_id: str) -> httpx2.Response:
        skip, take = int(request.url.params["skip"]), int(request.url.params["take"])
        found = self.versions.get(content_id, [])[skip : skip + take]
        return httpx2.Response(200, json={"data": found})

    def _restore(self, _: httpx2.Request, _body: Json, version_id: str) -> httpx2.Response:
        content_id, version = next(
            (content_id, version)
            for content_id, versions in self.versions.items()
            for version in versions
            if version["id"] == version_id
        )
        file = self.files[content_id]
        self._archive(file)
        file |= {field: version[field] for field in ("byteSize", "ownerId")}
        return httpx2.Response(201, json=file)

    def _user(self, _: httpx2.Request, _body: Json, user_id: str) -> httpx2.Response:
        return httpx2.Response(
            200, json={"id": user_id, "displayName": "Ada Example", "email": "ada@example.com"}
        )

    def _read_memory(self, _: httpx2.Request, _body: Json) -> httpx2.Response:
        return httpx2.Response(200, json={"document": self.memory})

    def _write_memory(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        self.memory = cast(str, body["document"])
        return httpx2.Response(200, json={"document": self.memory})

    def _list_schedules(self, _: httpx2.Request, _body: Json) -> httpx2.Response:
        return httpx2.Response(200, json={"data": list(self.schedules.values())})

    def _create_schedule(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        task_id = f"task_t{next(self._ids)}"
        self.schedules[task_id] = {"id": task_id, "assistantName": "Research", **body}
        return httpx2.Response(201, json=self.schedules[task_id])

    def _change_schedule(self, _: httpx2.Request, body: Json, task_id: str) -> httpx2.Response:
        if task_id not in self.schedules:
            return _missing()
        self.schedules[task_id] |= body
        return httpx2.Response(200, json=self.schedules[task_id])

    def _delete_schedule(self, _: httpx2.Request, _body: Json, task_id: str) -> httpx2.Response:
        if self.schedules.pop(task_id, None) is None:
            return _missing()
        return httpx2.Response(200, json={"id": task_id, "deleted": True})

    def _user_settings(self, _: httpx2.Request, _body: Json) -> httpx2.Response:
        user = {"userMetadata": self.user_metadata}
        return httpx2.Response(200, json={"data": {"currentUserWithConfiguration": user}})

    def _flags(self, _: httpx2.Request, _body: Json) -> httpx2.Response:
        flags = [
            {"key": "FEATURE_FLAG_ENABLE_CONTEXT_MEMORY_UN_22033", "enabled": self.memory_flag},
            {"key": "FEATURE_FLAG_ENABLE_SCHEDULED_TASKS_UN_24104", "enabled": self.schedules_flag},
            {"key": "OTHER", "enabled": True},
        ]
        return httpx2.Response(200, json={"data": {"evaluateFlags": flags}})

    def _put_bytes(self, request: httpx2.Request, body: bytes) -> httpx2.Response:
        self.stored[request.url.params["key"]] = body
        return httpx2.Response(201)

    def _content_search(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        content_id = cast(dict[str, dict[str, str]], body["where"])["id"]["equals"]
        if content_id not in self.chunks:
            return httpx2.Response(422, json={"message": "ingestion failed"})
        return httpx2.Response(200, json=[{"id": content_id, "chunks": self.chunks[content_id]}])

    def _search(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        wanted, only = cast(Json, body["metaDataFilter"]), body.get("contentIds")
        found = [
            passage
            for passage in self.passages
            if self._matches(self.files[cast(str, passage["id"])], wanted)
            and (only is None or passage["id"] in cast(list[str], only))
        ]
        return httpx2.Response(201, json={"data": found[: cast(int, body["limit"])]})

    def _content_file(self, _: httpx2.Request, _body: Json, content_id: str) -> httpx2.Response:
        if self.preparing > 0:
            self.preparing -= 1
            return httpx2.Response(202, headers={"Retry-After": "0"})
        return httpx2.Response(200, content=self.stored[content_id])

    def _patch_content(self, _: httpx2.Request, body: Json, content_id: str) -> httpx2.Response:
        self.files[content_id] |= body
        return httpx2.Response(200, json=self.files[content_id])

    def _delete_content(self, _: httpx2.Request, _body: Json, content_id: str) -> httpx2.Response:
        del self.files[content_id]
        return httpx2.Response(200, json={"contentId": content_id})

    def _list_spaces(self, request: httpx2.Request, _: Json) -> httpx2.Response:
        skip, take = int(request.url.params["skip"]), int(request.url.params["take"])
        return httpx2.Response(200, json={"data": self.spaces[skip : skip + take]})

    def _create_chat(self, _: httpx2.Request, _body: Json) -> httpx2.Response:
        chat_id = f"chat_h{next(self._ids)}"
        self.chats[chat_id] = []
        return httpx2.Response(201, json={"id": chat_id})

    def _create_message(self, _: httpx2.Request, body: Json) -> httpx2.Response:
        message: Json = {"id": f"msg_m{next(self._ids)}", "role": "USER", "text": body["text"]}
        chat_id = cast(str, body["chatId"])
        self.chats[chat_id].append(message)
        self._reads[chat_id] = 0
        return httpx2.Response(201, json=message)

    def _chat_messages(self, _: httpx2.Request, _body: Json, chat_id: str) -> httpx2.Response:
        if chat_id not in self.chats:
            return _missing()
        messages = self.chats[chat_id]
        self._reads[chat_id] += 1
        turns: list[Json] = []
        for question in messages:
            turns += [
                question,
                _segment(question, index=0, kind="PROCESS", text="Searching the reports"),
            ]
            if question["id"] in self.stopped:
                turns[-2] = question | {"userAbortedAt": "2026-12-01T10:00:00Z"}
            elif question is not messages[-1] or self._reads[chat_id] > self.answer_after:
                answer = _segment(question, index=1, kind="ANSWER", text=f"Re: {question['text']}")
                answer["references"] = [
                    {"name": "q3.pdf", "url": "https://example.com/q3", "sequenceNumber": 1}
                ]
                turns.append(answer)
        return httpx2.Response(200, json={"messages": turns})

    def _stop(self, _: httpx2.Request, _body: Json, message_id: str) -> httpx2.Response:
        self.stopped.append(message_id)
        return httpx2.Response(200, json={"id": message_id})


def _segment(question: Json, *, index: int, kind: str, text: str) -> Json:
    return {
        "id": f"{question['id']}{index}",
        "role": "ASSISTANT",
        "text": text,
        "responseTurnId": question["id"],
        "segmentIndex": index,
        "segmentKind": kind,
        "completedAt": "2026-12-01T10:00:00Z",
    }


def _missing() -> httpx2.Response:
    return httpx2.Response(404, json={"message": "not found"})
