"""Downloads for the child's section: into the child's own Plex folders, or not at all.

Sonarr and Radarr hold a title once, in one folder. So a title that's already in the
main library is reported as "elsewhere" rather than requested again, and a request is
never sent without the child's folder on it.
"""

from pathlib import PurePosixPath

from app.config import settings
from app.services.external.arr import ArrClient, ArrError, LibraryEntry, Progress
from app.services.external.seerr import SeerrClient, SeerrDuplicate, SeerrError, folder_matches

# User.preferences key for what this admin calls the section
PREF_KEY = "kids_shelf_name"
DOWNLOADABLE_TYPES = ("movie", "show")


class KidsDownloadError(Exception):
    """The download wasn't started; the message is for the person."""


def shelf_enabled() -> bool:
    return bool(settings.KIDS_TV_FOLDER or settings.KIDS_MOVIE_FOLDER)


def shelf_name(preferences: dict | None) -> str:
    return (preferences or {}).get(PREF_KEY) or settings.KIDS_SHELF_NAME.strip() or "Kids"


def folder_for(media_type: str) -> str:
    return settings.KIDS_TV_FOLDER if media_type == "show" else settings.KIDS_MOVIE_FOLDER


def in_folder(path: str, wanted: str) -> bool:
    """Does this series or movie folder sit inside the wanted root folder?"""
    return any(folder_matches(str(parent), wanted) for parent in PurePosixPath(path).parents)


def state_of(
    media_type: str, entry: LibraryEntry | None, progress: Progress | None
) -> str | None:
    """Where a title stands going by Sonarr/Radarr; None when they don't have it."""
    if entry is None:
        return None
    if not in_folder(entry.path, folder_for(media_type)):
        return "elsewhere"
    if progress is not None:
        return "stuck" if progress.stuck else "downloading"
    return "available" if entry.has_files else "requested"


async def request_download(
    media_type: str, tmdb_id: str, seerr: SeerrClient, arr: ArrClient
) -> str:
    """Send one title to the child's folder. Returns its new state."""
    service = arr.kind.capitalize()
    wanted = folder_for(media_type)
    if not (seerr.is_configured and arr.is_configured and wanted):
        raise KidsDownloadError(f"Downloads need Seerr, {service} and a folder set up in MediaShelf")
    try:
        state = state_of(media_type, (await arr.library()).get(tmdb_id), None)
    except ArrError as exc:
        raise KidsDownloadError(f"Couldn't reach {service}") from exc
    if state in ("elsewhere", "available"):
        return state
    try:
        folder = await seerr.find_folder(media_type, wanted)
        if folder is None:
            raise KidsDownloadError(f'{service} has no folder called "{wanted}"')
        await seerr.request_into(media_type, tmdb_id, folder)
    except SeerrDuplicate as exc:
        if state == "requested":  # Already on its way to the right folder
            return state
        raise KidsDownloadError(
            "Seerr already has a request for this, so it may go to the main library. Check it in Seerr"
        ) from exc
    except (SeerrError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise KidsDownloadError("Couldn't reach Seerr") from exc
    return "requested"
