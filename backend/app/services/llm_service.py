"""
LLM Service — Gemini 2.0 Flash (free tier at launch)
Abstracted behind this class. To swap to Claude:
  1. pip install anthropic
  2. Replace _call() with Anthropic client
  3. Update model name in config
"""
import json
import re
import google.generativeai as genai
from app.config import settings

genai.configure(api_key=settings.gemini_api_key)

SYSTEM_PROMPT = (
    "You are Analytiqa's AI data analyst engine. "
    "You are an expert statistician helping graduate researchers. "
    "Always respond with valid JSON only — no markdown, no backticks, no preamble, no explanation outside the JSON."
)


class LLMService:
    def __init__(self):
        self.model = genai.GenerativeModel(
            model_name="gemini-2.0-flash",
            system_instruction=SYSTEM_PROMPT,
        )

    async def _call(self, prompt: str) -> str:
        """Single LLM call. Swap this method to change provider."""
        response = self.model.generate_content(prompt)
        text = response.text.strip()
        # Strip any accidental markdown fences
        text = re.sub(r"^```json\s*", "", text)
        text = re.sub(r"^```\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        return text.strip()

    async def recommend_analysis(self, question: str, col_info: list, sample_rows: list) -> dict:
        prompt = f"""Given this dataset and research question, recommend the best statistical approach.

Dataset columns: {json.dumps(col_info)}
Sample rows (first 5): {json.dumps(sample_rows[:5])}
Question: "{question}"

Return JSON only:
{{
  "recommendation": "2-3 sentence explanation of the best statistical approach and why it suits this data and question",
  "analysis_type": "descriptive|regression|correlation|ttest|anova|crosstab|frequency|other"
}}"""
        result = await self._call(prompt)
        return json.loads(result)

    async def run_analysis(self, question: str, recommendation: str, col_info: list, data_rows: list) -> dict:
        prompt = f"""You are an expert statistician. Compute the actual statistical results from this dataset.

Dataset columns: {json.dumps(col_info)}
Full data ({len(data_rows)} rows): {json.dumps(data_rows)}
Question: "{question}"
Recommended approach: "{recommendation}"

Compute real statistics from the data rows. Return this exact JSON — no markdown:
{{
  "analysis_type": "descriptive|regression|correlation|ttest|anova|crosstab|frequency|other",
  "python_code": "# Complete Python code using pandas/scipy/statsmodels that performs this analysis\\nimport pandas as pd\\n...",
  "results": {{
    "summary": "One paragraph summary of key findings with specific numbers",
    "table": [["Column","Value","Note"], ["row1col1","row1col2","row1col3"]],
    "stats": {{}}
  }},
  "chart": {{
    "type": "bar|scatter|line|none",
    "data": [{{"label": "Group A", "value": 42.5}}],
    "x_key": "label",
    "y_key": "value",
    "title": "Chart title"
  }},
  "explanation": {{
    "plain_english": "2-3 sentences a non-statistician can understand. What do the numbers actually mean for this research?",
    "research_implications": "2-3 sentences on what this means for the study — limitations, next steps, what to investigate further",
    "raw_stats_note": "Technical interpretation for experienced readers — p-values, effect sizes, confidence intervals"
  }},
  "assumption_warnings": [
    {{"type": "normality|multicollinearity|outliers|missing_data|sample_size|other", "message": "Specific warning", "severity": "warning|info"}}
  ],
  "literature_keywords": "3-5 specific academic search terms e.g. logistic regression health outcomes Uganda"
}}"""
        result = await self._call(prompt)
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            match = re.search(r'\{[\s\S]*\}', result)
            if match:
                return json.loads(match.group())
            raise ValueError("LLM returned invalid JSON")

    async def answer_followup(self, question: str, analysis_context: dict, message_history: list) -> str:
        history_text = "\n".join([
            f"{m['role'].upper()}: {m['content']}" for m in message_history[-6:]
        ])
        prompt = f"""You are Analytiqa's AI analyst answering a follow-up question about a completed analysis.

Original question: "{analysis_context.get('question')}"
Analysis type: {analysis_context.get('analysis_type')}
Key results: {json.dumps(analysis_context.get('results', {}).get('stats', {}))}
Summary: {analysis_context.get('results', {}).get('summary', '')}

Conversation so far:
{history_text}

New question: "{question}"

Return JSON only:
{{
  "answer": "Your detailed answer in plain English. Be specific, cite the numbers from the analysis. If the student asks about the code, explain what specific lines do. Keep it 2-4 paragraphs."
}}"""
        result = await self._call(prompt)
        parsed = json.loads(result)
        return parsed.get("answer", result)

    async def extract_literature_keywords(self, analysis_summary: str, question: str) -> str:
        prompt = f"""Extract 4-6 specific academic search keywords from this analysis result for searching related research papers.

Analysis question: "{question}"
Summary: "{analysis_summary}"

Return JSON only:
{{"keywords": "specific academic search terms that would find related papers on PubMed/Google Scholar"}}"""
        result = await self._call(prompt)
        parsed = json.loads(result)
        return parsed.get("keywords", question)


llm_service = LLMService()
