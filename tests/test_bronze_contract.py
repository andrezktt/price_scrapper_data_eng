"""Contract tests ensuring alignment between RawPriceEvent and Spark Bronze schema/paths."""

from __future__ import annotations

from dataclasses import fields
import unittest

from collector.models import RawPriceEvent
from spark_jobs.kafka_to_bronze import (
    BRONZE_DEDUP_KEYS,
    BRONZE_PARTITION_COLUMNS,
    BRONZE_RAW_JSON_FIELDS,
    build_bronze_paths,
)


class TestBronzeContract(unittest.TestCase):
    def test_raw_event_fields_match_spark_bronze_json_schema(self) -> None:
        event_field_names = [f.name for f in fields(RawPriceEvent)]
        spark_field_names = [name for name, _ in BRONZE_RAW_JSON_FIELDS]
        self.assertEqual(event_field_names, spark_field_names)

    def test_bronze_partition_columns_follow_gemini_medallion_standard(self) -> None:
        self.assertEqual(BRONZE_PARTITION_COLUMNS, ("source", "dt"))

    def test_bronze_dedup_keys_guarantee_idempotent_kafka_ingestion(self) -> None:
        self.assertEqual(BRONZE_DEDUP_KEYS, ("kafka_topic", "kafka_partition", "kafka_offset"))

    def test_bronze_paths_point_to_seaweedfs_s3a_raw(self) -> None:
        paths = build_bronze_paths("bronze")
        self.assertEqual(paths["bronze_path"], "s3a://bronze/raw")


if __name__ == "__main__":
    unittest.main()
