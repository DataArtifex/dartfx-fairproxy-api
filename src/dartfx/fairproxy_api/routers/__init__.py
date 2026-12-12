from fastapi import APIRouter

from fairproxy_api.routers import crosswalk, datasets, dataverse, nada, servers, socrata, validation


def get_router() -> APIRouter:
    router = APIRouter()
    router.include_router(crosswalk.router)
    router.include_router(validation.router)
    router.include_router(datasets.router)
    router.include_router(dataverse.router)
    router.include_router(nada.router)
    router.include_router(socrata.router)
    router.include_router(servers.router)
    return router
