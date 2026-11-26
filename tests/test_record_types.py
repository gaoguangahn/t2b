import unittest
from atestservice.contracts.execution import ExecutionResult


class ExecutionResultTests(unittest.TestCase):
    def test_execution_serializes_one_status(self):
        result = ExecutionResult.model_validate({"success": False, "execution_status": "unknown", "message": "timeout"})
        self.assertEqual(result.model_dump(exclude_none=True), {"status": "unknown", "message": "timeout"})
