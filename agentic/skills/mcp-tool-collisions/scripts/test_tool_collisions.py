import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import tool_collisions as tc


def tool(name, description="", /, **parameters):
    return {
        "name": name,
        "description": description,
        "inputSchema": {"type": "object", "properties": parameters},
    }


def write_service(
    root, service, tools, snapshot="tool_surface.generated.json", python=True
):
    tests = root / "services" / service / "tests"
    tests.mkdir(parents=True)
    if python:
        (root / "services" / service / "pyproject.toml").write_text("")
    if tools is not None:
        (tests / snapshot).write_text(json.dumps(tools))


class CollisionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "services").mkdir()

    def run_report(self, threshold=0.25):
        return tc.build_report(tc.collect(self.root), threshold)

    def run_main(self, *extra):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = tc.main(["--root", str(self.root), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_normalises_case_separators_and_verbs(self):
        self.assertEqual(
            tc.normalise_name("fetchCompanies"), tc.normalise_name("search-company")
        )
        self.assertEqual(tc.normalise_name("list_the_orders"), "get_order")
        self.assertNotEqual(
            tc.normalise_name("get_case"), tc.normalise_name("get_case_audit")
        )

    def test_reports_identical_names_across_services(self):
        write_service(self.root, "a-mcp", [tool("get_case"), tool("get_case_two")])
        write_service(self.root, "b-mcp", [tool("get_case")])
        report = self.run_report()
        self.assertEqual(
            report["identical_names"],
            [{"name": "get_case", "services": ["a-mcp", "b-mcp"]}],
        )

    def test_same_name_inside_one_service_is_not_a_collision(self):
        write_service(self.root, "a-mcp", [tool("get_case"), tool("get_case")])
        self.assertEqual(self.run_report()["identical_names"], [])

    def test_reports_near_identical_names(self):
        write_service(self.root, "a-mcp", [tool("find_company")])
        write_service(self.root, "b-mcp", [tool("searchCompanies")])
        write_service(self.root, "c-mcp", [tool("get_order")])
        near = self.run_report()["near_identical_names"]
        self.assertEqual(
            near,
            [
                {
                    "normalised": "get_company",
                    "tools": ["a-mcp/find_company", "b-mcp/searchCompanies"],
                }
            ],
        )

    def test_identical_names_are_not_also_near_identical(self):
        write_service(self.root, "a-mcp", [tool("get_case")])
        write_service(self.root, "b-mcp", [tool("get_case")])
        self.assertEqual(self.run_report()["near_identical_names"], [])

    def test_reports_similar_descriptions_with_different_names(self):
        text = "Returns the beneficial owners of a company with ownership percentages and filing dates"
        write_service(
            self.root,
            "a-mcp",
            [tool("owners_of", text), tool("ping", "Checks the server is alive")],
        )
        write_service(self.root, "b-mcp", [tool("holders_of", text + " and sources")])
        pairs = [item["tools"] for item in self.run_report(0.8)["similar_descriptions"]]
        self.assertEqual(pairs, [["a-mcp/owners_of", "b-mcp/holders_of"]])

    def test_dissimilar_descriptions_are_not_reported(self):
        write_service(self.root, "a-mcp", [tool("ping", "Checks the server is alive")])
        write_service(
            self.root,
            "b-mcp",
            [tool("export", "Writes the portable configuration archive")],
        )
        self.assertEqual(self.run_report()["similar_descriptions"], [])

    def test_reports_parameter_type_conflict(self):
        write_service(
            self.root,
            "a-mcp",
            [tool("x", "d", id={"type": "integer", "description": "case id"})],
        )
        write_service(
            self.root,
            "b-mcp",
            [tool("y", "d", id={"type": "string", "description": "case id"})],
        )
        conflicts = self.run_report()["parameter_conflicts"]
        self.assertEqual(
            [(c["parameter"], c["kind"]) for c in conflicts], [("id", "type")]
        )
        self.assertEqual(
            conflicts[0]["services"], {"a-mcp": ["integer"], "b-mcp": ["string"]}
        )

    def test_optional_null_union_keeps_the_real_type(self):
        optional = {
            "anyOf": [{"type": "string"}, {"type": "null"}],
            "description": "case id",
        }
        write_service(self.root, "a-mcp", [tool("x", "d", id=optional)])
        write_service(
            self.root,
            "b-mcp",
            [tool("y", "d", id={"type": "string", "description": "case id"})],
        )
        self.assertEqual(self.run_report()["parameter_conflicts"], [])

    def test_reports_parameter_meaning_conflict(self):
        write_service(
            self.root,
            "a-mcp",
            [
                tool(
                    "x",
                    "d",
                    name={
                        "type": "string",
                        "description": "Company legal name to search",
                    },
                )
            ],
        )
        write_service(
            self.root,
            "b-mcp",
            [
                tool(
                    "y",
                    "d",
                    name={
                        "type": "string",
                        "description": "Display label for the space",
                    },
                )
            ],
        )
        conflicts = self.run_report()["parameter_conflicts"]
        self.assertEqual(
            [(c["parameter"], c["kind"]) for c in conflicts], [("name", "meaning")]
        )

    def test_same_meaning_is_not_a_conflict(self):
        description = {"type": "string", "description": "Company legal name to search"}
        write_service(self.root, "a-mcp", [tool("x", "d", name=description)])
        write_service(self.root, "b-mcp", [tool("y", "d", name=description)])
        self.assertEqual(self.run_report()["parameter_conflicts"], [])

    def test_pagination_names_skip_the_meaning_check_but_not_the_type_check(self):
        write_service(
            self.root,
            "a-mcp",
            [
                tool(
                    "x",
                    "d",
                    limit={"type": "integer", "description": "Rows per page max"},
                )
            ],
        )
        write_service(
            self.root,
            "b-mcp",
            [
                tool(
                    "y",
                    "d",
                    limit={
                        "type": "integer",
                        "description": "Result cap, newest first",
                    },
                )
            ],
        )
        write_service(
            self.root,
            "c-mcp",
            [tool("z", "d", limit={"type": "string", "description": "Result cap"})],
        )
        kinds = {
            (c["parameter"], c["kind"])
            for c in self.run_report()["parameter_conflicts"]
        }
        self.assertEqual(kinds, {("limit", "type")})

    def test_resolves_local_refs(self):
        schema = {
            "type": "object",
            "$defs": {"Id": {"type": "integer"}},
            "properties": {"id": {"$ref": "#/$defs/Id"}},
        }
        self.assertEqual(tc._describe_parameters(schema)["id"]["types"], ["integer"])

    def test_names_services_it_could_not_cover(self):
        write_service(self.root, "a-mcp", [tool("x")])
        write_service(self.root, "missing-mcp", None)
        write_service(self.root, "empty-mcp", [])
        write_service(self.root, "ts-service", None, python=False)
        report = self.run_report()
        self.assertEqual(report["services_covered"], ["a-mcp"])
        self.assertEqual(
            {
                (item["service"], item["language"], item["reason"])
                for item in report["services_not_covered"]
            },
            {
                ("missing-mcp", "python", "no tool surface snapshot"),
                ("empty-mcp", "python", "snapshot lists no tools"),
                ("ts-service", "other", "no tool surface snapshot"),
            },
        )

    def test_reads_the_renamed_snapshot_and_prefers_it(self):
        write_service(self.root, "a-mcp", [tool("old_name")])
        renamed = self.root / "services" / "a-mcp" / "tests" / "surface.generated.json"
        renamed.write_text(json.dumps({"version": 2, "tools": [tool("new_name")]}))
        self.assertEqual([t.name for t in tc.collect(self.root).tools], ["new_name"])

    def test_report_is_deterministic(self):
        write_service(
            self.root,
            "b-mcp",
            [tool("get_case", "Get a case"), tool("find_x", "Find x")],
        )
        write_service(
            self.root,
            "a-mcp",
            [tool("get_case", "Get a case"), tool("search_x", "Find x")],
        )
        first = json.dumps(self.run_report(), sort_keys=True)
        self.assertEqual(first, json.dumps(self.run_report(), sort_keys=True))
        self.assertEqual(self.run_report()["services_covered"], ["a-mcp", "b-mcp"])

    def test_exit_code_is_one_only_for_identical_names(self):
        write_service(self.root, "a-mcp", [tool("find_company"), tool("get_case")])
        write_service(self.root, "b-mcp", [tool("search_companies")])
        self.assertEqual(self.run_main()[0], 0)
        write_service(self.root, "c-mcp", [tool("get_case")])
        self.assertEqual(self.run_main()[0], 1)

    def test_json_output_parses(self):
        write_service(self.root, "a-mcp", [tool("x")])
        code, out, _ = self.run_main("--format", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["services_covered"], ["a-mcp"])

    def test_text_output_names_uncovered_services(self):
        write_service(self.root, "a-mcp", [tool("x")])
        write_service(self.root, "kb-mcp", None)
        self.assertIn("kb-mcp (python): no tool surface snapshot", self.run_main()[1])

    def test_unreadable_snapshot_exits_two(self):
        write_service(self.root, "a-mcp", [])
        (
            self.root / "services" / "a-mcp" / "tests" / "tool_surface.generated.json"
        ).write_text("{not json")
        code, _, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("tool_surface.generated.json", err)


if __name__ == "__main__":
    unittest.main()
