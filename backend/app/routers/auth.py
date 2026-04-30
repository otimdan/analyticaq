from fastapi import APIRouter, Depends, HTTPException, Header
from app.database import supabase

router = APIRouter(prefix="/auth", tags=["auth"])


async def get_current_user(authorization: str = Header(None)) -> dict:
    """JWT auth dependency. Validates Supabase JWT and returns user profile."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing or invalid Authorization header")

    token = authorization.replace("Bearer ", "")

    try:
        # Verify JWT with Supabase
        user_res = supabase.auth.get_user(token)
        if not user_res or not user_res.user:
            raise HTTPException(401, "Invalid or expired token")

        user_id = user_res.user.id

        # Get user profile
        profile = supabase.table("users").select("*").eq("id", user_id).single().execute()
        if not profile.data:
            raise HTTPException(401, "User profile not found")

        return profile.data

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(401, f"Authentication failed: {str(e)}")


@router.get("/me")
async def get_me(user=Depends(get_current_user)):
    return user
