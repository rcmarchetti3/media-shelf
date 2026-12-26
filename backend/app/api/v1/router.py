from fastapi import APIRouter

from app.api.v1.auth.router import router as auth_router
from app.api.v1.collection.router import router as collection_router
from app.api.v1.custom_fields.router import router as custom_fields_router
from app.api.v1.digital_copies.router import router as digital_copies_router
from app.api.v1.downloads.router import router as downloads_router
from app.api.v1.kids.router import router as kids_router
from app.api.v1.plays.router import router as plays_router
from app.api.v1.tuneshine.router import router as tuneshine_router
from app.api.v1.recommendations.router import router as recommendations_router
from app.api.v1.search.router import router as search_router
from app.api.v1.turntable.router import router as turntable_router
from app.api.v1.upcoming.router import router as upcoming_router
from app.api.v1.users.router import router as users_router
from app.api.v1.watch.router import router as watch_router
from app.api.v1.now.router import public_router as public_now_router
from app.api.v1.year.router import public_router as public_year_router
from app.api.v1.year.router import router as year_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_v1_router.include_router(collection_router, prefix="/collection", tags=["collection"])
api_v1_router.include_router(custom_fields_router, prefix="/custom-fields", tags=["custom-fields"])
api_v1_router.include_router(recommendations_router, prefix="/recommendations", tags=["recommendations"])
api_v1_router.include_router(search_router, prefix="/search", tags=["search"])
api_v1_router.include_router(downloads_router, prefix="/downloads", tags=["downloads"])
api_v1_router.include_router(digital_copies_router, prefix="/digital-copies", tags=["digital-copies"])
api_v1_router.include_router(kids_router, prefix="/kids", tags=["kids"])
api_v1_router.include_router(plays_router, prefix="/plays", tags=["plays"])
api_v1_router.include_router(tuneshine_router, prefix="/tuneshine", tags=["tuneshine"])
api_v1_router.include_router(turntable_router, prefix="/turntable", tags=["turntable"])
api_v1_router.include_router(upcoming_router, prefix="/upcoming", tags=["upcoming"])
api_v1_router.include_router(users_router, prefix="/users", tags=["users"])
api_v1_router.include_router(watch_router, prefix="/watch", tags=["watch"])
api_v1_router.include_router(year_router, prefix="/year", tags=["year"])
api_v1_router.include_router(public_year_router, prefix="/public/year", tags=["year"])
api_v1_router.include_router(public_now_router, prefix="/public/now", tags=["now"])
