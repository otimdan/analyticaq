"""
Literature Service — fetches relevant academic papers from OpenAlex.
Free API, no auth required. Returns structured paper metadata.
"""
import httpx
import re
from dataclasses import dataclass


@dataclass
class Paper:
    title: str
    authors: list[str]
    abstract: str
    doi: str | None
    year: int | None
    openalex_id: str


class LiteratureService:

    BASE_URL = "https://api.openalex.org/works"
    HEADERS = {"User-Agent": "Analytiqa/0.1 (research tool; contact@analytiqa.app)"}

    async def search(self, keywords: str, n: int = 5) -> list[Paper]:
        """
        Search OpenAlex for papers matching the keywords.
        Returns up to n papers sorted by relevance.
        """
        # Clean keywords — strip special chars
        query = re.sub(r"[^\w\s]", " ", keywords).strip()
        if not query:
            return []

        params = {
            "search": query,
            "per-page": n,
            "filter": "has_abstract:true",
            "sort": "relevance_score:desc",
            "select": "id,title,authorships,abstract_inverted_index,doi,publication_year",
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(self.BASE_URL, params=params, headers=self.HEADERS)
                res.raise_for_status()
                data = res.json()
        except Exception:
            return []

        papers = []
        for work in data.get("results", []):
            abstract = self._reconstruct_abstract(work.get("abstract_inverted_index"))
            authors = [
                a["author"]["display_name"]
                for a in (work.get("authorships") or [])[:3]
                if a.get("author") and a["author"].get("display_name")
            ]
            doi = work.get("doi", "")
            if doi:
                doi = doi.replace("https://doi.org/", "")

            papers.append(
                Paper(
                    title=work.get("title") or "Untitled",
                    authors=authors,
                    abstract=abstract[:400] if abstract else "",
                    doi=doi or None,
                    year=work.get("publication_year"),
                    openalex_id=work.get("id", ""),
                )
            )

        return papers

    def _reconstruct_abstract(self, inverted_index: dict | None) -> str:
        """Reconstruct abstract text from OpenAlex inverted index format."""
        if not inverted_index:
            return ""
        words: list[str] = []
        for word, positions in inverted_index.items():
            for pos in positions:
                while len(words) <= pos:
                    words.append("")
                words[pos] = word
        return " ".join(w for w in words if w)


# Singleton
literature = LiteratureService()
