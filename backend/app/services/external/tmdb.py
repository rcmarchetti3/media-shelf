from app.config import settings

from .base import BaseAPIClient

IMAGE_BASE = "https://image.tmdb.org/t/p/w500"


def _movie_result(item: dict) -> dict:
    poster = item.get("poster_path", "")
    return {
        "external_id": str(item.get("id", "")),
        "title": item.get("title", ""),
        "subtitle": (item.get("release_date", ""))[:4],
        "image_url": f"{IMAGE_BASE}{poster}" if poster else "",
        "media_type": "movie",
        "year": (item.get("release_date", ""))[:4],
        "metadata": {
            "tmdb_id": item.get("id"),
            "overview": item.get("overview", ""),
            "release_date": item.get("release_date", ""),
            "vote_average": item.get("vote_average", 0),
            "genre_ids": item.get("genre_ids", []),
        },
    }


def _show_result(item: dict) -> dict:
    poster = item.get("poster_path", "")
    return {
        "external_id": str(item.get("id", "")),
        "title": item.get("name", ""),
        "subtitle": (item.get("first_air_date", ""))[:4],
        "image_url": f"{IMAGE_BASE}{poster}" if poster else "",
        "media_type": "show",
        "year": (item.get("first_air_date", ""))[:4],
        "metadata": {
            "tmdb_id": item.get("id"),
            "overview": item.get("overview", ""),
            "first_air_date": item.get("first_air_date", ""),
            "vote_average": item.get("vote_average", 0),
            "genre_ids": item.get("genre_ids", []),
        },
    }


def _movie_details(data: dict) -> dict:
    poster = data.get("poster_path", "")
    backdrop = data.get("backdrop_path", "")
    credits = data.get("credits", {})

    director = next(
        (c.get("name", "") for c in credits.get("crew", []) if c.get("job") == "Director"),
        "",
    )
    cast = [
        {"name": c.get("name", ""), "character": c.get("character", "")}
        for c in credits.get("cast", [])[:10]
    ]
    genres = [g.get("name", "") for g in data.get("genres", [])]

    return {
        "external_id": str(data.get("id", "")),
        "title": data.get("title", ""),
        "image_url": f"{IMAGE_BASE}{poster}" if poster else "",
        "media_type": "movie",
        "metadata": {
            "tmdb_id": data.get("id"),
            "overview": data.get("overview", ""),
            "release_date": data.get("release_date", ""),
            "runtime": data.get("runtime"),
            "genres": genres,
            "director": director,
            "cast": cast,
            "vote_average": data.get("vote_average", 0),
            "backdrop_url": f"{IMAGE_BASE}{backdrop}" if backdrop else "",
            "budget": data.get("budget", 0),
            "revenue": data.get("revenue", 0),
            "tagline": data.get("tagline", ""),
        },
    }


def _show_details(data: dict) -> dict:
    poster = data.get("poster_path", "")
    backdrop = data.get("backdrop_path", "")
    genres = [g.get("name", "") for g in data.get("genres", [])]
    networks = [n.get("name", "") for n in data.get("networks", [])]
    credits = data.get("credits", {})
    cast = [
        {"name": c.get("name", ""), "character": c.get("character", "")}
        for c in credits.get("cast", [])[:10]
    ]

    return {
        "external_id": str(data.get("id", "")),
        "title": data.get("name", ""),
        "image_url": f"{IMAGE_BASE}{poster}" if poster else "",
        "media_type": "show",
        "metadata": {
            "tmdb_id": data.get("id"),
            "overview": data.get("overview", ""),
            "first_air_date": data.get("first_air_date", ""),
            "status": data.get("status", ""),
            "genres": genres,
            "networks": networks,
            "seasons_count": data.get("number_of_seasons", 0),
            "episodes_count": data.get("number_of_episodes", 0),
            "vote_average": data.get("vote_average", 0),
            "backdrop_url": f"{IMAGE_BASE}{backdrop}" if backdrop else "",
            "cast": cast,
        },
    }


def _signals(data: dict) -> dict:
    """What a title has in common with others, for matching it to someone's taste.
    ``makers``: directors or creators. Movies and shows file keywords differently."""
    credits = data.get("credits") or {}
    keywords = data.get("keywords") or {}
    makers = [c.get("name") for c in credits.get("crew", []) if c.get("job") == "Director"]
    makers += [c.get("name") for c in data.get("created_by") or []]
    return {
        "makers": [n for n in makers if n],
        "cast": [c["name"] for c in credits.get("cast", [])[:6] if c.get("name")],
        "keywords": [k["name"] for k in keywords.get("keywords") or keywords.get("results") or [] if k.get("name")],
        "language": data.get("original_language") or "",
    }


class TMDBClient(BaseAPIClient):
    def __init__(self, rate_limit: float = 0.25):  # ~40 req/10sec
        super().__init__(
            base_url="https://api.themoviedb.org/3",
            rate_limit=rate_limit,
        )

    @property
    def is_configured(self) -> bool:
        return bool(settings.TMDB_API_KEY)

    def _params(self, extra: dict | None = None) -> dict:
        params = {"api_key": settings.TMDB_API_KEY}
        if extra:
            params.update(extra)
        return params

    async def search_movies(self, query: str, page: int = 1) -> dict:
        data = await self.get(
            "/search/movie",
            params=self._params({"query": query, "page": page}),
        )

        results = [_movie_result(item) for item in data.get("results", [])]

        return {
            "results": results,
            "total": data.get("total_results", 0),
            "page": data.get("page", 1),
            "total_pages": data.get("total_pages", 1),
        }

    async def search_shows(self, query: str, page: int = 1) -> dict:
        data = await self.get(
            "/search/tv",
            params=self._params({"query": query, "page": page}),
        )

        results = [_show_result(item) for item in data.get("results", [])]

        return {
            "results": results,
            "total": data.get("total_results", 0),
            "page": data.get("page", 1),
            "total_pages": data.get("total_pages", 1),
        }

    async def recommendations(self, media_type: str, tmdb_id: int | str) -> list[dict]:
        """TMDB's own "people who liked this also liked" list for a movie or show."""
        kind, to_result = ("movie", _movie_result) if media_type == "movie" else ("tv", _show_result)
        data = await self.get(f"/{kind}/{tmdb_id}/recommendations", params=self._params())
        return [to_result(item) for item in data.get("results", [])]

    async def get_movie(self, movie_id: str) -> dict:
        data = await self.get(
            f"/movie/{movie_id}",
            params=self._params({"append_to_response": "credits"}),
        )
        return _movie_details(data)

    async def get_show(self, show_id: str) -> dict:
        data = await self.get(
            f"/tv/{show_id}",
            params=self._params({"append_to_response": "credits"}),
        )
        return _show_details(data)

    # --- Coming soon (services/upcoming.py) ---

    async def company_ids(self, name: str) -> list[int]:
        """Every company with exactly this name; TMDB often lists one per country."""
        data = await self.get("/search/company", params=self._params({"query": name}))
        wanted = name.casefold()
        return [c["id"] for c in data.get("results", []) if (c.get("name") or "").casefold() == wanted]

    async def discover(self, media_type: str, filters: dict) -> list[str]:
        """TMDB ids matching the filters, most popular first."""
        kind = "movie" if media_type == "movie" else "tv"
        params = {"include_adult": "false", "sort_by": "popularity.desc", **filters}
        data = await self.get(f"/discover/{kind}", params=self._params(params))
        return [str(r["id"]) for r in data.get("results", []) if r.get("id")]

    async def movie_with_releases(self, movie_id: str) -> tuple[dict, list[dict]]:
        """Details, plus every country's dated releases (theaters, digital, TV)."""
        data = await self.get(
            f"/movie/{movie_id}",
            params=self._params({"append_to_response": "credits,keywords,release_dates"}),
        )
        return {**_movie_details(data), "signals": _signals(data)}, (data.get("release_dates") or {}).get("results", [])

    async def show_with_seasons(self, show_id: str) -> tuple[dict, list[dict]]:
        """Details, plus each season's number and premiere date."""
        data = await self.get(
            f"/tv/{show_id}",
            params=self._params({"append_to_response": "credits,keywords"}),
        )
        seasons = list(data.get("seasons") or [])
        upcoming = data.get("next_episode_to_air") or {}
        if upcoming.get("episode_number") == 1:
            # Often dated before the season itself is
            seasons.append({"season_number": upcoming.get("season_number"), "air_date": upcoming.get("air_date")})
        return {**_show_details(data), "signals": _signals(data)}, seasons


tmdb_client = TMDBClient()
