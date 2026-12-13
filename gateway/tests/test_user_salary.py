import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from pydantic import ValidationError

from app import main


class UserSalaryValidationTests(unittest.TestCase):
    def setUp(self):
        self.user = {"first_name": "Иван", "last_name": "Иванов", "email": "ivan@example.com"}

    def test_defaults_for_existing_users(self):
        result = main.build_user_out({"id": "user-1"}, [])
        self.assertEqual(result.min_salary, 0)
        self.assertEqual(result.salary_percent, 30)

    def test_attributes_are_read_from_keycloak(self):
        result = main.build_user_out({"id": "user-1", "attributes": {"min_salary": ["1200"], "salary_percent": ["40"]}}, [])
        self.assertEqual(result.min_salary, 1200)
        self.assertEqual(result.salary_percent, 40)

    def test_invalid_attributes_use_defaults(self):
        result = main.build_user_out({"attributes": {"min_salary": ["invalid"], "salary_percent": [""]}}, [])
        self.assertEqual(result.min_salary, 0)
        self.assertEqual(result.salary_percent, 30)

    def test_valid_salary_and_percentage(self):
        for percent in (30, 40, 50):
            with self.subTest(percent=percent):
                body = main.UserUpsertIn(**self.user, min_salary=1200, salary_percent=percent)
                self.assertEqual((body.min_salary, body.salary_percent), (1200, percent))

    def test_rejects_invalid_salary_and_percentage(self):
        for fields in (
            {"min_salary": -1},
            {"min_salary": 1.5},
            {"min_salary": "1200"},
            {"min_salary": 9007199254740992},
            {"salary_percent": 20},
            {"salary_percent": 35},
            {"salary_percent": 60},
            {"salary_percent": 40.0},
            {"salary_percent": "40"},
            {"salary_percent": True},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                main.UserUpsertIn(**self.user, **fields)


class UserSalaryEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.user = {"first_name": "Иван", "last_name": "Иванов", "email": "ivan@example.com"}
        self.existing = {
            "id": "user-1",
            "firstName": "Иван",
            "lastName": "Иванов",
            "email": "ivan@example.com",
            "attributes": {"min_salary": ["1000"], "salary_percent": ["30"], "other": ["keep"]},
        }
        self.client = MagicMock()
        self.client.__aenter__ = AsyncMock(return_value=self.client)
        self.client.__aexit__ = AsyncMock(return_value=False)
        self.client.put = AsyncMock(return_value=httpx.Response(204))
        self.client.post = AsyncMock(return_value=httpx.Response(201, headers={"location": "/users/user-1"}))
        self.patchers = [
            patch.object(main.httpx, "AsyncClient", return_value=self.client),
            patch.object(main, "require_users_manage_access", new=AsyncMock(return_value={"sub": "admin"})),
            patch.object(main, "keycloak_admin_headers", new=AsyncMock(return_value={})),
            patch.object(main, "fetch_assignable_roles", new=AsyncMock(return_value=([], {}))),
            patch.object(main, "sync_user_roles", new=AsyncMock()),
            patch.object(main, "fetch_user_role_names", new=AsyncMock(return_value=[])),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_update_preserves_unrelated_attributes_and_returns_new_values(self):
        updated = {**self.existing, "attributes": {"min_salary": ["1200"], "salary_percent": ["40"], "other": ["keep"]}}
        with patch.object(main, "fetch_user_by_id", new=AsyncMock(side_effect=[self.existing, updated])):
            result = await main.update_user("user-1", main.UserUpsertIn(**self.user, min_salary=1200, salary_percent=40), None)
        attrs = self.client.put.await_args.kwargs["json"]["attributes"]
        self.assertEqual(attrs["other"], ["keep"])
        self.assertEqual(attrs["min_salary"], ["1200"])
        self.assertEqual(attrs["salary_percent"], ["40"])
        self.assertEqual((result.min_salary, result.salary_percent), (1200, 40))

    async def test_update_without_salary_fields_preserves_existing_values(self):
        with patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value=self.existing)):
            await main.update_user("user-1", main.UserUpsertIn(**self.user), None)
        attrs = self.client.put.await_args.kwargs["json"]["attributes"]
        self.assertEqual(attrs["min_salary"], ["1000"])
        self.assertEqual(attrs["salary_percent"], ["30"])

    async def test_update_without_salary_fields_does_not_add_them(self):
        existing = {**self.existing, "attributes": {"other": ["keep"]}}
        with patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value=existing)):
            await main.update_user("user-1", main.UserUpsertIn(**self.user), None)
        attrs = self.client.put.await_args.kwargs["json"]["attributes"]
        self.assertNotIn("min_salary", attrs)
        self.assertNotIn("salary_percent", attrs)
        self.assertEqual(attrs["other"], ["keep"])

    async def test_create_writes_and_returns_salary_fields(self):
        created = {**self.existing, "attributes": {"min_salary": ["1200"], "salary_percent": ["50"]}}
        with patch.object(main, "resolve_tenant_context", new=AsyncMock(return_value={"tenant_id": "tenant-1"})), \
             patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value=created)):
            result = await main.create_user(main.UserCreateIn(**self.user, min_salary=1200, salary_percent=50), None)
        attrs = self.client.post.await_args.kwargs["json"]["attributes"]
        self.assertEqual(attrs["min_salary"], ["1200"])
        self.assertEqual(attrs["salary_percent"], ["50"])
        self.assertEqual((result.min_salary, result.salary_percent), (1200, 50))


class ProfileSalaryEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_authenticated_users_salary_settings(self):
        user = {"attributes": {"min_salary": ["1800"], "salary_percent": ["40"]}}
        client = MagicMock()
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)
        with patch.object(main, "verify_jwt", return_value={"sub": "current-user"}), \
             patch.object(main, "keycloak_admin_headers", new=AsyncMock(return_value={"authorization": "admin"})), \
             patch.object(main.httpx, "AsyncClient", return_value=client), \
             patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value=user)) as fetch_user:
            result = await main.get_profile_salary(MagicMock())
        fetch_user.assert_awaited_once_with(client, {"authorization": "admin"}, "current-user")
        self.assertEqual(result.model_dump(), {"min_salary": 1800, "salary_percent": 40})

    async def test_defaults_and_invalid_values(self):
        for attributes in ({}, {"min_salary": ["invalid"]}, {"min_salary": ["-1"]}):
            with self.subTest(attributes=attributes), \
                 patch.object(main, "require_current_user_uuid", return_value="current-user"), \
                 patch.object(main, "keycloak_admin_headers", new=AsyncMock(return_value={})), \
                 patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value={"attributes": attributes})):
                result = await main.get_profile_salary(MagicMock())
                self.assertEqual(result.min_salary, 0)
                self.assertEqual(result.salary_percent, 30)

    async def test_returns_each_configured_percentage(self):
        for percent in (30, 40, 50):
            with self.subTest(percent=percent), \
                 patch.object(main, "require_current_user_uuid", return_value="current-user"), \
                 patch.object(main, "keycloak_admin_headers", new=AsyncMock(return_value={})), \
                 patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value={"attributes": {"salary_percent": [str(percent)]}})):
                result = await main.get_profile_salary(MagicMock())
                self.assertEqual(result.salary_percent, percent)

    async def test_invalid_percentage_uses_default(self):
        with patch.object(main, "require_current_user_uuid", return_value="current-user"), \
             patch.object(main, "keycloak_admin_headers", new=AsyncMock(return_value={})), \
             patch.object(main, "fetch_user_by_id", new=AsyncMock(return_value={"attributes": {"salary_percent": ["invalid"]}})):
            result = await main.get_profile_salary(MagicMock())
        self.assertEqual(result.salary_percent, 30)

    async def test_requires_authentication(self):
        request = MagicMock()
        request.headers = {}
        request.method = "GET"
        request.url.path = "/profile/salary"
        with self.assertRaises(main.HTTPException) as error:
            await main.get_profile_salary(request)
        self.assertEqual(error.exception.status_code, 401)

    async def test_propagates_keycloak_failure(self):
        with patch.object(main, "require_current_user_uuid", return_value="current-user"), \
             patch.object(main, "keycloak_admin_headers", new=AsyncMock(return_value={})), \
             patch.object(main, "fetch_user_by_id", new=AsyncMock(side_effect=main.HTTPException(status_code=502))):
            with self.assertRaises(main.HTTPException) as error:
                await main.get_profile_salary(MagicMock())
        self.assertEqual(error.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()
