from __future__ import annotations

import importlib
import sys
import unittest


class WorkflowImportTests(unittest.TestCase):
    def test_import_workflow_does_not_eagerly_load_research(self) -> None:
        sys.modules.pop("workflow.research", None)
        sys.modules.pop("workflow", None)

        importlib.import_module("workflow")

        self.assertIn("workflow", sys.modules)
        self.assertNotIn("workflow.research", sys.modules)


if __name__ == "__main__":
    unittest.main()
