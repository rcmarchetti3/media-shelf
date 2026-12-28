from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://mediashelf:mediashelf_dev@db:5432/mediashelf"
    SECRET_KEY: str = "change-me-to-a-random-256-bit-string"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REGISTRATION_INVITE_CODE: str = ""
    # Public https address of the web app. Passkeys only work there ("" = off)
    PASSKEY_ORIGIN: str = ""
    # Apple developer team that signs the iPhone app. Lets the app open this
    # site's links and use its passkeys ("" = off)
    APPLE_TEAM_ID: str = ""
    DISCOGS_TOKEN: str = ""
    TMDB_API_KEY: str = ""
    # Country for "Coming soon" release dates and streaming services (ISO 3166-1)
    WATCH_REGION: str = "US"
    GOOGLE_BOOKS_API_KEY: str = ""
    IGDB_CLIENT_ID: str = ""
    IGDB_CLIENT_SECRET: str = ""
    RAWG_API_KEY: str = ""
    # Empty SEERR_URL or SEERR_API_KEY hides the Up Next download button
    SEERR_URL: str = ""
    SEERR_API_KEY: str = ""
    # Optional: download progress for that button, read from the Sonarr/Radarr queues
    SONARR_URL: str = ""
    SONARR_API_KEY: str = ""
    RADARR_URL: str = ""
    RADARR_API_KEY: str = ""
    # The Kids section: movies and shows added there download into these folders by
    # themselves, through Seerr. Both folders empty hides the section.
    # What the apps call it until an admin picks a name in Settings
    KIDS_SHELF_NAME: str = "Kids"
    # Root folders in Sonarr/Radarr: a full path, or just the folder's own name
    KIDS_TV_FOLDER: str = ""
    KIDS_MOVIE_FOLDER: str = ""
    # Fix button for stuck downloads: "claude_code" (host helper, Rich's subscription) or "api"
    # Vinyl -> digital copy: Lidarr adds the album and SABnzbd downloads it ("" = off)
    LIDARR_URL: str = ""
    LIDARR_API_KEY: str = ""
    # Optional: names in Lidarr; empty = the root folder's defaults, else the first one
    LIDARR_ROOT_FOLDER: str = ""
    LIDARR_QUALITY_PROFILE: str = ""
    LIDARR_METADATA_PROFILE: str = ""
    # Send every owned record to Lidarr in the background (a few every 15 minutes)
    LIDARR_AUTO_REQUEST: bool = True
    FIX_PROVIDER: str = "claude_code"
    FIX_RUNNER_URL: str = ""
    FIX_RUNNER_SECRET: str = ""

    # Tuneshine album-art display on the LAN, e.g. http://192.168.4.26 ("" = off)
    TUNESHINE_URL: str = ""
    # Empty OLLAMA_URL disables AI recommendations
    OLLAMA_URL: str = ""
    OLLAMA_MODEL: str = "gemma3:12b"
    # Which model provider builds recommendations: "ollama" or "claude"
    AI_PROVIDER: str = "ollama"
    ANTHROPIC_API_KEY: str = ""
    CLAUDE_MODEL: str = "claude-opus-5-5"
    CLAUDE_EFFORT: str = "medium"
    # Saved picks older than this are rebuilt by the hourly background check
    RECOMMENDATIONS_REFRESH_HOURS: int = 24
    # Year in Review: zone for year/month boundaries; username whose year list is public ("" = off)
    # Theater suggestions near here come first (default: New York City)
    THEATERS_LAT: float = 40.7
    THEATERS_LON: float = -74.0
    YEAR_TZ: str = "America/New_York"
    PUBLIC_YEAR_USER: str = ""
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000,http://localhost:8080"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
