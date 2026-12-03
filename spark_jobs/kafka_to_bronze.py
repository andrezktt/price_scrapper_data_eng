"""Etapa 3 — PySpark incremental batch job: Kafka (`ecommerce.prices.raw`) -> SeaweedFS Bronze Delta (`raw`).

Uses Delta Lake's own `(kafka_topic, kafka_partition, kafka_offset)` ledger for idempotent
incremental ingestion, avoiding Hadoop S3A `FileContext` checkpoint directory-marker issues
on SeaweedFS S3 while guaranteeing zero duplicate rows across re-runs.
"""

from __future__ import annotations

import os
import sys

BRONZE_PARTITION_COLUMNS = ("source", "dt")
BRONZE_DEDUP_KEYS = ("kafka_topic", "kafka_partition", "kafka_offset")

BRONZE_RAW_JSON_FIELDS = (
    ("event_id", "string"),
    ("wishlist_id", "long"),
    ("source", "string"),
    ("external_product_id", "string"),
    ("url", "string"),
    ("wishlist_product_name", "string"),
    ("scraped_title", "string"),
    ("raw_price_text", "string"),
    ("currency_hint", "string"),
    ("availability_text", "string"),
    ("scrape_status", "string"),
    ("error_message", "string"),
    ("scraper_mode", "string"),
    ("http_status", "integer"),
    ("collected_at", "string"),
    ("dt", "string"),
)


def build_bronze_paths(bronze_bucket: str = "bronze") -> dict[str, str]:
    """Return canonical S3A path for the Bronze Delta table."""
    clean_bucket = bronze_bucket.strip("/")
    return {
        "bronze_path": f"s3a://{clean_bucket}/raw",
    }


def _build_spark_session():
    from pyspark.sql import SparkSession

    endpoint = os.environ.get("SEAWEEDFS_S3_ENDPOINT", "http://seaweedfs:8333")
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "seaweedfs_admin")
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "seaweedfs_secret_dev")

    return (
        SparkSession.builder.appName("KafkaToBronzePricesRaw")
        .config("spark.hadoop.fs.s3a.endpoint", endpoint)
        .config("spark.hadoop.fs.s3a.access.key", access_key)
        .config("spark.hadoop.fs.s3a.secret.key", secret_key)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .getOrCreate()
    )


def _spark_raw_event_schema():
    from pyspark.sql.types import IntegerType, LongType, StringType, StructField, StructType

    type_map = {
        "string": StringType(),
        "long": LongType(),
        "integer": IntegerType(),
    }
    return StructType(
        [StructField(name, type_map[dtype], True) for name, dtype in BRONZE_RAW_JSON_FIELDS]
    )


def run_kafka_to_bronze() -> int:
    from delta.tables import DeltaTable
    from pyspark.sql import functions as F

    bootstrap_servers = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    topic = os.environ.get("KAFKA_RAW_TOPIC", "ecommerce.prices.raw")
    bronze_bucket = os.environ.get("S3_BUCKET_BRONZE", "bronze")
    bronze_path = build_bronze_paths(bronze_bucket)["bronze_path"]

    spark = _build_spark_session()
    try:
        raw_batch = (
            spark.read.format("kafka")
            .option("kafka.bootstrap.servers", bootstrap_servers)
            .option("subscribe", topic)
            .option("startingOffsets", "earliest")
            .option("endingOffsets", "latest")
            .option("failOnDataLoss", "false")
            .load()
        )

        event_schema = _spark_raw_event_schema()
        candidate_df = (
            raw_batch.select(
                F.col("topic").alias("kafka_topic"),
                F.col("partition").alias("kafka_partition"),
                F.col("offset").alias("kafka_offset"),
                F.col("timestamp").alias("kafka_timestamp"),
                F.col("key").cast("string").alias("kafka_key"),
                F.col("value").cast("string").alias("raw_payload"),
            )
            .withColumn("parsed", F.from_json(F.col("raw_payload"), event_schema))
            .withColumn("ingested_at", F.current_timestamp())
            .select(
                F.col("parsed.event_id").alias("event_id"),
                F.col("parsed.wishlist_id").alias("wishlist_id"),
                F.coalesce(F.lower(F.trim(F.col("parsed.source"))), F.lit("unknown")).alias("source"),
                F.col("parsed.external_product_id").alias("external_product_id"),
                F.col("parsed.url").alias("url"),
                F.col("parsed.wishlist_product_name").alias("wishlist_product_name"),
                F.col("parsed.scraped_title").alias("scraped_title"),
                F.col("parsed.raw_price_text").alias("raw_price_text"),
                F.col("parsed.currency_hint").alias("currency_hint"),
                F.col("parsed.availability_text").alias("availability_text"),
                F.col("parsed.scrape_status").alias("scrape_status"),
                F.col("parsed.error_message").alias("error_message"),
                F.col("parsed.scraper_mode").alias("scraper_mode"),
                F.col("parsed.http_status").alias("http_status"),
                F.col("parsed.collected_at").alias("collected_at"),
                F.coalesce(
                    F.col("parsed.dt"),
                    F.date_format(F.current_timestamp(), "yyyy-MM-dd"),
                ).alias("dt"),
                F.col("raw_payload"),
                F.col("kafka_topic"),
                F.col("kafka_partition"),
                F.col("kafka_offset"),
                F.col("kafka_timestamp"),
                F.col("kafka_key"),
                F.col("ingested_at"),
            )
        )

        if DeltaTable.isDeltaTable(spark, bronze_path):
            existing_keys = spark.read.format("delta").load(bronze_path).select(*BRONZE_DEDUP_KEYS)
            new_records_df = candidate_df.join(existing_keys, on=list(BRONZE_DEDUP_KEYS), how="left_anti")
        else:
            new_records_df = candidate_df

        new_records_df = new_records_df.cache()
        new_count = new_records_df.count()

        if new_count > 0:
            (
                new_records_df.write.format("delta")
                .mode("append")
                .partitionBy(*BRONZE_PARTITION_COLUMNS)
                .option("mergeSchema", "true")
                .save(bronze_path)
            )
            print(f"[OK] Ingested {new_count} new event(s) into Bronze Delta table at {bronze_path}")
        else:
            print(f"[INFO] No new events to ingest from topic '{topic}' (Bronze already up to date).")

        new_records_df.unpersist()

        if DeltaTable.isDeltaTable(spark, bronze_path):
            persisted_df = spark.read.format("delta").load(bronze_path)
            total_rows = persisted_df.count()
            print(f"[OK] Bronze Delta table verified at {bronze_path}: total_rows={total_rows}")
            persisted_df.groupBy("source", "dt", "scrape_status").count().orderBy(
                "dt", "source", "scrape_status"
            ).show(truncate=False)

        print("=== KAFKA TO BRONZE FINISHED ===")
        return 0
    finally:
        spark.stop()


if __name__ == "__main__":
    sys.exit(run_kafka_to_bronze())
