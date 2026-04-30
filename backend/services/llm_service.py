"""
LLM Service — abstraction layer over Fireworks AI and Gemini.
Swap provider by changing LLM_PROVIDER in .env. No other changes needed.
"""
import os
import json
import re
from typing import AsyncIterator
from openai import AsyncOpenAI

# ── Provider configs ──────────────────────────────────────────────────────────

PROVIDERS = {
    "fireworks": {
        "base_url": "https://api.fireworks.ai/inference/v1",
        "api_key_env": "FIREWORKS_API_KEY",
        "model": "accounts/fireworks/models/llama-v3p3-70b-instruct",
        "supports_streaming": True,
    },
    "gemini": {
        # Gemini via OpenAI-compatible endpoint
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
        "model": "gemini-2.0-flash",
        "supports_streaming": True,
    },
}

SYSTEM_PROMPT = """You are Analytiqa's expert AI data analyst. You help graduate students and PhD researchers 
understand their quantitative data. You are precise, pedagogical, and always explain your statistical reasoning.
You always respond with valid JSON only — no markdown fences, no backticks, no preamble or postamble."""


def get_client() -> tuple[AsyncOpenAI, str]:
    """Return (client, model_name) for the configured provider."""
    provider_name = os.getenv("LLM_PROVIDER", "fireworks").lower()
    config = PROVIDERS.get(provider_name)
    if not config:
        raise ValueError(f"Unknown LLM provider: {provider_name}. Choose 'fireworks' or 'gemini'.")

    api_key = os.getenv(config["api_key_env"])
    if not api_key:
        raise ValueError(f"Missing env var: {config['api_key_env']}")

    client = AsyncOpenAI(
        base_url=config["base_url"],
        api_key=api_key,
    )
    return client, config["model"]


def clean_json(text: str) -> str:
    """Strip markdown fences and extract JSON from LLM response."""
    text = text.strip()
    # Remove ```json ... ``` or ``` ... ```
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    # Find first { to last }
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        return text[start : end + 1]
    return text


class LLMService:
    """
    Single point of LLM interaction for Analytiqa.
    All methods call get_client() so provider can be changed at runtime via env.
    """

    async def recommend_analysis(self, question: str, column_info: list[dict], sample_rows: list[dict]) -> dict:
        """
        Given a research question and dataset metadata, recommend the best
        statistical approach and explain the reasoning.
        """
        client, model = get_client()

        prompt = f"""A graduate researcher has uploaded a dataset and asked:
"{question}"

Dataset columns:
{json.dumps(column_info, indent=2)}

Sample rows (first 5):
{json.dumps(sample_rows[:5], indent=2)}

Recommend the best statistical analysis approach. Explain clearly WHY this approach suits their data and question.

Return this JSON only:
{{
  "analysis_type": "descriptive|regression|correlation|ttest|anova|chi_square|frequency|other",
  "recommendation": "2-3 sentence plain-English recommendation explaining the approach and why it fits",
  "method_name": "e.g. Multiple Linear Regression",
  "key_variables": ["list", "of", "relevant", "column", "names"]
}}"""

        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            max_tokens=600,
            temperature=0.1,
        )
        raw = response.choices[0].message.content
        return json.loads(clean_json(raw))

    async def generate_analysis_code(
        self,
        question: str,
        recommendation: dict,
        column_info: list[dict],
        file_path: str = "/home/user/dataset.csv",
        file_type: str = "csv",
    ) -> str:
        """
        Generate Python code to run the recommended analysis.
        Code will be executed in an E2B sandbox.
        Returns a Python code string.
        """
        client, model = get_client()

        col_names = [c["name"] for c in column_info]
        num_cols = [c["name"] for c in column_info if c.get("type") == "num"]
        cat_cols = [c["name"] for c in column_info if c.get("type") == "cat"]

        read_snippet = {
            "csv": f'df = pd.read_csv("{file_path}")',
            "xlsx": f'df = pd.read_excel("{file_path}")',
            "xls": f'df = pd.read_excel("{file_path}")',
            "sav": f'import pyreadstat; df, meta = pyreadstat.read_sav("{file_path}")',
            "dta": f'import pyreadstat; df, meta = pyreadstat.read_dta("{file_path}")',
        }.get(file_type, f'df = pd.read_csv("{file_path}")')

        prompt = f"""Write complete Python code to perform this analysis.

Research question: "{question}"
Recommended approach: {json.dumps(recommendation)}
All columns: {col_names}
Numeric columns: {num_cols}
Categorical columns: {cat_cols}
File type: {file_type}

Requirements:
1. Import pandas, numpy, scipy.stats, and statsmodels as needed
2. Load data with: {read_snippet}
3. Perform the analysis rigorously
4. Print a JSON result to stdout with this exact structure:
{{
  "summary": "one paragraph summary of key statistical findings",
  "table": [["Header1","Header2",...], ["val1","val2",...], ...],
  "stats": {{"key_stat_name": value}},
  "chart": {{
    "type": "bar|scatter|histogram|none",
    "data": [{{"x": label_or_value, "y": numeric_value}}, ...],
    "x_label": "x axis label",
    "y_label": "y axis label",
    "title": "descriptive chart title"
  }},
  "assumption_warnings": [
    {{"type": "normality|outliers|multicollinearity|sample_size|missing_data", "message": "specific warning", "severity": "warning|info"}}
  ],
  "literature_keywords": "3-5 search keywords for finding related academic papers"
}}
5. Handle missing values gracefully (dropna where needed)
6. All numeric values in table must be strings (str(round(val, 4)))
7. Chart data must have at most 30 data points

Return ONLY the Python code. No explanation, no markdown.
"""
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "You are an expert Python data scientist. Return only executable Python code with no markdown or explanation."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=2000,
            temperature=0.1,
        )
        code = response.choices[0].message.content.strip()
        # Strip markdown fences if model ignores instruction
        code = re.sub(r"^```python\s*", "", code)
        code = re.sub(r"^```\s*", "", code)
        code = re.sub(r"\s*```$", "", code)
        return code

    async def generate_explanation(
        self,
        question: str,
        analysis_result: dict,
        recommendation: dict,
    ) -> dict:
        """
        Generate the three-layer explanation from raw analysis results.
        Returns {plain_english, research_implications, raw_stats_note}
        """
        client, model = get_client()

        prompt = f"""A student asked: "{question}"
The analysis ({recommendation.get('method_name', '')}) produced these results:
{json.dumps(analysis_result.get('stats', {}), indent=2)}
Summary from analysis: {analysis_result.get('summary', '')}

Write a three-layer explanation for a graduate researcher. Return JSON only:
{{
  "plain_english": "2-3 sentences a non-statistician can understand. What do the numbers actually tell us? Use plain language, avoid jargon.",
  "research_implications": "2-3 sentences on what this means for the research: what conclusions can be drawn, what limitations exist, what the researcher should do next.",
  "raw_stats_note": "1-2 sentences of precise technical interpretation for an experienced statistician — reference specific test statistics, p-values, effect sizes."
}}"""

        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            max_tokens=600,
            temperature=0.3,
        )
        raw = response.choices[0].message.content
        return json.loads(clean_json(raw))

    async def answer_followup(
        self,
        question: str,
        analysis_context: dict,
        message_history: list[dict],
    ) -> AsyncIterator[str]:
        """
        Stream a follow-up answer about a previous analysis.
        Yields text chunks for SSE streaming.
        """
        client, model = get_client()

        system = f"""You are Analytiqa's AI data analyst. The student is asking a follow-up question about their analysis.

Analysis context:
- Question asked: {analysis_context.get('question', '')}
- Method used: {analysis_context.get('method_name', '')}
- Key findings: {json.dumps(analysis_context.get('stats', {}), indent=2)}
- Plain English summary: {analysis_context.get('plain_english', '')}

Answer helpfully and educationally. Be concise (2-4 sentences). Do NOT return JSON — respond in plain conversational English."""

        messages = [{"role": "system", "content": system}]
        for msg in message_history[-6:]:  # Last 6 messages for context
            messages.append({"role": msg["role"], "content": msg["content"]})
        messages.append({"role": "user", "content": question})

        stream = await client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=400,
            temperature=0.4,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta

    def get_active_provider(self) -> str:
        return os.getenv("LLM_PROVIDER", "fireworks").lower()


# Singleton
llm = LLMService()
