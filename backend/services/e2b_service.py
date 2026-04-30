"""
E2B Sandbox Service — executes LLM-generated Python code in an isolated sandbox.
Handles file upload, code execution, result extraction, and chart capture.
"""
import os
import json
import base64
import re
from dataclasses import dataclass
from e2b_code_interpreter import Sandbox


@dataclass
class ExecutionResult:
    stdout: str
    stderr: str
    charts: list[str]  # base64 PNG strings
    parsed: dict | None
    error: str | None


class E2BService:
    """
    Wraps E2B code interpreter for Analytiqa's analysis pipeline.
    Each analysis gets a fresh sandbox (auto-destroyed after execution).
    """

    def _get_api_key(self) -> str:
        key = os.getenv("E2B_API_KEY")
        if not key:
            raise ValueError("E2B_API_KEY not set in environment")
        return key

    async def execute_analysis(
        self,
        code: str,
        file_bytes: bytes,
        file_name: str,
    ) -> ExecutionResult:
        """
        Upload dataset file to E2B sandbox and execute analysis code.
        Returns parsed JSON result, charts as base64, and any errors.
        """
        api_key = self._get_api_key()

        try:
            with Sandbox(api_key=api_key) as sbx:
                # Upload the dataset file
                ext = file_name.rsplit(".", 1)[-1].lower()
                remote_path = f"/home/user/dataset.{ext}"
                sbx.files.write(remote_path, file_bytes)

                # Install pyreadstat if needed for SPSS/Stata
                if ext in ("sav", "dta"):
                    sbx.commands.run("pip install pyreadstat -q")

                # Execute the analysis code
                execution = sbx.run_code(code)

                stdout = "\n".join(execution.logs.stdout) if execution.logs.stdout else ""
                stderr = "\n".join(execution.logs.stderr) if execution.logs.stderr else ""

                # Extract base64 charts from rich results
                charts = []
                for result in execution.results:
                    if hasattr(result, "png") and result.png:
                        charts.append(result.png)  # already base64
                    elif hasattr(result, "jpeg") and result.jpeg:
                        charts.append(result.jpeg)

                # Parse JSON from stdout
                parsed = self._extract_json(stdout)

                return ExecutionResult(
                    stdout=stdout,
                    stderr=stderr,
                    charts=charts,
                    parsed=parsed,
                    error=None,
                )

        except Exception as e:
            return ExecutionResult(
                stdout="",
                stderr=str(e),
                charts=[],
                parsed=None,
                error=str(e),
            )

    def _extract_json(self, text: str) -> dict | None:
        """Extract the last valid JSON object from stdout."""
        if not text:
            return None
        # Try to find JSON block
        matches = list(re.finditer(r"\{[\s\S]*\}", text))
        for match in reversed(matches):
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                continue
        return None

    def validate_code(self, code: str) -> tuple[bool, str]:
        """
        Basic safety check on generated code.
        Blocks obviously dangerous operations.
        """
        dangerous = [
            "import subprocess",
            "import os",
            "__import__",
            "eval(",
            "exec(",
            "open(",
            "socket",
            "urllib",
            "requests",
            "shutil",
        ]
        for pattern in dangerous:
            if pattern in code:
                return False, f"Blocked pattern: {pattern}"
        return True, ""


# Singleton
e2b = E2BService()
