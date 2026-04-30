"""
Code Execution Service — E2B Sandbox
Executes LLM-generated Python in an isolated sandbox.
Returns stdout (JSON stats), charts (base64), and errors.
"""
import base64
import json
from e2b_code_interpreter import Sandbox
from app.config import settings


class ExecutionService:
    def execute_analysis(self, code: str, dataset_bytes: bytes, filename: str) -> dict:
        """
        Run analysis code in an E2B sandbox.
        Returns: { stdout, charts, errors, success }
        """
        try:
            with Sandbox(api_key=settings.e2b_api_key, timeout=60) as sbx:
                # Upload dataset
                sbx.files.write(f"/home/user/{filename}", dataset_bytes)

                # Prepend path fix so LLM code finds the file
                wrapped_code = f"""
import warnings
warnings.filterwarnings('ignore')
import sys
import os
os.chdir('/home/user')

{code}
"""
                execution = sbx.run_code(wrapped_code)

                # Extract stdout lines
                stdout_lines = execution.logs.stdout or []
                stdout = "\n".join(stdout_lines) if isinstance(stdout_lines, list) else str(stdout_lines)

                # Extract charts (PNG results)
                charts = []
                for result in (execution.results or []):
                    if hasattr(result, 'png') and result.png:
                        charts.append(f"data:image/png;base64,{result.png}")
                    elif hasattr(result, 'jpeg') and result.jpeg:
                        charts.append(f"data:image/jpeg;base64,{result.jpeg}")

                stderr = "\n".join(execution.logs.stderr or []) if execution.logs.stderr else ""

                # Try to parse stdout as JSON for structured results
                structured = None
                if stdout.strip():
                    try:
                        # Find last JSON object in stdout
                        for line in reversed(stdout.strip().split('\n')):
                            line = line.strip()
                            if line.startswith('{') or line.startswith('['):
                                structured = json.loads(line)
                                break
                    except Exception:
                        pass

                return {
                    "success": not bool(stderr and "Error" in stderr),
                    "stdout": stdout,
                    "structured": structured,
                    "charts": charts,
                    "errors": stderr,
                }

        except Exception as e:
            return {
                "success": False,
                "stdout": "",
                "structured": None,
                "charts": [],
                "errors": str(e),
            }


execution_service = ExecutionService()
