import unittest
from typing import Any
from unittest.mock import patch

from pydantic import BaseModel, ConfigDict

from atestservice.explore_case.tools import Drag, Tap, TOOLS
from atestservice.llm.schema import ModelSchemaError, strict_schema, strict_tool, validate_strict_schema


class SchemaTests(unittest.TestCase):
    def test_explore_tools_have_valid_wire_schemas(self):
        for tool in TOOLS.values():
            with self.subTest(tool=tool.__name__):
                validate_strict_schema(strict_tool(tool)["function"]["parameters"])

    def test_required_and_additional_properties_failures_are_detected_recursively(self):
        wire = strict_schema(Drag)
        wire["required"].append("parameters")
        with self.assertRaisesRegex(ModelSchemaError, "required"):
            validate_strict_schema(wire)
        wire = strict_schema(Drag)
        wire["properties"]["start"]["additionalProperties"] = True
        with self.assertRaisesRegex(ModelSchemaError, "additionalProperties"):
            validate_strict_schema(wire)

    def test_nullable_fields_required_and_defaults_removed_without_losing_null(self):
        wire = strict_schema(Tap)
        self.assertEqual(set(wire["required"]), set(wire["properties"]))
        element = wire["properties"]["element"]
        self.assertNotIn("default", element)
        self.assertIn({"type": "null"}, element["anyOf"])

    def test_extra_required_and_unsupported_tuple_contract_fail_before_sdk(self):
        class Broken(BaseModel):
            model_config = ConfigDict(json_schema_extra={"required": ["invented"]})
            value: str
        with self.assertRaisesRegex(ModelSchemaError, "undeclared"):
            strict_schema(Broken)
        class TupleContract(BaseModel):
            point: tuple[int, int]
        with self.assertRaisesRegex(ModelSchemaError, "prefixItems"):
            strict_schema(TupleContract)

    def test_untyped_values_are_not_silently_passed_to_provider(self):
        class Untyped(BaseModel):
            value: Any
        with self.assertRaisesRegex(ModelSchemaError, "untyped"):
            strict_schema(Untyped)

    def test_repeated_reference_is_expanded_independently(self):
        class Child(BaseModel):
            value: str
        class Pair(BaseModel):
            first: Child
            second: Child
        wire = strict_schema(Pair)
        wire["properties"]["first"]["properties"]["value"]["description"] = "first only"
        self.assertNotIn("description", wire["properties"]["second"]["properties"]["value"])

    def test_recursive_reference_fails_locally_instead_of_sending_a_truncated_schema(self):
        class Node(BaseModel):
            children: list["Node"]
        with self.assertRaisesRegex(ModelSchemaError, "recursive"):
            strict_schema(Node)

    def test_unknown_reference_is_reported_before_http(self):
        class MissingReference(BaseModel):
            pass
        broken = {"type": "object", "properties": {"child": {"$ref": "#/$defs/Unknown"}}}
        with patch.object(MissingReference, "model_json_schema", return_value=broken), self.assertRaisesRegex(ModelSchemaError, "unknown schema reference"):
            strict_schema(MissingReference)
