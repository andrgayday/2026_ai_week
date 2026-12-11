from fastapi import APIRouter

from src.api.v1.assessment import router as assessment_router
from src.api.v1.broadcast_reviews import router as broadcast_reviews_router
from src.api.v1.criteria import router as criteria_router
from src.api.v1.materials import router as materials_router
from src.api.v1.requirements import router as requirements_router

api_router = APIRouter(prefix="/v1")
api_router.include_router(criteria_router)
api_router.include_router(assessment_router)
api_router.include_router(requirements_router)
api_router.include_router(broadcast_reviews_router)
api_router.include_router(materials_router)
