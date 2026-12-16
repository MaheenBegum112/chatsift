import pytest

import auth
import main


@pytest.fixture(autouse=True)
def authenticated_api_requests():
    main.app.dependency_overrides[auth.get_current_user] = lambda: {
        "id": "test-user",
        "name": "Test Student",
        "email": "student@example.edu",
    }
    yield
    main.app.dependency_overrides.pop(auth.get_current_user, None)
