# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Add license and license_url to models.

Revision ID: 9bec1a0ce042
Revises: 28bda4b8794d
Create Date: 2026-12-18 21:17:58.601141+00:00

* New nullable columns ``models.license`` and ``models.license_url``.
* Catalog rows that already exist get the values of their
  ``vippet/models/*.yaml`` entry at the time of this migration (seeding is
  insert-only, so it never updates them). Custom models, hub-installed
  models and rows that already have a license are left alone.
* Catalog fixes made together with this change, for rows that still hold
  the old values:
  - ``OpenVINO/gemma-3-4b-it-int4-ov`` downloads ``google/gemma-3-4b-it``,
    which is gated ``manual``: ``link`` and ``gated`` now describe that
    repository.
  - ``yolov8_license_plate_detector``'s description states the use
    restriction of its training data.

The values are copied here rather than read from the YAML files, so later
catalog edits do not change what this migration does.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9bec1a0ce042"
down_revision: str | Sequence[str] | None = "28bda4b8794d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ULTRALYTICS = (
    "AGPL-3.0-or-later",
    "https://github.com/ultralytics/ultralytics/blob/main/LICENSE",
)
_OMZ = (
    "Apache-2.0",
    "https://github.com/openvinotoolkit/open_model_zoo/blob/master/LICENSE",
)
_APACHE = ("Apache-2.0", "https://www.apache.org/licenses/LICENSE-2.0")

# Catalog model name -> (license, license_url). mars-small128 has no
# verified license and stays NULL.
CATALOG_LICENSES: dict[str, tuple[str, str]] = {
    "age-gender-recognition-retail-0013": _OMZ,
    "face-detection-retail-0004": _OMZ,
    "face-reidentification-retail-0095": _OMZ,
    "mobilenet-v2-pytorch": (
        "BSD-3-Clause",
        "https://github.com/pytorch/vision/blob/main/LICENSE",
    ),
    "efficientnet-b0_INT8": (
        "Apache-2.0",
        "https://github.com/dlstreamer/pipeline-zoo-models/blob/main/storage/"
        "efficientnet-b0_INT8/LICENSE",
    ),
    "yolov8n": _ULTRALYTICS,
    "yolo11n": _ULTRALYTICS,
    "yolo11s": _ULTRALYTICS,
    "yolo11n-seg": _ULTRALYTICS,
    "yolo11s-seg": _ULTRALYTICS,
    "yolo11n-pose": _ULTRALYTICS,
    "yolo11s-pose": _ULTRALYTICS,
    "yolo26n": _ULTRALYTICS,
    "yolo26s": _ULTRALYTICS,
    "yolo26n-seg": _ULTRALYTICS,
    "yolo26s-seg": _ULTRALYTICS,
    "yolo26n-pose": _ULTRALYTICS,
    "yolo26s-pose": _ULTRALYTICS,
    "yolov8_license_plate_detector": _ULTRALYTICS,
    "ch_PP-OCRv4_rec_infer": (
        "Apache-2.0",
        "https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE",
    ),
    "pallet_defect_detection": _APACHE,
    "colorcls2": (
        "Apache-2.0",
        "https://github.com/open-edge-platform/metro-ai-suite/blob/main/LICENSE",
    ),
    "OpenVINO/gemma-3-4b-it-int4-ov": ("Gemma", "https://ai.google.dev/gemma/terms"),
    "OpenVINO/gemma-4-E4B-it-int4-ov": (
        "Apache-2.0",
        "https://ai.google.dev/gemma/docs/gemma_4_license",
    ),
    "OpenVINO/internvl2-2b-int4-ov": (
        "MIT",
        "https://github.com/OpenGVLab/InternVL/blob/main/LICENSE",
    ),
    "OpenVINO/minicpm-v4_5-int4-cw-ov": (
        "Apache-2.0",
        "https://github.com/OpenBMB/MiniCPM-V/blob/main/LICENSE",
    ),
    "voice-speecht5": (
        "MIT",
        "https://github.com/microsoft/SpeechT5/blob/main/LICENSE",
    ),
    "voice-whisper-base": _APACHE,
}

# Catalog model name -> {column: (old value, new value)}.
CATALOG_FIXES: dict[str, dict[str, tuple[str, str]]] = {
    "OpenVINO/gemma-3-4b-it-int4-ov": {
        "link": (
            "https://huggingface.co/OpenVINO/gemma-3-4b-it-int4-ov",
            "https://huggingface.co/google/gemma-3-4b-it",
        ),
        "gated": ("auto", "manual"),
    },
    "yolov8_license_plate_detector": {
        "description": (
            "YOLOv8-based detector that locates vehicle license plates in an"
            " image, returning a bounding box around each plate for downstream"
            " OCR.",
            "YOLOv8n retrained to locate vehicle license plates for downstream"
            " OCR. Its training data limits use to smart-parking license plate"
            " recognition.",
        ),
    },
}

models = sa.table(
    "models",
    sa.column("name", sa.String()),
    sa.column("is_custom", sa.Boolean()),
    sa.column("description", sa.String()),
    sa.column("link", sa.String()),
    sa.column("gated", sa.String()),
    sa.column("license", sa.String()),
    sa.column("license_url", sa.String()),
)


def _apply_fixes(*, forward: bool) -> None:
    for name, columns in CATALOG_FIXES.items():
        for column, (old, new) in columns.items():
            current, target = (old, new) if forward else (new, old)
            op.execute(
                sa.update(models)
                .where(
                    models.c.name == name,
                    models.c.is_custom.is_(False),
                    models.c[column] == current,
                )
                .values({column: target})
            )


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("models", schema=None) as batch_op:
        batch_op.add_column(sa.Column("license", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("license_url", sa.String(length=500), nullable=True)
        )

    for name, (license_id, license_url) in CATALOG_LICENSES.items():
        op.execute(
            sa.update(models)
            .where(
                models.c.name == name,
                models.c.is_custom.is_(False),
                models.c.license.is_(None),
            )
            .values(license=license_id, license_url=license_url)
        )

    _apply_fixes(forward=True)


def downgrade() -> None:
    """Downgrade schema."""
    _apply_fixes(forward=False)

    with op.batch_alter_table("models", schema=None) as batch_op:
        batch_op.drop_column("license_url")
        batch_op.drop_column("license")
