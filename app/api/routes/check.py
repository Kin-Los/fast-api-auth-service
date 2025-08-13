from fastapi import APIRouter

router = APIRouter(tags=["check"])


@router.get("/check")
async def check():
    return {"status": "ok"}
