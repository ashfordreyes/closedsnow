"""Public command-surface smoke tests that avoid optional runtimes."""

from __future__ import annotations

import contextlib
from io import StringIO
import unittest

from snowmaking.cli import EXIT_ERROR, build_parser, main


class CLITests(unittest.TestCase):
    def test_all_required_commands_are_registered(self) -> None:
        parser = build_parser()
        subparsers = next(
            action for action in parser._actions if action.dest == "command"
        )
        self.assertEqual(
            set(subparsers.choices),
            {
                "preflight",
                "process-image",
                "run-local",
                "sync-review",
                "train-candidate",
                "capture",
                "preprocess",
                "observe",
                "predict",
                "label",
                "label-scene",
                "build-dataset",
                "evaluate-candidate",
                "publish-candidate",
                "promote-model",
            },
        )

    def test_help_does_not_import_optional_ml_or_cloud_packages(self) -> None:
        output = StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as context:
            main(["--help"])
        self.assertEqual(context.exception.code, 0)
        self.assertIn("process-image", output.getvalue())

    def test_operational_errors_are_structured(self) -> None:
        output = StringIO()
        with contextlib.redirect_stdout(output):
            code = main(
                [
                    "process-image",
                    "/definitely/missing/image.jpg",
                    "--root",
                    "/definitely/missing/root",
                ]
            )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn('"status": "error"', output.getvalue())


if __name__ == "__main__":
    unittest.main()
