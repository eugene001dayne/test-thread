from fastapi.middleware.cors import CORSMiddleware

from testthread import server as main


def cors_kwargs():
    return next(m.kwargs for m in main.app.user_middleware if m.cls is CORSMiddleware)


def test_the_real_app_never_allows_credentials():
    assert cors_kwargs()["allow_credentials"] is False


def test_the_real_app_names_its_methods_and_headers():
    kwargs = cors_kwargs()
    assert "*" not in kwargs["allow_methods"]
    assert "*" not in kwargs["allow_headers"]
    assert "Authorization" in kwargs["allow_headers"]