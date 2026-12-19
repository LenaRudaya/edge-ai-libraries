# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the model catalog part of ``db_seed.py``."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from sqlalchemy import select

import database
from db_seed import (
    _load_model_catalog_specs,
    _seed_models,
    _validate_model_catalog_spec,
)
from orm_models import Model

# Catalog models whose license could not be verified upstream. Every other
# catalog model must declare one (ITEP-98648).
MODELS_WITHOUT_VERIFIED_LICENSE = {"mars-small128"}

_YAML_PATH = Path("models/test.yaml")


def _entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": "yolo11n",
        "display_name": "YOLO 11n",
        "source": "public",
        "hub": "ultralytics",
        "type": "object_detection",
        "precisions": [{"precision": "INT8", "model_path": "yolo11n/INT8/m.xml"}],
    }
    entry.update(overrides)
    return entry


class TestCatalogLicenseParsing(unittest.TestCase):
    def test_valid_license_and_url_are_kept(self) -> None:
        spec = _validate_model_catalog_spec(
            _entry(
                license=" AGPL-3.0-or-later ",
                license_url="https://github.com/ultralytics/ultralytics/blob/main/LICENSE",
            ),
            _YAML_PATH,
        )

        assert spec is not None
        self.assertEqual(spec["license"], "AGPL-3.0-or-later")
        self.assertEqual(
            spec["license_url"],
            "https://github.com/ultralytics/ultralytics/blob/main/LICENSE",
        )

    def test_non_spdx_short_name_is_accepted(self) -> None:
        spec = _validate_model_catalog_spec(_entry(license="Gemma"), _YAML_PATH)

        assert spec is not None
        self.assertEqual(spec["license"], "Gemma")

    def test_missing_fields_are_none_without_warning(self) -> None:
        with self.assertNoLogs("db_seed", level="WARNING"):
            spec = _validate_model_catalog_spec(_entry(), _YAML_PATH)

        assert spec is not None
        self.assertIsNone(spec["license"])
        self.assertIsNone(spec["license_url"])

    def test_invalid_license_is_dropped_with_warning(self) -> None:
        for value in (
            "Apache-2.0 OR MIT",
            "",
            "A" * 65,
            "<script>",
            42,
            ["MIT"],
        ):
            with self.subTest(value=value):
                with self.assertLogs("db_seed", level="WARNING") as logs:
                    spec = _validate_model_catalog_spec(
                        _entry(license=value), _YAML_PATH
                    )

                assert spec is not None
                self.assertIsNone(spec["license"])
                self.assertIn("'license'", logs.output[0])

    def test_invalid_license_url_is_dropped_with_warning(self) -> None:
        for value in (
            "http://example.com/LICENSE",
            "javascript:alert(1)",
            "https://",
            "https://example.com/a b",
            "https://example.com/" + "a" * 500,
            "ftp://example.com/LICENSE",
            True,
        ):
            with self.subTest(value=value):
                with self.assertLogs("db_seed", level="WARNING") as logs:
                    spec = _validate_model_catalog_spec(
                        _entry(license_url=value), _YAML_PATH
                    )

                assert spec is not None
                self.assertIsNone(spec["license_url"])
                self.assertIn("'license_url'", logs.output[0])

    def test_invalid_license_does_not_skip_the_model(self) -> None:
        with self.assertLogs("db_seed", level="WARNING"):
            spec = _validate_model_catalog_spec(
                _entry(license="not valid", license_url="nope"), _YAML_PATH
            )

        assert spec is not None
        self.assertEqual(spec["name"], "yolo11n")


class TestCatalogLicenses(unittest.TestCase):
    """The shipped catalog declares a license for every verified model."""

    def test_every_catalog_model_has_a_license_except_unverified(self) -> None:
        with self.assertNoLogs("db_seed", level="WARNING"):
            specs = _load_model_catalog_specs()

        self.assertTrue(specs)
        for spec in specs:
            with self.subTest(model=spec["name"]):
                if spec["name"] in MODELS_WITHOUT_VERIFIED_LICENSE:
                    self.assertIsNone(spec["license"])
                    self.assertIsNone(spec["license_url"])
                else:
                    self.assertIsNotNone(spec["license"])
                    self.assertIsNotNone(spec["license_url"])

    def test_gemma3_link_and_gated_describe_the_downloaded_repository(self) -> None:
        specs = {s["name"]: s for s in _load_model_catalog_specs()}
        gemma3 = specs["OpenVINO/gemma-3-4b-it-int4-ov"]

        assert gemma3["download_request"] is not None
        self.assertEqual(gemma3["download_request"]["name"], "google/gemma-3-4b-it")
        self.assertEqual(gemma3["link"], "https://huggingface.co/google/gemma-3-4b-it")
        self.assertEqual(gemma3["gated"], "manual")


class TestSeedModelsLicense(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmpdir = tempfile.mkdtemp(prefix="vippet-db-seed-")
        self._orig_url = database.DATABASE_URL
        database.DATABASE_URL = f"sqlite+aiosqlite:///{self._tmpdir}/app.db"
        self._orig_seed = os.environ.get("DB_SEED_ON_STARTUP")
        os.environ["DB_SEED_ON_STARTUP"] = "false"
        await database.init_db()

    async def asyncTearDown(self) -> None:
        await database.close_db()
        database.DATABASE_URL = self._orig_url
        if self._orig_seed is None:
            os.environ.pop("DB_SEED_ON_STARTUP", None)
        else:
            os.environ["DB_SEED_ON_STARTUP"] = self._orig_seed
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    async def test_new_catalog_rows_get_license_fields(self) -> None:
        spec = _validate_model_catalog_spec(
            _entry(
                license="Apache-2.0",
                license_url="https://www.apache.org/licenses/LICENSE-2.0",
            ),
            _YAML_PATH,
        )
        assert spec is not None and database.async_session_maker is not None

        async with database.async_session_maker() as session:
            await _seed_models(session, [spec])
            await session.commit()
            row = await session.scalar(select(Model).where(Model.name == "yolo11n"))

        assert row is not None
        self.assertEqual(row.license, "Apache-2.0")
        self.assertEqual(row.license_url, "https://www.apache.org/licenses/LICENSE-2.0")


if __name__ == "__main__":
    unittest.main()
