import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Protocol, cast

import httpx2
import pytest
import tenacity
from pydantic import BaseModel, TypeAdapter, ValidationError

from mcp_openapi.cli import CodegenConfig
from mcp_openapi.codegen import (
    generate_operations,
    generate_request_models,
    generate_response_models,
)
from mcp_openapi.headers import only_headers
from mcp_openapi.openapi import load_spec
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.upstream import Operation, OperationClient, UpstreamError

SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /cases/{caseId}:
    parameters:
      - {name: caseId, in: path, required: true, description: The case., schema: {type: string}}
    patch:
      operationId: updateCase
      parameters:
        - {name: screenMode, in: query, schema: {type: string, enum: [SYNC, NONE]}}
        - {name: tags, in: query, schema: {type: array, items: {type: string}}}
        - {name: X-Trace, in: header, schema: {type: string}}
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/CaseUpdate"}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /cases:
    post:
      operationId: createCase
      requestBody:
        content:
          application/json:
            schema:
              type: object
              required: [caseName]
              properties: {caseName: {type: string, maxLength: 5}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /flags/{enabled}:
    put:
      operationId: setFlag
      parameters:
        - {name: enabled, in: path, required: true, schema: {type: boolean}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /reports/{ids}:
    get:
      operationId: getReports
      parameters:
        - {name: ids, in: path, required: true, schema: {type: array, items: {type: integer}}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /cases/{caseId}/name:
    post:
      operationId: renameCase
      parameters:
        - {name: caseId, in: path, required: true, schema: {type: string}}
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/RenameCaseRequest"}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /lookup:
    get:
      operationId: lookupCases
      parameters:
        - {name: where, in: query, schema: {$ref: "#/components/schemas/Where"}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /search:
    get:
      operationId: searchCases
      parameters:
        - {name: filter, in: query, style: deepObject, schema: {type: object}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
  /upload:
    post:
      operationId: uploadFile
      requestBody:
        content:
          multipart/form-data:
            schema: {type: object, properties: {file: {type: string}}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Case"}
components:
  schemas:
    Case:
      type: object
      properties:
        caseId: {type: string}
        caseName: {type: string}
        owner: {$ref: "#/components/schemas/Owner"}
    CaseUpdate:
      type: object
      required: [version]
      properties:
        caseName: {type: string}
        note: {type: string, nullable: true}
        version: {type: integer, readOnly: true}
        owner: {$ref: "#/components/schemas/Owner"}
    Owner:
      type: object
      additionalProperties: true
      properties: {name: {type: string}}
    RenameCaseRequest:
      type: object
      required: [caseName]
      properties: {caseName: {type: string}}
    Where:
      type: object
      properties: {caseName: {type: string}}
"""


class RequestsFor(Protocol):
    def __call__(self, operation_ids: list[str], spec_text: str = ...) -> ModuleType: ...


@pytest.fixture
def requests_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RequestsFor:
    def generate(operation_ids: list[str], spec_text: str = SPEC) -> ModuleType:
        spec = tmp_path / "spec.yml"
        spec.write_text(spec_text)
        output = tmp_path / "requests.py"
        generate_request_models(spec_path=spec, operation_ids=operation_ids, output=output)
        module = ModuleType("generated_requests")
        monkeypatch.setitem(sys.modules, module.__name__, module)
        exec(compile(output.read_text(), str(output), "exec"), module.__dict__)  # noqa: S102
        return module

    return generate


def model(module: ModuleType, name: str) -> type[BaseModel]:
    return cast(type[BaseModel], getattr(module, name))


def sent_by(
    operation_id: str, request: BaseModel, spec_text: str = SPEC, **headers: str
) -> httpx2.Request:
    seen: list[httpx2.Request] = []

    def handler(sent: httpx2.Request) -> httpx2.Response:
        seen.append(sent)
        return httpx2.Response(200, json={"caseId": "c"})

    http = httpx2.AsyncClient(
        base_url="https://upstream.example/v3", transport=httpx2.MockTransport(handler)
    )
    client = OperationClient(load_spec(spec_text), http)
    operation = Operation[dict[str, object], BaseModel](
        operation_id, TypeAdapter(dict[str, object])
    )
    asyncio.run(client.call(operation, request, headers=headers or None))
    return seen[0]


def test_a_request_takes_snake_case_names_and_sends_the_spec_names(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["updateCase"])
    request = model(generated, "UpdateCaseRequest")(
        path=model(generated, "UpdateCasePath")(case_id="a/b"),
        query=model(generated, "UpdateCaseQuery")(screen_mode="SYNC", tags=["x", "y"]),
        body=model(generated, "CaseUpdateInput")(case_name="n"),
    )

    sent = sent_by("updateCase", request, **{"X-Trace": "t1"})

    assert (sent.method, sent.url.raw_path) == (
        "PATCH",
        b"/v3/cases/a%2Fb?screenMode=SYNC&tags=x&tags=y",
    )
    assert json.loads(sent.content) == {"caseName": "n"}
    assert sent.headers["x-trace"] == "t1"


def test_a_required_body_whose_fields_are_all_optional_is_sent_empty(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["updateCase"])
    request = model(generated, "UpdateCaseRequest")(
        path=model(generated, "UpdateCasePath")(case_id="c"),
        body=model(generated, "CaseUpdateInput")(),
    )

    sent = sent_by("updateCase", request)

    assert sent.url.raw_path == b"/v3/cases/c"
    assert json.loads(sent.content) == {}


def test_a_body_field_set_to_none_is_sent_as_null(requests_for: RequestsFor) -> None:
    generated = requests_for(["updateCase"])
    request = model(generated, "UpdateCaseRequest")(
        path=model(generated, "UpdateCasePath")(case_id="c"),
        query=model(generated, "UpdateCaseQuery")(screen_mode=None),
        body=model(generated, "CaseUpdateInput")(note=None),
    )

    sent = sent_by("updateCase", request)

    assert sent.url.raw_path == b"/v3/cases/c"
    assert json.loads(sent.content) == {"note": None}


def test_a_request_body_leaves_out_the_read_only_fields(requests_for: RequestsFor) -> None:
    case_update = model(requests_for(["updateCase"]), "CaseUpdateInput")

    assert set(case_update.model_fields) == {"case_name", "note", "owner"}


def test_a_component_the_request_sends_is_named_as_an_input(requests_for: RequestsFor) -> None:
    generated = requests_for(["updateCase"])
    request = model(generated, "UpdateCaseRequest")(
        path=model(generated, "UpdateCasePath")(case_id="c"),
        body=model(generated, "CaseUpdateInput")(owner=model(generated, "OwnerInput")(name="o")),
    )

    sent = sent_by("updateCase", request)

    assert json.loads(sent.content) == {"owner": {"name": "o"}}
    assert not hasattr(generated, "CaseUpdate")
    assert not hasattr(generated, "Owner")


def test_a_component_named_like_a_request_model_is_sent_as_its_input(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["renameCase"])
    request = model(generated, "RenameCaseRequest")(
        path=model(generated, "RenameCasePath")(case_id="c"),
        body=model(generated, "RenameCaseRequestInput")(case_name="n"),
    )

    sent = sent_by("renameCase", request)

    assert (sent.method, sent.url.raw_path) == ("POST", b"/v3/cases/c/name")
    assert json.loads(sent.content) == {"caseName": "n"}


def test_a_request_model_rejects_a_field_it_does_not_have(requests_for: RequestsFor) -> None:
    generated = requests_for(["updateCase"])

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        model(generated, "UpdateCaseQuery")(screen_mod="SYNC")
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        model(generated, "UpdateCasePath").model_validate({"caseId": "c"})


@pytest.mark.parametrize("case_id", ["", ".", ".."])
def test_a_path_value_that_would_reach_another_endpoint_is_rejected(
    requests_for: RequestsFor, case_id: str
) -> None:
    generated = requests_for(["updateCase"])
    request = model(generated, "UpdateCaseRequest")(
        path=model(generated, "UpdateCasePath")(case_id=case_id),
        body=model(generated, "CaseUpdateInput")(),
    )

    with pytest.raises(ValueError, match=r"updateCase: path \['caseId'\] is empty, \. or \.\."):
        sent_by("updateCase", request)


def test_a_boolean_path_parameter_is_sent_in_lowercase(requests_for: RequestsFor) -> None:
    generated = requests_for(["setFlag"])
    request = model(generated, "SetFlagRequest")(path=model(generated, "SetFlagPath")(enabled=True))

    assert sent_by("setFlag", request).url.raw_path == b"/v3/flags/true"


def test_a_request_needs_its_path_and_its_required_body(requests_for: RequestsFor) -> None:
    generated = requests_for(["updateCase"])

    with pytest.raises(ValidationError) as missing:
        model(generated, "UpdateCaseRequest")()

    assert {error["loc"] for error in missing.value.errors()} == {("path",), ("body",)}


def test_a_body_written_in_place_gets_a_model_that_keeps_the_spec_bounds(
    requests_for: RequestsFor,
) -> None:
    body = model(requests_for(["createCase"]), "CreateCaseBody")

    assert body(case_name="short").model_dump(by_alias=True) == {"caseName": "short"}
    with pytest.raises(ValidationError, match="at most 5 characters"):
        body(case_name="too long")


@pytest.mark.parametrize(
    ("operation_id", "reason"),
    [
        ("searchCases", "the query parameter filter uses the deepObject style"),
        ("getReports", "the path parameter ids is not a single value"),
        ("lookupCases", "the query parameter where is not a single value or a list of them"),
        ("uploadFile", "the request body is not JSON"),
    ],
)
def test_an_operation_the_typed_call_cannot_send_gets_no_request_model(
    tmp_path: Path, operation_id: str, reason: str
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    output = tmp_path / "requests.py"

    untyped = generate_request_models(
        spec_path=spec, operation_ids=["updateCase", operation_id], output=output
    )

    assert untyped == {operation_id: reason}
    generated = output.read_text()
    assert "class UpdateCaseRequest(RequestModel):" in generated
    assert f"class {operation_id[0].upper()}{operation_id[1:]}Request(" not in generated


def test_a_requests_module_without_a_typed_operation_is_still_written(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    output = tmp_path / "requests.py"

    untyped = generate_request_models(spec_path=spec, operation_ids=["uploadFile"], output=output)

    assert untyped == {"uploadFile": "the request body is not JSON"}
    assert output.read_text().startswith("# generated by mcp_openapi.codegen")


def test_each_operation_constant_carries_its_request_model(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    output = tmp_path / "operations.py"

    generate_operations(
        spec_path=spec,
        operation_ids=["updateCase", "uploadFile"],
        operation_module="mcp_openapi.upstream",
        models_module="models",
        response_models=generate_response_models(
            spec_path=spec,
            operation_ids=["updateCase", "uploadFile"],
            output=tmp_path / "models.py",
        ),
        requests_module="requests",
        output=output,
    )

    generated = output.read_text()
    assert (
        'UPDATE_CASE = Operation[Case, UpdateCaseRequest]("updateCase", TypeAdapter(Case))\n'
    ) in generated
    assert (
        "# call_untyped only: the request body is not JSON\n"
        'UPLOAD_FILE = Operation[Case]("uploadFile", TypeAdapter(Case))\n'
    ) in generated
    assert "from requests import UpdateCaseRequest\n" in generated


def test_the_type_check_rejects_a_wrong_field_a_missing_body_and_another_request(
    tmp_path: Path, requests_for: RequestsFor
) -> None:
    requests_for(["updateCase"])
    usage = [
        "from mcp_openapi.upstream import Operation, OperationClient",
        "from pydantic import TypeAdapter",
        "from requests import CaseUpdateInput, UpdateCasePath, UpdateCaseRequest",
        "",
        'UPDATE_CASE = Operation[object, UpdateCaseRequest]("updateCase", TypeAdapter(object))',
        "",
        'UpdateCaseRequest(path=UpdateCasePath(case_id="c"), body=CaseUpdateInput())',
        'UpdateCaseRequest(path=UpdateCasePath(case_id="c"))',
        'UpdateCasePath(caseId="c")',
        "",
        "async def call_with_another_request(upstream: OperationClient) -> None:",
        "    _ = await upstream.call(UPDATE_CASE, CaseUpdateInput())",
    ]
    (tmp_path / "usage.py").write_text("\n".join([*usage, ""]))

    checked = subprocess.run(
        [str(Path(sys.executable).parent / "basedpyright"), "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    errors = [
        line for line in checked.stdout.splitlines() if "usage.py:" in line and "error" in line
    ]
    assert len(errors) == 4, checked.stdout
    assert 'usage.py:8:1 - error: Argument missing for parameter "body"' in checked.stdout
    assert 'usage.py:9:16 - error: No parameter named "caseId"' in checked.stdout
    assert any(
        "usage.py:12:" in line and 'cannot be assigned to parameter "operation"' in line
        for line in errors
    ), checked.stdout


def test_models_with_additional_properties_pass_the_strictest_type_check(
    tmp_path: Path, requests_for: RequestsFor
) -> None:
    requests_for(["updateCase"])
    generate_response_models(
        spec_path=tmp_path / "spec.yml",
        operation_ids=["updateCase"],
        output=tmp_path / "responses.py",
    )
    (tmp_path / "pyrightconfig.json").write_text(
        json.dumps({"typeCheckingMode": "all", "include": ["requests.py", "responses.py"]})
    )

    checked = subprocess.run(
        [str(Path(sys.executable).parent / "basedpyright"), "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr


NOTES_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /notes:
    get:
      operationId: listNotes
      parameters:
        - {name: since, in: query, schema: {type: string, format: date, default: "2020-01-01"}}
        - {name: limit, in: query, schema: {type: integer, default: 10}}
        - name: days
          in: query
          schema: {type: array, items: {$ref: "#/components/schemas/day"}, default: ["2020-01-01"]}
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {type: array, items: {$ref: "#/components/schemas/textNote"}}
    post:
      operationId: addNote
      requestBody:
        content:
          application/json:
            schema:
              required: [kind]
              allOf:
                - $ref: "#/components/schemas/noteKind"
                - type: object
                  properties:
                    due: {anyOf: [{type: string, format: date}], default: "2020-01-01"}
                    default: {type: boolean}
                    items: {type: array, items: {type: string, format: date}}
                    related:
                      type: array
                      items:
                        allOf:
                          - {type: object, properties: {pinned: {type: boolean}}}
                          - {required: [kind]}
                          - $ref: "#/components/schemas/noteKind"
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/textNote"}
  /notes/{noteId}:
    get:
      operationId: getVoiceNote
      parameters:
        - {name: noteId, in: path, required: true, schema: {type: string}}
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/voice_note"}
    put:
      operationId: replaceVoiceNote
      parameters:
        - {name: noteId, in: path, required: true, schema: {type: string}}
      requestBody:
        content:
          application/json:
            schema: {$ref: "#/components/schemas/voice_note"}
      responses:
        204: {description: replaced}
components:
  schemas:
    textNote:
      required: [kind]
      allOf:
        - $ref: "#/components/schemas/noteKind"
        - type: object
          properties: {text: {type: string}}
    voice_note:
      required: [kind, seconds]
      allOf:
        - $ref: "#/components/schemas/noteKind"
        - type: object
          properties: {seconds: {type: integer}, length: {type: integer}}
    day: {type: string, format: date}
    noteKind:
      type: object
      properties: {kind: {type: string, enum: [TEXT, VOICE]}, length: {type: string}}
"""

NOTES_IDS = ["listNotes", "addNote", "getVoiceNote"]


def test_a_request_body_requires_a_field_its_base_declares(requests_for: RequestsFor) -> None:
    body = model(requests_for(["addNote"], NOTES_SPEC), "AddNoteBody")

    with pytest.raises(ValidationError, match="kind"):
        body.model_validate({})
    assert body.model_validate({"kind": "TEXT"}).model_dump()["kind"] == "TEXT"


def test_a_base_every_request_copies_in_place_gets_no_model_of_its_own(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["replaceVoiceNote"], NOTES_SPEC)
    assert [name for name in dir(generated) if name.endswith("Input")] == ["VoiceNoteInput"]


def test_a_property_named_default_is_kept(requests_for: RequestsFor) -> None:
    body = model(requests_for(["addNote"], NOTES_SPEC), "AddNoteBody")
    assert body.model_validate({"kind": "TEXT", "default": True}).model_dump()["default"] is True


def test_a_component_no_request_sends_cannot_fail_the_run(requests_for: RequestsFor) -> None:
    broken = (
        '    Loop: {allOf: [{$ref: "#/components/schemas/Knot"}]}\n'
        '    Knot: {allOf: [{$ref: "#/components/schemas/Loop"}]}\n'
        '    Dangling: {allOf: [{$ref: "#/components/schemas/Gone"}]}\n'
    )
    spec_text = SPEC.replace("  schemas:\n", "  schemas:\n" + broken, 1)
    assert "UpdateCaseRequest" in dir(requests_for(["updateCase"], spec_text))


def test_code_generated_from_lower_case_names_subtypes_and_date_defaults_passes_the_type_check(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(NOTES_SPEC)
    response_models = generate_response_models(
        spec_path=spec, operation_ids=NOTES_IDS, output=tmp_path / "notes.py"
    )
    generate_request_models(
        spec_path=spec, operation_ids=NOTES_IDS, output=tmp_path / "note_requests.py"
    )
    generate_operations(
        spec_path=spec,
        operation_ids=NOTES_IDS,
        operation_module="mcp_openapi.upstream",
        models_module="notes",
        response_models=response_models,
        requests_module="note_requests",
        output=tmp_path / "note_operations.py",
    )
    included = ["notes.py", "note_requests.py", "note_operations.py"]
    (tmp_path / "pyrightconfig.json").write_text(
        json.dumps({"typeCheckingMode": "all", "include": included})
    )

    checked = subprocess.run(
        [str(Path(sys.executable).parent / "basedpyright"), "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert (
        "from notes import TextNote, VoiceNote\n" in (tmp_path / "note_operations.py").read_text()
    )


def test_a_formatted_default_is_left_out_while_a_plain_one_is_sent(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["listNotes"], NOTES_SPEC)
    request = model(generated, "ListNotesRequest").model_validate({"query": {}})

    sent = sent_by("listNotes", request, NOTES_SPEC)

    assert dict(sent.url.params) == {"limit": "10"}


def test_the_requests_module_and_its_output_are_configured_together() -> None:
    with pytest.raises(ValidationError, match="requests-module and requests-output go together"):
        CodegenConfig.model_validate(
            {
                "spec": "spec.yml",
                "operation-ids": ["updateCase"],
                "operation-module": "mcp_openapi.upstream",
                "models-module": "models",
                "models-output": "models.py",
                "requests-module": "requests",
                "operations-output": "operations.py",
            }
        )


DELIMITED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /cases:
    get:
      operationId: listCases
      parameters:
        - name: status
          in: query
          style: pipeDelimited
          explode: false
          schema: {type: array, items: {type: string, enum: [OPEN, CLOSED, ARCHIVED]}}
        - name: labels
          in: query
          style: spaceDelimited
          schema: {type: array, default: "urgent vip", items: {type: string}}
        - {name: ids, in: query, schema: {type: array, items: {type: integer}}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {caseId: {type: string}}}
  /exploded:
    get:
      operationId: listExploded
      parameters:
        - name: status
          in: query
          style: pipeDelimited
          explode: true
          schema: {type: array, items: {type: string}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {caseId: {type: string}}}
  /single:
    get:
      operationId: listSingle
      parameters:
        - {name: status, in: query, style: pipeDelimited, schema: {type: string}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {caseId: {type: string}}}
"""


def test_a_delimited_query_list_is_sent_as_one_joined_value(requests_for: RequestsFor) -> None:
    generated = requests_for(["listCases"], DELIMITED_SPEC)
    request = model(generated, "ListCasesRequest")(
        query=model(generated, "ListCasesQuery")(
            status=["OPEN", "CLOSED"], labels=["urgent", "vip"], ids=[1, 2]
        )
    )

    sent = sent_by("listCases", request, DELIMITED_SPEC)

    assert sent.url.params.multi_items() == [
        ("status", "OPEN|CLOSED"),
        ("labels", "urgent vip"),
        ("ids", "1"),
        ("ids", "2"),
    ]


@pytest.mark.parametrize("operation_id", ["listExploded", "listSingle"])
def test_a_delimited_query_parameter_that_cannot_be_joined_gets_no_request_model(
    tmp_path: Path, operation_id: str
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(DELIMITED_SPEC)

    untyped = generate_request_models(
        spec_path=spec, operation_ids=[operation_id], output=tmp_path / "requests.py"
    )

    assert untyped == {
        operation_id: "the query parameter status is not a list of single values sent joined"
    }


DEFAULTS_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /cases:
    get:
      operationId: listCases
      parameters:
        - {name: tags, in: query, schema: {type: array, items: {type: string}, default: [1]}}
        - {name: either, in: query, schema: {anyOf: [{type: integer}, {type: string}], default: []}}
        - {name: states, in: query, schema: {type: array, items: {type: string}, default: [open]}}
        - {name: limit, in: query, schema: {anyOf: [{type: integer}, {type: string}], default: 5}}
        - name: ids
          in: query
          style: pipeDelimited
          explode: false
          schema:
            type: array
            items: {anyOf: [{type: integer}, {type: string}]}
            default: [null]
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {caseId: {type: string}}}
"""


def test_a_default_whose_items_or_branches_do_not_fit_it_is_left_out_and_one_that_fits_is_sent(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["listCases"], DEFAULTS_SPEC)
    request = model(generated, "ListCasesRequest").model_validate({"query": {}})

    sent = sent_by("listCases", request, DEFAULTS_SPEC)

    assert sent.url.params.multi_items() == [("states", "open"), ("limit", "5")]
    without_query = model(generated, "ListCasesRequest").model_validate({})
    assert sent_by("listCases", without_query, DEFAULTS_SPEC).url.params.multi_items() == []


def test_a_default_that_is_not_of_its_parameters_type_is_left_out(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["listCases"], DELIMITED_SPEC)
    request = model(generated, "ListCasesRequest").model_validate({"query": {}})

    sent = sent_by("listCases", request, DELIMITED_SPEC)

    assert dict(sent.url.params) == {}


WHOLE_NUMBER_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /cases/{caseKey}:
    get:
      operationId: getCase
      parameters:
        - name: caseKey
          in: path
          required: true
          schema: {type: number, multipleOf: 1, minimum: 1, maximum: 1E+22}
        - {name: page, in: query, schema: {type: number, multipleOf: 5, default: 10}}
        - {name: ratio, in: query, schema: {type: number, multipleOf: 0.5}}
        - name: ids
          in: query
          schema: {type: array, items: {type: number, multipleOf: 1}, default: [1.5]}
        - name: refs
          in: query
          schema: {type: array, items: {$ref: "#/components/schemas/Whole"}, default: [1.5]}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object}
components:
  schemas:
    Whole: {type: number, multipleOf: 1}
"""


def test_a_number_that_can_only_be_whole_is_sent_as_an_integer(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["getCase"], WHOLE_NUMBER_SPEC)
    request = model(generated, "GetCaseRequest").model_validate(
        {"path": {"case_key": 65261026703571123}, "query": {"page": 15, "ratio": 1.5}}
    )

    sent = sent_by("getCase", request, WHOLE_NUMBER_SPEC)

    assert sent.url.path == "/v3/cases/65261026703571123"
    assert dict(sent.url.params) == {"page": "15", "ratio": "1.5"}
    path_fields = model(generated, "GetCasePath").model_fields
    assert path_fields["case_key"].annotation is int
    defaulted = model(generated, "GetCaseRequest").model_validate(
        {"path": {"case_key": 7}, "query": {}}
    )
    assert dict(sent_by("getCase", defaulted, WHOLE_NUMBER_SPEC).url.params) == {"page": "10"}
    with pytest.raises(ValidationError):
        _ = model(generated, "GetCaseQuery").model_validate({"page": 12})


WRITES_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /orders:
    post:
      operationId: createOrder
      parameters:
        - {name: Request-ID, in: header, required: true, schema: {type: string}}
      requestBody:
        required: true
        content:
          application/json:
            schema: {type: object, required: [item], properties: {item: {type: string}}}
      responses:
        "200": {description: The request id was seen before, so nothing was created.}
        "201":
          description: created
          headers: {Location: {schema: {type: string}}}
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Order"}
  /orders/{orderId}:
    parameters:
      - {name: orderId, in: path, required: true, schema: {type: string}}
    get:
      operationId: getOrder
      responses:
        "200":
          description: ok
          headers: {ETag: {schema: {type: string}}}
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Order"}
    put:
      operationId: replaceOrder
      parameters:
        - {name: If-Match, in: header, required: true, schema: {type: string}}
        - {name: Request-ID, in: header, schema: {type: string}}
        - {name: X-Trace, in: header, schema: {type: string}}
      requestBody:
        required: true
        content:
          application/json:
            schema: {type: object, properties: {item: {type: string}}}
      responses:
        "204": {description: replaced}
  /orders/export:
    get:
      operationId: exportOrders
      responses:
        "200":
          description: ok
          content:
            text/csv:
              schema: {type: string}
  /orders/{orderId}/invoice:
    post:
      operationId: invoiceOrder
      parameters:
        - {name: orderId, in: path, required: true, schema: {type: string}}
      responses:
        "200":
          description: The invoice was ready.
          content:
            application/pdf:
              schema: {type: string, format: binary}
        "202":
          description: The invoice is being made.
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Order"}
  /orders/{orderId}/label:
    get:
      operationId: getLabel
      parameters:
        - {name: orderId, in: path, required: true, schema: {type: string}}
      responses:
        "200":
          description: ok
          content:
            Application/JSON:
              schema: {$ref: "#/components/schemas/Order"}
  /orders/{orderId}/receipt:
    get:
      operationId: getReceipt
      parameters:
        - {name: orderId, in: path, required: true, schema: {type: string}}
      responses:
        "200": {description: ok, content: {application/json: {}}}
  /orders/{orderId}/note:
    post:
      operationId: noteOrder
      parameters:
        - {name: orderId, in: path, required: true, schema: {type: string}}
        - {name: X-Note, in: header, schema: {}}
        - {name: X-Priority, in: header, schema: {anyOf: [{}, {type: integer}]}}
      responses:
        "204": {description: noted}
  /orders/{orderId}/tags:
    put:
      operationId: tagOrder
      parameters:
        - {name: orderId, in: path, required: true, schema: {type: string}}
        - {name: Request-ID, in: header, schema: {type: array, items: {type: string}}}
      responses:
        "204": {description: tagged}
components:
  schemas:
    Order:
      type: object
      properties: {orderId: {type: string}, item: {type: string}}
"""

WRITE_IDS = ["createOrder", "getOrder", "replaceOrder"]
TYPED_HEADERS = ["Request-ID", "if-match"]


class Order(BaseModel):
    orderId: str | None = None
    item: str | None = None


def write_operations(tmp_path: Path, operation_ids: list[str]) -> str:
    spec = tmp_path / "spec.yml"
    spec.write_text(WRITES_SPEC)
    output = tmp_path / "operations.py"
    generate_operations(
        spec_path=spec,
        operation_ids=operation_ids,
        operation_module="mcp_openapi.upstream",
        models_module="models",
        response_models=generate_response_models(
            spec_path=spec, operation_ids=operation_ids, output=tmp_path / "models.py"
        ),
        requests_module="requests",
        header_parameters=TYPED_HEADERS,
        output=output,
    )
    return output.read_text()


def answered(
    responses: list[httpx2.Response], retry_policy: RetryAfterPolicy | None = None
) -> tuple[OperationClient, list[httpx2.Request]]:
    """A client that answers each request with the next of `responses`, and the requests sent."""
    remaining = iter(responses)
    seen: list[httpx2.Request] = []

    def handler(sent: httpx2.Request) -> httpx2.Response:
        seen.append(sent)
        return next(remaining)

    http = httpx2.AsyncClient(
        base_url="https://upstream.example/v3", transport=httpx2.MockTransport(handler)
    )
    return OperationClient(load_spec(WRITES_SPEC), http, retry_policy=retry_policy), seen


CREATE_ORDER = Operation[Order | None, BaseModel](
    "createOrder", TypeAdapter(Order | None), empty_statuses=frozenset({200})
)
GET_ORDER = Operation[Order, BaseModel]("getOrder", TypeAdapter(Order))
REPLACE_ORDER = Operation[None, BaseModel]("replaceOrder", TypeAdapter(None))


class WriteRequestsFor(Protocol):
    def __call__(
        self, operation_ids: list[str], header_parameters: list[str] = ...
    ) -> ModuleType: ...


def create_order_request(requests_for: WriteRequestsFor) -> BaseModel:
    generated = requests_for(["createOrder"], ["Request-ID"])
    return model(generated, "CreateOrderRequest")(
        headers=model(generated, "CreateOrderHeaders")(request_id="req-1"),
        body=model(generated, "CreateOrderBody")(item="pen"),
    )


@pytest.fixture
def write_requests_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> WriteRequestsFor:
    def generate(
        operation_ids: list[str], header_parameters: list[str] = TYPED_HEADERS
    ) -> ModuleType:
        spec = tmp_path / "spec.yml"
        spec.write_text(WRITES_SPEC)
        output = tmp_path / "requests.py"
        generate_request_models(
            spec_path=spec,
            operation_ids=operation_ids,
            header_parameters=header_parameters,
            output=output,
        )
        module = ModuleType("generated_write_requests")
        monkeypatch.setitem(sys.modules, module.__name__, module)
        exec(compile(output.read_text(), str(output), "exec"), module.__dict__)  # noqa: S102
        return module

    return generate


def test_a_write_is_typed_with_its_json_success_response_or_none_for_an_empty_one(
    tmp_path: Path,
) -> None:
    generated = write_operations(tmp_path, ["createOrder"])

    assert (
        "CREATE_ORDER = Operation[Order | None, CreateOrderRequest](\n"
        '    "createOrder", TypeAdapter(Order | None), empty_statuses=frozenset({200})\n'
        ")\n"
    ) in generated


def test_an_operation_all_of_whose_success_responses_agree_names_no_empty_statuses(
    tmp_path: Path,
) -> None:
    generated = write_operations(tmp_path, ["getOrder", "replaceOrder"])

    assert "empty_statuses" not in generated


def test_a_bodyless_range_success_code_keeps_the_type_of_the_body(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(
        WRITES_SPEC.replace(
            '"200": {description: The request id was seen',
            '"2XX": {description: The request id was seen',
        )
    )
    output = tmp_path / "operations.py"
    generate_operations(
        spec_path=spec,
        operation_ids=["createOrder"],
        operation_module="mcp_openapi.upstream",
        models_module="models",
        response_models=generate_response_models(
            spec_path=spec, operation_ids=["createOrder"], output=tmp_path / "models.py"
        ),
        output=output,
    )

    generated = output.read_text()
    assert "empty_statuses" not in generated
    assert 'Operation[Order]("createOrder", TypeAdapter(Order))' in generated


def test_a_write_without_a_json_success_response_answers_none(tmp_path: Path) -> None:
    generated = write_operations(tmp_path, ["replaceOrder"])

    assert (
        'REPLACE_ORDER = Operation[None, ReplaceOrderRequest]("replaceOrder", TypeAdapter(None))\n'
    ) in generated
    assert "from models import" not in generated
    assert (tmp_path / "models.py").read_text().startswith("# generated by mcp_openapi.codegen")


@pytest.mark.parametrize("operation_id", ["exportOrders", "invoiceOrder"])
def test_an_operation_with_a_success_body_that_is_not_json_is_still_refused(
    tmp_path: Path, operation_id: str
) -> None:
    with pytest.raises(ValueError, match=f"{operation_id}: the 200 body is not JSON"):
        write_operations(tmp_path, [operation_id])


def test_a_json_success_body_without_a_schema_is_refused_as_having_no_model(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="getReceipt: the success response has no JSON body"):
        write_operations(tmp_path, ["getReceipt"])


def test_a_read_keeps_its_model_when_every_success_response_has_a_body(tmp_path: Path) -> None:
    generated = write_operations(tmp_path, ["getOrder"])

    assert (
        'GET_ORDER = Operation[Order, GetOrderRequest]("getOrder", TypeAdapter(Order))\n'
    ) in generated


def test_a_json_media_type_is_matched_without_case(tmp_path: Path) -> None:
    generated = write_operations(tmp_path, ["getLabel"])

    assert 'GET_LABEL = Operation[Order, GetLabelRequest]("getLabel", TypeAdapter(Order))\n' in (
        generated
    )


def test_a_create_returns_its_body_status_and_location(
    write_requests_for: WriteRequestsFor,
) -> None:
    created = httpx2.Response(
        201, json={"orderId": "o-1", "item": "pen"}, headers={"Location": "/v3/orders/o-1"}
    )
    client, seen = answered([created])

    response = asyncio.run(
        client.call_response(CREATE_ORDER, create_order_request(write_requests_for))
    )

    assert response.body == Order(orderId="o-1", item="pen")
    assert response.status_code == 201
    assert response.headers["location"] == "/v3/orders/o-1"
    assert (seen[0].method, seen[0].url.raw_path) == ("POST", b"/v3/orders")
    assert seen[0].headers["Request-ID"] == "req-1"
    assert json.loads(seen[0].content) == {"item": "pen"}


def test_an_empty_body_under_a_status_the_spec_gives_none_is_refused(
    write_requests_for: WriteRequestsFor,
) -> None:
    client, _ = answered([httpx2.Response(201)])

    with pytest.raises(UpstreamError, match="empty body with status 201"):
        asyncio.run(client.call(CREATE_ORDER, create_order_request(write_requests_for)))


def test_a_null_body_is_none_only_under_a_status_the_spec_gives_no_body(
    write_requests_for: WriteRequestsFor,
) -> None:
    client, _ = answered([httpx2.Response(200, json=None), httpx2.Response(201, content=b"null")])
    request = create_order_request(write_requests_for)

    assert asyncio.run(client.call(CREATE_ORDER, request)) is None
    with pytest.raises(UpstreamError, match="null body with status 201"):
        asyncio.run(client.call(CREATE_ORDER, request))


def test_a_body_under_a_status_the_spec_gives_one_is_parsed(
    write_requests_for: WriteRequestsFor,
) -> None:
    client, _ = answered([httpx2.Response(201, json={"orderId": "o-1"})])

    created = asyncio.run(client.call(CREATE_ORDER, create_order_request(write_requests_for)))

    assert created == Order(orderId="o-1")


def test_an_operation_without_empty_statuses_accepts_an_empty_body_wherever_its_type_does(
    write_requests_for: WriteRequestsFor,
) -> None:
    unchecked = Operation[Order | None, BaseModel]("createOrder", TypeAdapter(Order | None))
    client, _ = answered([httpx2.Response(201)])

    created = asyncio.run(client.call(unchecked, create_order_request(write_requests_for)))

    assert created is None


def test_an_untyped_call_checks_the_status_of_an_empty_body_too() -> None:
    client, _ = answered([httpx2.Response(201)])

    with pytest.raises(UpstreamError, match="empty body with status 201"):
        asyncio.run(client.call_untyped(CREATE_ORDER, **{"Request-ID": "req-1", "item": "pen"}))


def test_a_create_replayed_with_the_same_request_id_answers_none(
    write_requests_for: WriteRequestsFor,
) -> None:
    client, _ = answered([httpx2.Response(200)])

    response = asyncio.run(
        client.call_response(CREATE_ORDER, create_order_request(write_requests_for))
    )

    assert (response.body, response.status_code) == (None, 200)


def test_the_etag_of_a_read_is_sent_back_as_if_match(write_requests_for: WriteRequestsFor) -> None:
    generated = write_requests_for(["getOrder", "replaceOrder"])
    read = httpx2.Response(200, json={"orderId": "o-1"}, headers={"ETag": '"v7"'})
    client, seen = answered([read, httpx2.Response(204)])
    path = {"order_id": "o-1"}

    order = asyncio.run(
        client.call_response(GET_ORDER, model(generated, "GetOrderRequest")(path=path))
    )
    replace = model(generated, "ReplaceOrderRequest")(
        path=path,
        headers=model(generated, "ReplaceOrderHeaders")(
            if_match=order.headers["etag"], request_id="req-2"
        ),
        body={"item": "ink"},
    )
    replaced = asyncio.run(client.call(REPLACE_ORDER, replace, headers={"X-Trace": "t1"}))

    assert replaced is None
    assert (seen[1].method, seen[1].url.raw_path) == ("PUT", b"/v3/orders/o-1")
    assert seen[1].headers["If-Match"] == '"v7"'
    assert seen[1].headers["Request-ID"] == "req-2"
    assert seen[1].headers["X-Trace"] == "t1"


def test_only_the_listed_header_parameters_are_typed_and_required_ones_are_needed(
    write_requests_for: WriteRequestsFor,
) -> None:
    generated = write_requests_for(["replaceOrder"])

    assert set(model(generated, "ReplaceOrderHeaders").model_fields) == {"if_match", "request_id"}
    with pytest.raises(ValidationError) as missing:
        model(generated, "ReplaceOrderRequest")(path={"order_id": "o-1"}, body={})
    assert {error["loc"] for error in missing.value.errors()} == {("headers",)}
    with pytest.raises(ValidationError, match="if_match"):
        model(generated, "ReplaceOrderHeaders")(request_id="req-2")


def test_the_request_headers_win_over_the_headers_passed_to_the_call(
    write_requests_for: WriteRequestsFor,
) -> None:
    client, seen = answered([httpx2.Response(200)])

    asyncio.run(
        client.call(
            CREATE_ORDER,
            create_order_request(write_requests_for),
            headers={"request-id": "from-the-call"},
        )
    )

    assert seen[0].headers.get_list("Request-ID") == ["req-1"]


def test_the_headers_a_call_is_given_pass_the_allow_list_of_the_client(
    write_requests_for: WriteRequestsFor,
) -> None:
    seen: list[httpx2.Request] = []

    def handler(sent: httpx2.Request) -> httpx2.Response:
        seen.append(sent)
        return httpx2.Response(204 if sent.method == "PUT" else 200, json=None)

    http = httpx2.AsyncClient(
        base_url="https://upstream.example/v3",
        transport=httpx2.MockTransport(handler),
        headers={"X-Caller": "copied"},
        event_hooks={"request": [only_headers(frozenset(), {}, origin="https://upstream.example")]},
    )
    client = OperationClient(load_spec(WRITES_SPEC), http)

    async def run() -> None:
        request = create_order_request(write_requests_for)
        await client.call(CREATE_ORDER, request, headers={"X-Trace": "t-1"})
        await client.call_untyped(REPLACE_ORDER, orderId="o-1", **{"If-Match": "e-1"})
        await client.call_raw("GET", "/status", TypeAdapter(None), headers={"X-Trace": "t-3"})

    asyncio.run(run())

    assert [
        {name: sent.headers.get(name) for name in ("request-id", "x-trace", "if-match")}
        for sent in seen
    ] == [
        {"request-id": "req-1", "x-trace": "t-1", "if-match": None},
        {"request-id": None, "x-trace": None, "if-match": "e-1"},
        {"request-id": None, "x-trace": "t-3", "if-match": None},
    ]
    assert all("x-caller" not in sent.headers for sent in seen)


def test_header_parameters_are_left_to_the_client_unless_listed(requests_for: RequestsFor) -> None:
    generated = requests_for(["replaceOrder"], WRITES_SPEC)

    assert set(model(generated, "ReplaceOrderRequest").model_fields) == {"path", "body"}


def test_a_listed_header_that_is_not_a_single_value_gets_no_request_model(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(WRITES_SPEC)

    untyped = generate_request_models(
        spec_path=spec,
        operation_ids=["tagOrder"],
        header_parameters=["Request-ID"],
        output=tmp_path / "requests.py",
    )

    assert untyped == {"tagOrder": "the header parameter Request-ID is not a single value"}


def test_a_listed_header_whose_schema_or_branch_names_no_type_takes_text_only(
    write_requests_for: WriteRequestsFor,
) -> None:
    generated = write_requests_for(["noteOrder"], ["X-Note", "X-Priority"])
    headers = model(generated, "NoteOrderHeaders")

    sent = headers(x_note="rush", x_priority=2).model_dump(by_alias=True)
    assert sent == {"X-Note": "rush", "X-Priority": 2}
    for field in ("x_note", "x_priority"):
        with pytest.raises(ValidationError, match="Input should be a valid string"):
            headers(**{field: ["a", "b"]})


def test_a_listed_header_that_is_an_array_with_composed_constraints_gets_no_request_model(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    composed = "{type: array, items: {type: string}, allOf: [{minItems: 1}]}"
    spec.write_text(WRITES_SPEC.replace("{type: array, items: {type: string}}", composed))

    untyped = generate_request_models(
        spec_path=spec,
        operation_ids=["tagOrder"],
        header_parameters=["Request-ID"],
        output=tmp_path / "requests.py",
    )

    assert untyped == {"tagOrder": "the header parameter Request-ID is not a single value"}


def test_a_listed_header_no_operation_takes_is_refused(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(WRITES_SPEC)

    with pytest.raises(
        ValueError, match=r"no operation takes the header parameters \['If-Match'\]"
    ):
        generate_request_models(
            spec_path=spec,
            operation_ids=["createOrder"],
            header_parameters=["Request-ID", "If-Match"],
            output=tmp_path / "requests.py",
        )


@pytest.mark.parametrize(("status", "sent"), [(503, 1), (429, 2)])
def test_a_create_is_sent_again_only_when_the_upstream_turned_it_away(
    write_requests_for: WriteRequestsFor, status: int, sent: int
) -> None:
    created = httpx2.Response(201, json={"orderId": "o-1"})
    no_backoff = RetryAfterPolicy(max_attempts=3, backoff=tenacity.wait_none())
    client, seen = answered([httpx2.Response(status), created], no_backoff)

    try:
        asyncio.run(client.call(CREATE_ORDER, create_order_request(write_requests_for)))
    except UpstreamError as error:
        assert error.status_code == status

    assert len(seen) == sent
    assert {request.headers["Request-ID"] for request in seen} == {"req-1"}


def test_header_parameters_need_request_models() -> None:
    with pytest.raises(ValidationError, match="header-parameters types request models"):
        CodegenConfig.model_validate(
            {
                "spec": "spec.yml",
                "operation-ids": ["createOrder"],
                "operation-module": "mcp_openapi.upstream",
                "models-module": "models",
                "models-output": "models.py",
                "operations-output": "operations.py",
                "header-parameters": ["Request-ID"],
            }
        )


def test_code_generated_for_writes_passes_the_type_check(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(WRITES_SPEC)
    generate_request_models(
        spec_path=spec,
        operation_ids=WRITE_IDS,
        header_parameters=TYPED_HEADERS,
        output=tmp_path / "requests.py",
    )
    write_operations(tmp_path, WRITE_IDS)
    usage = [
        "from mcp_openapi.upstream import OperationClient",
        "from operations import CREATE_ORDER, REPLACE_ORDER",
        "from models import Order",
        "from requests import (",
        "    CreateOrderBody, CreateOrderHeaders, CreateOrderRequest,",
        "    ReplaceOrderBody, ReplaceOrderHeaders, ReplaceOrderPath, ReplaceOrderRequest,",
        ")",
        "",
        "",
        "async def write(upstream: OperationClient) -> tuple[Order | None, str | None]:",
        "    created = await upstream.call_response(",
        "        CREATE_ORDER,",
        "        CreateOrderRequest(",
        '            headers=CreateOrderHeaders(request_id="r"), body=CreateOrderBody(item="i")',
        "        ),",
        "    )",
        "    replaced: None = await upstream.call(",
        "        REPLACE_ORDER,",
        "        ReplaceOrderRequest(",
        '            path=ReplaceOrderPath(order_id="o"),',
        '            headers=ReplaceOrderHeaders(if_match="e"),',
        "            body=ReplaceOrderBody(),",
        "        ),",
        "    )",
        "    _ = replaced",
        '    return created.body, created.headers.get("location")',
    ]
    (tmp_path / "usage.py").write_text("\n".join([*usage, ""]))
    included = ["models.py", "requests.py", "operations.py", "usage.py"]
    (tmp_path / "pyrightconfig.json").write_text(
        json.dumps({"typeCheckingMode": "all", "include": included})
    )

    checked = subprocess.run(
        [str(Path(sys.executable).parent / "basedpyright"), "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr
