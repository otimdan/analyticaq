"""
Literature Service — OpenAlex API
Free, no auth required, 200M+ papers.
Docs: https://docs.openalex.org
"""
import httpx
from typing import Optional


OPENALEX_BASE = "https://api.openalex.org"
USER_AGENT = "Analytiqa/1.0 (mailto:your@email.com)"


def reconstruct_abstract(inverted_index: Optional[dict]) -> str:
    """OpenAlex stores abstracts as inverted index {word: [positions]}."""
    if not inverted_index:
        return ""
    words = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            words[pos] = word
    return " ".join(words[i] for i in sorted(words.keys()))[:500]


async def fetch_literature(keywords: str, max_results: int = 5) -> list[dict]:
    """Search OpenAlex for papers matching keywords."""
    params = {
        "search": keywords,
        "per-page": max_results,
        "filter": "has_abstract:true",
        "sort": "relevance_score:desc",
        "select": "id,title,authorships,publication_year,doi,abstract_inverted_index,cited_by_count",
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{OPENALEX_BASE}/works",
            params=params,
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
        data = response.json()

    results = []
    for work in data.get("results", []):
        authors = [
            a["author"]["display_name"]
            for a in (work.get("authorships") or [])[:3]
            if a.get("author", {}).get("display_name")
        ]
        doi = work.get("doi", "")
        if doi:
            doi = doi.replace("https://doi.org/", "")

        results.append({
            "title": work.get("title") or "Untitled",
            "authors": authors,
            "abstract_snippet": reconstruct_abstract(work.get("abstract_inverted_index")),
            "doi": doi or None,
            "publication_year": work.get("publication_year"),
            "relevance_score": work.get("relevance_score"),
            "open_alex_id": work.get("id", "").replace("https://openalex.org/", ""),
            "cited_by_count": work.get("cited_by_count", 0),
        })

    return results
