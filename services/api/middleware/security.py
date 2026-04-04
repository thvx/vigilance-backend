"""
services/api/middleware/security.py
───────────────────────────────────
Security headers middleware and request/response utilities.
"""
from fastapi import Request
from fastapi.responses import Response
from starlette.middleware.base import BaseHTTPMiddleware
import logging

log = logging.getLogger("security")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Adds security headers to all responses.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)

        # Prevent MIME type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # Prevent clickjacking/framing attacks
        response.headers["X-Frame-Options"] = "DENY"

        # Enable XSS protection in older browsers
        response.headers["X-XSS-Protection"] = "1; mode=block"

        # Referrer policy for privacy
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permissions policy (previously Feature-Policy)
        response.headers["Permissions-Policy"] = (
            "accelerometer=(), camera=(), microphone=(), geolocation=(), usb=()"
        )

        # Prevent caching of sensitive data
        if request.url.path.startswith("/api/auth") or request.url.path.startswith("/ws"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        return response


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Logs all requests at DEBUG level (method, path, status).
    Useful for debugging but disable in production if needed.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        log.debug(
            "Request: %s %s - Status %d",
            request.method,
            request.url.path,
            response.status_code,
        )
        return response
