import asyncio
import json
import subprocess
import sys
import warnings
from pathlib import Path
from types import ModuleType
from typing import Protocol, cast

import httpx2
import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from mcp_openapi.cli import CodegenConfig, main
from mcp_openapi.codegen import (
    DroppedDiscriminatorWarning,
    generate_operations,
    generate_request_models,
    generate_response_models,
)
from mcp_openapi.openapi import load_spec
from mcp_openapi.upstream import Operation, OperationClient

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


DISCRIMINATED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /sources:
    post:
      operationId: addSource
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Source"}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {caseId: {type: string}}}
  /pets:
    post:
      operationId: addPet
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                pet:
                  oneOf: [{$ref: "#/components/schemas/Cat"}, {$ref: "#/components/schemas/Dog"}]
                  discriminator: {propertyName: petType, mapping: {cat: Cat}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {caseId: {type: string}}}
components:
  schemas:
    Source:
      type: object
      required: [sourceType]
      properties: {sourceType: {type: string}, amount: {type: number}}
      discriminator:
        propertyName: sourceType
        mapping: {giftInput: "#/components/schemas/GiftSource"}
    GiftSource:
      allOf:
        - $ref: "#/components/schemas/Source"
        - {type: object, properties: {giver: {type: string}}}
    PurchaseSource:
      allOf:
        - $ref: "#/components/schemas/Source"
        - {type: object, properties: {shop: {type: string}}}
    WrappedGift:
      allOf:
        - $ref: "#/components/schemas/GiftSource"
        - {type: object, properties: {paper: {type: string}}}
    Pet:
      type: object
      properties: {petType: {type: string}, name: {type: string}}
    Cat:
      allOf:
        - $ref: "#/components/schemas/Pet"
        - {type: object, properties: {indoor: {type: boolean}}}
    Dog:
      type: object
      required: [petType]
      properties: {petType: {type: string}, bark: {type: string}}
"""


def test_a_discriminated_body_sends_the_value_its_mapping_gives(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addSource"], DISCRIMINATED_SPEC)
    request = model(generated, "AddSourceRequest").model_validate(
        {"body": {"source_type": "giftInput", "giver": "Ann", "amount": 5}}
    )

    sent = sent_by("addSource", request, DISCRIMINATED_SPEC)

    assert type(cast(object, dict(request)["body"])).__name__ == "GiftSourceInput"
    assert json.loads(sent.content) == {"sourceType": "giftInput", "giver": "Ann", "amount": 5}


def test_a_subtype_the_mapping_leaves_out_is_selected_by_its_schema_name(
    requests_for: RequestsFor,
) -> None:
    request_model = model(requests_for(["addSource"], DISCRIMINATED_SPEC), "AddSourceRequest")

    request = request_model.model_validate(
        {"body": {"source_type": "PurchaseSource", "shop": "Corner"}}
    )

    assert type(cast(object, dict(request)["body"])).__name__ == "PurchaseSourceInput"
    with pytest.raises(ValidationError, match="source_type"):
        _ = request_model.model_validate({"body": {"source_type": "PurchaseSourceInput"}})


def test_a_schema_extending_a_subtype_is_selected_by_its_own_schema_name(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addSource"], DISCRIMINATED_SPEC)
    request = model(generated, "AddSourceRequest").model_validate(
        {"body": {"source_type": "WrappedGift", "giver": "Ann", "paper": "red"}}
    )

    sent = sent_by("addSource", request, DISCRIMINATED_SPEC)

    assert json.loads(sent.content) == {"sourceType": "WrappedGift", "giver": "Ann", "paper": "red"}


def test_a_schema_discriminators_select_by_different_values_is_refused(
    requests_for: RequestsFor,
) -> None:
    selecting_cat = (
        "                  discriminator: {propertyName: petType, mapping: {cat: Cat}}\n"
    )
    other = (
        "                other:\n"
        '                  oneOf: [{$ref: "#/components/schemas/Cat"}]\n'
        "                  discriminator: {propertyName: petType, mapping: {kitty: Cat}}\n"
    )
    spec_text = DISCRIMINATED_SPEC.replace(selecting_cat, selecting_cat + other, 1)

    with pytest.raises(ValueError, match=r"Cat: discriminators select it by different petType"):
        _ = requests_for(["addPet"], spec_text)


def test_a_branch_extending_a_base_without_a_discriminator_sends_its_value(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addPet"], DISCRIMINATED_SPEC)
    request = model(generated, "AddPetRequest").model_validate(
        {"body": {"pet": {"pet_type": "cat", "indoor": True}}}
    )

    sent = sent_by("addPet", request, DISCRIMINATED_SPEC)

    assert json.loads(sent.content) == {"pet": {"petType": "cat", "indoor": True}}
    with pytest.raises(ValidationError, match="pet_type"):
        _ = model(generated, "CatInput").model_validate({"pet_type": "Cat"})


INHERITED_DISCRIMINATOR_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /animals:
    post:
      operationId: addAnimal
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf:
                - $ref: "#/components/schemas/Bird"
                - $ref: "#/components/schemas/Fish"
                - $ref: "#/components/schemas/Lizard"
              discriminator: {propertyName: kind, mapping: {bird: Bird, fish: Fish, lizard: Lizard}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /birds:
    post:
      operationId: addBird
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Bird"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /zoos:
    post:
      operationId: addZoo
      requestBody:
        required: true
        content:
          application/json:
            schema: {type: object, properties: {resident: {$ref: "#/components/schemas/Animal"}}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /plants:
    post:
      operationId: addPlant
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf: [{$ref: "#/components/schemas/Tree"}, {$ref: "#/components/schemas/Shrub"}]
              discriminator: {propertyName: kind, mapping: {tree: Tree, shrub: Shrub}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
components:
  schemas:
    Animal:
      type: object
      properties: {kind: {type: string}, name: {type: string}}
      discriminator: {propertyName: kind}
    Bird:
      allOf:
        - $ref: "#/components/schemas/Animal"
        - {type: object, properties: {wings: {type: integer}}}
    Fish:
      allOf:
        - $ref: "#/components/schemas/Animal"
        - {type: object, properties: {fins: {type: integer}}}
    Reptile:
      allOf:
        - $ref: "#/components/schemas/Animal"
        - {type: object, properties: {scales: {type: boolean}}}
      discriminator: {propertyName: kind}
    Lizard:
      allOf:
        - $ref: "#/components/schemas/Reptile"
        - {type: object, properties: {legs: {type: integer}}}
    Plant: {type: object, properties: {kind: {type: string}, name: {type: string}}}
    Tree:
      allOf:
        - $ref: "#/components/schemas/Plant"
        - {type: object, properties: {kind: {type: string, enum: [tree]}, height: {type: integer}}}
    Shrub:
      allOf:
        - $ref: "#/components/schemas/Plant"
        - {type: object, properties: {kind: {type: string, enum: [shrub]}}}
"""


NESTED_ALLOF_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /animals:
    post:
      operationId: addAnimal
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Animal"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /mutts:
    post:
      operationId: addMutt
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf: [{$ref: "#/components/schemas/Bird"}, {$ref: "#/components/schemas/Mutt"}]
              discriminator: {propertyName: kind, mapping: {bird: Bird, dog: Mutt}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /hounds:
    post:
      operationId: addHound
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf: [{$ref: "#/components/schemas/Hound"}]
              discriminator: {propertyName: kind, mapping: {dog: Hound}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /cars:
    post:
      operationId: addCar
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf: [{$ref: "#/components/schemas/Car"}]
              discriminator: {propertyName: kind, mapping: {car: Car}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /buses:
    post:
      operationId: addBus
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf: [{$ref: "#/components/schemas/Bus"}]
              discriminator: {propertyName: kind, mapping: {coach: Bus}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /notes:
    post:
      operationId: addNote
      requestBody: {$ref: "#/components/requestBodies/example"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
components:
  requestBodies:
    example:
      required: true
      content:
        application/json:
          schema:
            allOf:
              - allOf: [{$ref: "#/components/schemas/Tagged"}]
              - {type: object, required: [id], properties: {note: {type: string}}}
  schemas:
    Tagged: {type: object, properties: {id: {type: string}}}
    Vehicle: {type: object, properties: {kind: {type: string, enum: [vehicle]}}}
    Car:
      allOf:
        - $ref: "#/components/schemas/Vehicle"
        - {type: object, properties: {kind: {type: string, enum: [car]}, doors: {type: integer}}}
    Short: {type: object, properties: {kind: {type: string, maxLength: 3}}}
    Bus:
      allOf:
        - $ref: "#/components/schemas/Short"
        - {type: object, properties: {seats: {type: integer}}}
    Animal:
      type: object
      properties: {kind: {type: string}, name: {type: string}}
      discriminator: {propertyName: kind, mapping: {bird: Bird, fish: Fish}}
    Bird:
      allOf:
        - $ref: "#/components/schemas/Animal"
        - type: object
          properties:
            wings: {type: integer}
            tags:
              type: object
              additionalProperties:
                type: array
                items: {type: object, additionalProperties: {type: array, items: {type: string}}}
              default: {allOf: [{allOf: [x]}]}
    Fish:
      allOf:
        - allOf: [{$ref: "#/components/schemas/Animal"}]
        - {type: object, properties: {fins: {type: integer}}}
    Cow:
      allOf:
        - allOf: [{$ref: "#/components/schemas/Animal"}]
        - {type: object, properties: {horns: {type: integer}}}
    Mutt:
      type: object
      required: [kind]
      properties: {kind: {type: string, enum: [cat, dog], allOf: [{enum: [cat]}]}}
    Hound:
      type: object
      required: [kind]
      allOf:
        - {properties: {kind: {type: string, enum: [cat]}}}
        - {properties: {kind: {type: string, enum: [cat, dog]}}}
"""


@pytest.mark.parametrize(
    ("spec_text", "operation_ids"),
    [
        (DISCRIMINATED_SPEC, ["addSource", "addPet"]),
        (INHERITED_DISCRIMINATOR_SPEC, ["addAnimal", "addBird", "addPlant"]),
        (NESTED_ALLOF_SPEC, ["addAnimal", "addCar", "addNote"]),
    ],
)
def test_request_models_of_discriminated_bodies_pass_the_type_check(
    tmp_path: Path, spec_text: str, operation_ids: list[str]
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(spec_text)
    generate_request_models(
        spec_path=spec, operation_ids=operation_ids, output=tmp_path / "requests.py"
    )
    (tmp_path / "pyrightconfig.json").write_text(
        json.dumps({"typeCheckingMode": "all", "include": ["requests.py"]})
    )

    checked = subprocess.run(
        [str(Path(sys.executable).parent / "basedpyright"), "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr


PARTY_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /parties:
    post:
      operationId: addParty
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Party"}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/PartyList"}
  /people:
    post:
      operationId: addPerson
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                person: {$ref: "#/components/schemas/Person"}
                contact:
                  oneOf: [{$ref: "#/components/schemas/Person"}]
                  discriminator:
                    propertyName: role
                    mapping: {person: Person, robot: "#/components/schemas/Robot"}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/PartyList"}
components:
  schemas:
    PartyKind: {type: string, enum: [PERSON, FIRM]}
    Party:
      type: object
      required: [kind]
      properties: {kind: {allOf: [{$ref: "#/components/schemas/PartyKind"}]}}
      discriminator: {propertyName: kind}
    PersonParty:
      allOf:
        - $ref: "#/components/schemas/Party"
        - {type: object, properties: {name: {type: string}}}
    PartyList:
      type: array
      items:
        oneOf: [{$ref: "#/components/schemas/Person"}]
        discriminator: {propertyName: role, mapping: {human: Person}}
    Person:
      type: object
      properties: {role: {type: string}, name: {type: string}}
"""


def test_a_discriminator_whose_values_its_enum_does_not_allow_is_left_out(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addParty"], PARTY_SPEC)
    request = model(generated, "AddPartyRequest").model_validate({"body": {"kind": "FIRM"}})

    sent = sent_by("addParty", request, PARTY_SPEC)

    assert json.loads(sent.content) == {"kind": "FIRM"}
    with pytest.raises(ValidationError, match="kind"):
        _ = model(generated, "PartyInput").model_validate({"kind": "PersonParty"})


def test_a_discriminator_only_a_response_reaches_and_a_missing_target_are_ignored(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addPerson"], PARTY_SPEC)
    request = model(generated, "AddPersonRequest").model_validate(
        {"body": {"person": {"role": "person", "name": "Ann"}, "contact": {"role": "person"}}}
    )

    sent = sent_by("addPerson", request, PARTY_SPEC)

    assert json.loads(sent.content) == {
        "person": {"role": "person", "name": "Ann"},
        "contact": {"role": "person"},
    }
    with pytest.raises(ValidationError, match="role"):
        _ = model(generated, "PersonInput").model_validate({"role": "human"})


DISCRIMINATOR_EDGES_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /archive:
    post:
      operationId: addArchived
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                old:
                  readOnly: true
                  oneOf: [{$ref: "#/components/schemas/Person"}]
                  discriminator: {propertyName: role, mapping: {human: Person}}
                older:
                  readOnly: true
                  oneOf: [{$ref: "#/components/schemas/Person"}]
                  discriminator: {propertyName: role, mapping: {archived: Person}}
                person: {$ref: "#/components/schemas/Person"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /owners:
    post:
      operationId: addOwner
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Owner"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /pets:
    post:
      operationId: addPet
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Pet"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /critters:
    post:
      operationId: addCritter
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Critter"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /animals:
    post:
      operationId: addAnimal
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                animal:
                  oneOf: [{$ref: "#/components/schemas/Cat"}, {$ref: "#/components/schemas/Dog"}]
                  discriminator: {propertyName: kind, mapping: {cat: Cat, dog: Dog}}
                machine:
                  oneOf: [{$ref: "#/components/schemas/Dog"}]
                  discriminator: {propertyName: kind, mapping: {robot: Robot}}
                robot: {$ref: "#/components/schemas/Robot"}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
components:
  schemas:
    Person: {type: object, properties: {role: {type: string}, name: {type: string}}}
    Household:
      type: object
      properties:
        id: {type: string}
        pet:
          oneOf: [{$ref: "#/components/schemas/Cat"}]
          discriminator: {propertyName: kind, mapping: {cat: Cat}}
        guard:
          oneOf: [{$ref: "#/components/schemas/Dog"}]
          discriminator: {propertyName: kind, mapping: {hound: Dog}}
    Owner:
      allOf:
        - $ref: "#/components/schemas/Household"
        - {type: object, required: [id], properties: {name: {type: string}}}
    Cat: {type: object, required: [kind], properties: {kind: {type: string, enum: [cat]}}}
    Dog: {type: object, required: [kind], properties: {kind: {type: string}}}
    Robot: {type: object, required: [kind], properties: {kind: {type: string, enum: [ROBOT]}}}
    Pet:
      type: object
      properties: {kind: {type: string, readOnly: true, enum: [cat, dog]}}
      oneOf: [{$ref: "#/components/schemas/Tabby"}]
      discriminator: {propertyName: kind}
    Tabby: {type: object, properties: {kind: {type: string}, purrs: {type: boolean}}}
    Creature:
      type: object
      properties: {kind: {type: string, readOnly: true, enum: [cat, dog]}, name: {type: string}}
    Critter:
      allOf:
        - $ref: "#/components/schemas/Creature"
        - {type: object, required: [name]}
      oneOf: [{$ref: "#/components/schemas/Tabby"}]
      discriminator: {propertyName: kind}
"""


def test_a_discriminator_on_a_read_only_property_selects_nothing(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addArchived"], DISCRIMINATOR_EDGES_SPEC)
    request = model(generated, "AddArchivedRequest").model_validate(
        {"body": {"person": {"role": "guest"}}}
    )

    sent = sent_by("addArchived", request, DISCRIMINATOR_EDGES_SPEC)

    assert json.loads(sent.content) == {"person": {"role": "guest"}}


def test_a_discriminator_in_a_base_copied_in_place_sends_its_mapped_value(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addOwner"], DISCRIMINATOR_EDGES_SPEC)
    request = model(generated, "AddOwnerRequest").model_validate(
        {"body": {"id": "h1", "pet": {"kind": "cat"}}}
    )

    sent = sent_by("addOwner", request, DISCRIMINATOR_EDGES_SPEC)

    assert type(cast(object, dict(request)["body"])).__name__ == "OwnerInput"
    assert json.loads(sent.content) == {"id": "h1", "pet": {"kind": "cat"}}


def test_an_enum_on_one_branch_does_not_drop_the_value_of_another(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addAnimal"], DISCRIMINATOR_EDGES_SPEC)
    request = model(generated, "AddAnimalRequest").model_validate(
        {"body": {"animal": {"kind": "dog"}}}
    )

    sent = sent_by("addAnimal", request, DISCRIMINATOR_EDGES_SPEC)

    assert json.loads(sent.content) == {"animal": {"kind": "dog"}}
    with pytest.raises(ValidationError, match="kind"):
        _ = model(generated, "DogInput").model_validate({"kind": "Dog"})


def test_a_mapping_its_target_enum_does_not_allow_keeps_the_target_enum(
    requests_for: RequestsFor,
) -> None:
    robot = model(requests_for(["addAnimal"], DISCRIMINATOR_EDGES_SPEC), "RobotInput")

    assert robot.model_validate({"kind": "ROBOT"}).model_dump() == {"kind": "ROBOT"}
    with pytest.raises(ValidationError, match="kind"):
        _ = robot.model_validate({"kind": "robot"})


def test_a_discriminator_in_a_copied_base_is_refused_when_another_selects_by_another_value(
    requests_for: RequestsFor,
) -> None:
    with pytest.raises(ValueError, match=r"Dog: discriminators select it by different kind"):
        _ = requests_for(["addOwner", "addAnimal"], DISCRIMINATOR_EDGES_SPEC)


def test_a_read_only_discriminator_property_keeps_its_enum_when_values_are_checked(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addPet"], DISCRIMINATOR_EDGES_SPEC)
    request = model(generated, "AddPetRequest").model_validate(
        {"body": {"kind": "cat", "purrs": True}}
    )

    sent = sent_by("addPet", request, DISCRIMINATOR_EDGES_SPEC)

    assert json.loads(sent.content) == {"kind": "cat", "purrs": True}


def test_a_read_only_discriminator_property_of_a_copied_base_keeps_its_enum(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addCritter"], DISCRIMINATOR_EDGES_SPEC)
    request = model(generated, "AddCritterRequest").model_validate({"body": {"kind": "cat"}})

    sent = sent_by("addCritter", request, DISCRIMINATOR_EDGES_SPEC)

    assert json.loads(sent.content) == {"kind": "cat"}


def test_a_value_a_mapping_gives_wins_over_the_schema_name_a_base_implies(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addAnimal"], INHERITED_DISCRIMINATOR_SPEC)
    request = model(generated, "AddAnimalRequest").model_validate(
        {"body": {"kind": "lizard", "legs": 4}}
    )

    sent = sent_by("addAnimal", request, INHERITED_DISCRIMINATOR_SPEC)

    assert json.loads(sent.content) == {"kind": "lizard", "legs": 4}
    with pytest.raises(ValidationError, match="kind"):
        _ = model(generated, "FishInput").model_validate({"kind": "Fish"})


def test_a_base_sent_itself_cannot_imply_a_value_a_mapping_contradicts(
    requests_for: RequestsFor,
) -> None:
    with pytest.raises(ValueError, match=r"Bird: discriminators select it by different kind"):
        _ = requests_for(["addAnimal", "addZoo"], INHERITED_DISCRIMINATOR_SPEC)


def test_a_subtype_sent_on_its_own_requires_the_value_that_selects_it(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addAnimal", "addBird"], INHERITED_DISCRIMINATOR_SPEC)
    bird = model(generated, "BirdInput")

    sent = sent_by(
        "addBird",
        model(generated, "AddBirdRequest")(body=bird(kind="bird", wings=2)),
        INHERITED_DISCRIMINATOR_SPEC,
    )

    assert json.loads(sent.content) == {"kind": "bird", "wings": 2}
    with pytest.raises(ValidationError, match="kind"):
        _ = bird(wings=2)


def test_a_value_an_allof_part_declares_stays_required_and_is_sent(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addPlant"], INHERITED_DISCRIMINATOR_SPEC)
    tree = model(generated, "TreeInput")

    sent = sent_by(
        "addPlant",
        model(generated, "AddPlantRequest")(body=tree(kind="tree", height=12)),
        INHERITED_DISCRIMINATOR_SPEC,
    )

    assert json.loads(sent.content) == {"kind": "tree", "height": 12}
    with pytest.raises(ValidationError, match="kind"):
        _ = tree(height=12)


def test_a_base_a_nested_allof_names_is_copied_and_selects_its_subtype(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addAnimal"], NESTED_ALLOF_SPEC)
    request_model = model(generated, "AddAnimalRequest")

    fish = sent_by(
        "addAnimal",
        request_model.model_validate({"body": {"kind": "fish", "fins": 2}}),
        NESTED_ALLOF_SPEC,
    )
    cow = sent_by(
        "addAnimal",
        request_model.model_validate({"body": {"kind": "Cow", "horns": 2}}),
        NESTED_ALLOF_SPEC,
    )

    assert json.loads(fish.content) == {"kind": "fish", "fins": 2}
    assert json.loads(cow.content) == {"kind": "Cow", "horns": 2}


def test_a_mapping_an_enum_inside_an_allof_does_not_allow_is_left_out(
    requests_for: RequestsFor,
) -> None:
    mutt = model(requests_for(["addMutt"], NESTED_ALLOF_SPEC), "MuttInput")

    assert mutt.model_validate({"kind": "cat"}).model_dump() == {"kind": "cat"}


def test_an_enum_that_inherits_from_itself_is_refused(requests_for: RequestsFor) -> None:
    kind_a = '    KindA: {allOf: [{$ref: "#/components/schemas/KindB"}]}\n'
    kind_b = (
        '    KindB: {allOf: [{$ref: "#/components/schemas/KindA"}], type: string, enum: [cat]}\n'
    )
    mutt = "properties: {kind: {type: string, enum: [cat, dog], allOf: [{enum: [cat]}]}}"
    spec_text = (
        NESTED_ALLOF_SPEC.replace(mutt, 'properties: {kind: {$ref: "#/components/schemas/KindA"}}')
        + kind_a
        + kind_b
    )

    with pytest.raises(ValueError, match="inherits from itself through allOf"):
        _ = requests_for(["addMutt"], spec_text)


def test_a_mapping_one_of_several_declarations_does_not_allow_is_left_out(
    requests_for: RequestsFor,
) -> None:
    hound = model(requests_for(["addHound"], NESTED_ALLOF_SPEC), "HoundInput")

    assert hound.model_validate({"kind": "cat"}).model_dump()["kind"] == "cat"


def test_data_that_looks_like_a_nested_allof_is_kept_as_it_is(
    requests_for: RequestsFor,
) -> None:
    bird = model(requests_for(["addAnimal"], NESTED_ALLOF_SPEC), "BirdInput")

    assert bird.model_validate({"kind": "bird"}).model_dump()["tags"] == {
        "allOf": [{"allOf": ["x"]}]
    }


def test_a_subtype_declaration_overrides_the_enum_of_its_base(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addCar"], NESTED_ALLOF_SPEC)
    car = model(generated, "CarInput")

    sent = sent_by(
        "addCar",
        model(generated, "AddCarRequest")(body=car(kind="car", doors=3)),
        NESTED_ALLOF_SPEC,
    )

    assert json.loads(sent.content) == {"kind": "car", "doors": 3}
    with pytest.raises(ValidationError, match="kind"):
        _ = car(doors=3)


@pytest.mark.parametrize(
    ("bound", "allowed"),
    [("maxLength: 3", "bus"), ("minLength: 6", "minibus"), ("pattern: '^b'", "bus")],
)
def test_a_mapping_an_inherited_bound_does_not_allow_is_left_out(
    requests_for: RequestsFor, bound: str, allowed: str
) -> None:
    spec_text = NESTED_ALLOF_SPEC.replace("maxLength: 3", bound)
    bus = model(requests_for(["addBus"], spec_text), "BusInput")

    assert bus.model_validate({"kind": allowed}).model_dump()["kind"] == allowed
    with pytest.raises(ValidationError, match="kind"):
        _ = bus.model_validate({"kind": "coach"})


def test_a_pattern_python_cannot_read_does_not_leave_a_mapping_out(
    requests_for: RequestsFor,
) -> None:
    spec_text = NESTED_ALLOF_SPEC.replace("maxLength: 3", "pattern: '\\p{Ll}'")
    bus = model(requests_for(["addBus"], spec_text), "BusInput")

    assert bus.model_validate({"kind": "coach"}).model_dump()["kind"] == "coach"
    with pytest.raises(ValidationError, match="kind"):
        _ = bus.model_validate({"kind": "bus"})


FISH_RESPONSE_SPEC = NESTED_ALLOF_SPEC.replace(
    "- {type: object, properties: {fins: {type: integer}}}",
    "- {type: object, properties: {kind: {type: integer}, fins: {type: integer}}}",
).replace("{schema: {type: object}}", '{schema: {$ref: "#/components/schemas/Fish"}}')


def test_a_left_out_mapping_warns_with_its_value_and_the_schema_it_selects(
    requests_for: RequestsFor,
) -> None:
    with pytest.warns(DroppedDiscriminatorWarning, match=r"kind left out.* forbid 'coach' \(Bus\)"):
        _ = requests_for(["addBus"], NESTED_ALLOF_SPEC)


def test_a_left_out_mapping_under_a_read_only_property_does_not_warn(
    requests_for: RequestsFor,
) -> None:
    spec_text = NESTED_ALLOF_SPEC.replace(
        """            schema:
              oneOf: [{$ref: "#/components/schemas/Bus"}]
              discriminator: {propertyName: kind, mapping: {coach: Bus}}""",
        """            schema:
              type: object
              properties:
                name: {type: string}
                parked:
                  readOnly: true
                  oneOf: [{$ref: "#/components/schemas/Bus"}]
                  discriminator: {propertyName: kind, mapping: {coach: Bus}}""",
    )

    with warnings.catch_warnings():
        warnings.simplefilter("error", DroppedDiscriminatorWarning)
        _ = requests_for(["addBus"], spec_text)


def test_the_cli_prints_each_left_out_mapping_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "spec.yml").write_text(FISH_RESPONSE_SPEC)
    (tmp_path / "pyproject.toml").write_text(
        """
[tool.mcp-openapi]
spec = "spec.yml"
operation-ids = ["addAnimal", "addBus", "addMutt"]
operation-module = "mcp_openapi.upstream"
models-module = "models"
models-output = "models.py"
requests-module = "requests"
requests-output = "requests.py"
operations-output = "operations.py"
"""
    )

    main([str(tmp_path)])

    left_out = "an inline schema: discriminator kind left out, as the enum, length bounds or"
    assert capsys.readouterr().out.splitlines() == [
        f"{left_out} pattern of kind forbid 'coach' (Bus)",
        f"{left_out} pattern of kind forbid 'dog' (Mutt)",
    ]


def test_a_discriminator_that_keeps_changing_which_bases_are_written_is_refused(
    requests_for: RequestsFor,
) -> None:
    # Pinning Truck copies Cargo into it, which drops the only path to Kind. Kind unwritten no
    # longer pins Truck, which brings Cargo and Kind back.
    spec_text = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /trucks:
    post:
      operationId: addTruck
      requestBody:
        required: true
        content: {application/json: {schema: {$ref: "#/components/schemas/Truck"}}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
components:
  schemas:
    Kind:
      type: object
      properties: {kind: {type: string}}
      discriminator: {propertyName: kind, mapping: {truck: Truck}}
    Cargo:
      type: object
      properties: {kind: {$ref: "#/components/schemas/Kind"}}
    Truck:
      allOf:
        - $ref: "#/components/schemas/Cargo"
        - {type: object, properties: {wheels: {type: integer}}}
"""

    with pytest.raises(ValueError, match="keeps writing and dropping Cargo, Kind"):
        _ = requests_for(["addTruck"], spec_text)


def test_a_response_retyping_a_field_of_a_nested_allof_base_passes_the_type_check(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(FISH_RESPONSE_SPEC)
    generate_response_models(
        spec_path=spec, operation_ids=["addAnimal"], output=tmp_path / "responses.py"
    )
    (tmp_path / "pyrightconfig.json").write_text(
        json.dumps({"typeCheckingMode": "all", "include": ["responses.py"]})
    )

    checked = subprocess.run(
        [str(Path(sys.executable).parent / "basedpyright"), "--pythonpath", sys.executable],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert "class Fish(BaseModel):" in (tmp_path / "responses.py").read_text()
    assert checked.returncode == 0, checked.stdout + checked.stderr


UNWRITTEN_BASE_SPEC = """
openapi: 3.0.3
info: {title: Pets, version: "1"}
paths:
  /dogs:
    post:
      operationId: addDog
      requestBody:
        required: true
        content:
          application/json:
            schema:
              oneOf: [{$ref: "#/components/schemas/Dog"}]
              discriminator: {propertyName: kind, mapping: {dog: Dog}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
  /cats:
    post:
      operationId: addCat
      requestBody:
        required: true
        content: {application/json: {schema: {$ref: "#/components/schemas/Cat"}}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
components:
  schemas:
    Pet:
      type: object
      properties:
        kind: {type: string}
        owner:
          oneOf: [{$ref: "#/components/schemas/Person"}, {$ref: "#/components/schemas/Company"}]
          discriminator: {propertyName: ownerType, mapping: {person: Person, company: Company}}
      discriminator: {propertyName: kind, mapping: {dog: Dog, kitty: Cat}}
    Dog:
      allOf:
        - $ref: "#/components/schemas/Pet"
        - {type: object, properties: {barks: {type: boolean}}}
    Cat:
      type: object
      properties: {kind: {type: string}, purrs: {type: boolean}}
    Party: {type: object, properties: {ownerType: {type: string}}}
    Person:
      allOf:
        - $ref: "#/components/schemas/Party"
        - {type: object, properties: {name: {type: string}}}
    Company:
      allOf:
        - $ref: "#/components/schemas/Party"
        - {type: object, properties: {vat: {type: string}}}
"""


def test_a_base_no_model_writes_does_not_pin_a_schema_that_does_not_inherit_it(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addDog", "addCat"], UNWRITTEN_BASE_SPEC)
    request = model(generated, "AddCatRequest").model_validate({"body": {"kind": "tabby"}})

    sent = sent_by("addCat", request, UNWRITTEN_BASE_SPEC)

    assert json.loads(sent.content) == {"kind": "tabby"}
    assert not hasattr(generated, "PetInput")


def test_a_base_no_model_writes_does_not_pin_through_a_discriminator_on_its_allof_part(
    requests_for: RequestsFor,
) -> None:
    spec_text = UNWRITTEN_BASE_SPEC.replace(
        """      discriminator: {propertyName: kind, mapping: {dog: Dog, kitty: Cat}}
""",
        "",
    ).replace(
        """    Pet:
      type: object
""",
        """    Pet:
      allOf:
        - type: object
          discriminator: {propertyName: kind, mapping: {dog: Dog, kitty: Cat}}
""",
    )
    generated = requests_for(["addDog", "addCat"], spec_text)
    request = model(generated, "AddCatRequest").model_validate({"body": {"kind": "tabby"}})

    sent = sent_by("addCat", request, spec_text)

    assert json.loads(sent.content) == {"kind": "tabby"}


def test_a_union_inside_a_base_no_model_writes_still_pins_its_branches(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addDog"], UNWRITTEN_BASE_SPEC)
    request = model(generated, "AddDogRequest").model_validate(
        {"body": {"kind": "dog", "owner": {"owner_type": "person", "name": "Ada"}}}
    )

    sent = sent_by("addDog", request, UNWRITTEN_BASE_SPEC)

    assert json.loads(sent.content) == {
        "kind": "dog",
        "owner": {"ownerType": "person", "name": "Ada"},
    }
    assert not hasattr(generated, "PartyInput")
    with pytest.raises(ValidationError, match="owner_type"):
        _ = model(generated, "PersonInput").model_validate({"owner_type": "company"})


FOLDER_SPEC = """
openapi: 3.0.3
info: {title: Files, version: "1"}
paths:
  /folders:
    post:
      operationId: addFolder
      requestBody:
        required: true
        content: {application/json: {schema: {$ref: "#/components/schemas/Folder"}}}
      responses:
        "200": {description: ok, content: {application/json: {schema: {type: object}}}}
components:
  schemas:
    Node:
      type: object
      properties:
        type: {type: string}
        child:
          oneOf: [{$ref: "#/components/schemas/File"}]
          discriminator: {propertyName: type, mapping: {file: File}}
    Item:
      type: object
      properties:
        type: {type: string}
        parent:
          oneOf: [{$ref: "#/components/schemas/Folder"}]
          discriminator: {propertyName: type, mapping: {folder: Folder}}
    File:
      allOf:
        - $ref: "#/components/schemas/Item"
        - {type: object, properties: {size: {type: integer}}}
    Folder:
      allOf:
        - $ref: "#/components/schemas/Node"
        - {type: object, properties: {name: {type: string}}}
"""


def test_bases_whose_unions_select_each_others_subtypes_settle(
    requests_for: RequestsFor,
) -> None:
    generated = requests_for(["addFolder"], FOLDER_SPEC)
    request = model(generated, "AddFolderRequest").model_validate(
        {"body": {"type": "folder", "name": "docs", "child": {"type": "file", "size": 3}}}
    )

    sent = sent_by("addFolder", request, FOLDER_SPEC)

    assert json.loads(sent.content) == {
        "type": "folder",
        "name": "docs",
        "child": {"type": "file", "size": 3},
    }
