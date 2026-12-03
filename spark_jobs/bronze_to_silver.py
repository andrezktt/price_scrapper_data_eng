"""Etapa 4 — PySpark job: Bronze (`s3a://bronze/raw`) -> Silver Delta (`s3a://silver/cleaned/prices`).

Enforces strict schema, filters invalid/blocked scrapes, cleans monetary strings
(`"R$ 1.299,90"` -> `1299.90`), converts USD -> BRL, normalizes identifiers (ASIN / Item ID),
and deduplicates via Delta Lake `MERGE INTO` on `event_id`.
"""

from __future__ import annotations

from decimal import Decimal
import os
import sys

try:
    from spark_jobs.transformations import build_medallion_paths
except ImportError:
    from transformations import build_medallion_paths  # type: ignore[no-redef]


def _build_spark_session():
    from pyspark.sql import SparkSession

    endpoint = os.environ.get("SEAWEEDFS_S3_ENDPOINT", "http://seaweedfs:8333")
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "seaweedfs_admin")
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "seaweedfs_secret_dev")

    return (
        SparkSession.builder.appName("BronzeToSilverPrices")
        .config("spark.hadoop.fs.s3a.endpoint", endpoint)
        .config("spark.hadoop.fs.s3a.access.key", access_key)
        .config("spark.hadoop.fs.s3a.secret.key", secret_key)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .getOrCreate()
    )


def _clean_price_expression(raw_price_col, currency_col):
    """Native Catalyst expression mirroring `transformations.clean_monetary_string`."""
    from pyspark.sql import functions as F

    cleaned = F.when(
        F.coalesce(raw_price_col, F.lit("")).contains("-"),
        F.lit(""),
    ).otherwise(F.regexp_replace(F.trim(raw_price_col), r"[^0-9.,]", ""))
    has_comma = F.instr(cleaned, ",") > 0
    has_dot = F.instr(cleaned, ".") > 0
    comma_after_dot = F.instr(F.reverse(cleaned), ",") < F.instr(F.reverse(cleaned), ".")

    normalized = (
        F.when(cleaned == "", F.lit(None))
        .when(
            has_comma & has_dot & comma_after_dot,
            F.regexp_replace(F.regexp_replace(cleaned, r"\.", ""), ",", "."),
        )
        .when(
            has_comma & has_dot & (~comma_after_dot),
            F.regexp_replace(cleaned, ",", ""),
        )
        .when(
            has_comma & (~has_dot) & cleaned.rlike(r",\d{1,2}$"),
            F.regexp_replace(cleaned, ",", "."),
        )
        .when(
            has_comma & (~has_dot),
            F.regexp_replace(cleaned, ",", ""),
        )
        .when(
            (~has_comma) & has_dot & (currency_col == F.lit("BRL")) & cleaned.rlike(r"\.\d{3}$"),
            F.regexp_replace(cleaned, r"\.", ""),
        )
        .otherwise(cleaned)
    )

    return F.when(
        normalized.rlike(r"^\d+(\.\d+)?$"),
        F.round(normalized.cast("decimal(18,4)"), 2).cast("decimal(12,2)"),
    ).otherwise(F.lit(None).cast("decimal(12,2)"))


def run_bronze_to_silver() -> int:
    from delta.tables import DeltaTable
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    bronze_bucket = os.environ.get("S3_BUCKET_BRONZE", "bronze")
    silver_bucket = os.environ.get("S3_BUCKET_SILVER", "silver")
    usd_to_brl = Decimal(os.environ.get("USD_TO_BRL_FALLBACK_RATE", "5.50"))

    paths = build_medallion_paths(bronze_bucket=bronze_bucket, silver_bucket=silver_bucket)
    bronze_path = paths["bronze_raw"]
    silver_path = paths["silver_prices"]

    spark = _build_spark_session()
    try:
        if not DeltaTable.isDeltaTable(spark, bronze_path):
            print(f"[INFO] Bronze Delta table not found at {bronze_path}. Nothing to process.")
            return 0

        bronze_df = spark.read.format("delta").load(bronze_path)
        total_bronze = bronze_df.count()
        print(f"[INFO] Loaded {total_bronze} raw row(s) from Bronze ({bronze_path})")

        # Filter to valid scrapes only (quarantining blocked_captcha / errors in Bronze)
        ok_df = bronze_df.filter(
            (F.lower(F.trim(F.col("scrape_status"))) == F.lit("ok"))
            & F.col("event_id").isNotNull()
            & F.col("wishlist_id").isNotNull()
            & F.col("raw_price_text").isNotNull()
        )

        # Normalize store source
        source_col = F.lower(F.trim(F.col("source")))

        # Normalize external_product_id (Amazon ASIN uppercase / AliExpress numeric Item ID)
        extracted_amazon_asin = F.upper(
            F.regexp_extract(
                F.coalesce(F.col("url"), F.lit("")),
                r"(?i)/(?:dp|gp/product|gp/aw/d|exec/obidos/ASIN)/([A-Z0-9]{10})(?:[/?#]|$)",
                1,
            )
        )
        extracted_ali_id = F.regexp_extract(
            F.coalesce(F.col("url"), F.lit("")),
            r"(?i)/(?:item|i)/(\d+)\.html(?:[/?#]|$)",
            1,
        )
        raw_ext_id = F.trim(F.col("external_product_id"))
        normalized_ext_id = F.when(
            raw_ext_id.isNotNull() & (raw_ext_id != ""),
            F.when(source_col == F.lit("amazon"), F.upper(raw_ext_id)).otherwise(raw_ext_id),
        ).otherwise(
            F.when(
                (source_col == F.lit("amazon")) & (extracted_amazon_asin != ""),
                extracted_amazon_asin,
            )
            .when(
                (source_col == F.lit("aliexpress")) & (extracted_ali_id != ""),
                extracted_ali_id,
            )
            .otherwise(F.lit(None).cast("string"))
        )

        # Detect currency from raw_price_text with hint fallback
        upper_raw_price = F.upper(F.coalesce(F.col("raw_price_text"), F.lit("")))
        hint_upper = F.upper(F.trim(F.coalesce(F.col("currency_hint"), F.lit("BRL"))))
        currency_col = (
            F.when(upper_raw_price.contains("R$") | upper_raw_price.contains("BRL"), F.lit("BRL"))
            .when(
                upper_raw_price.contains("US$")
                | upper_raw_price.contains("USD")
                | upper_raw_price.contains("$"),
                F.lit("USD"),
            )
            .when(hint_upper.isin("BRL", "USD"), hint_upper)
            .otherwise(F.lit("BRL"))
        )

        original_price_col = _clean_price_expression(F.col("raw_price_text"), currency_col)
        fx_rate_col = F.when(
            currency_col == F.lit("USD"),
            F.lit(str(usd_to_brl)).cast("decimal(10,4)"),
        ).otherwise(F.lit("1.0000").cast("decimal(10,4)"))

        cleaned_df = (
            ok_df.withColumn("source_norm", source_col)
            .withColumn("external_product_id_norm", normalized_ext_id)
            .withColumn("original_currency", currency_col)
            .withColumn("original_price", original_price_col)
            .withColumn("fx_rate_to_brl", fx_rate_col)
            .filter(F.col("original_price").isNotNull() & (F.col("original_price") > F.lit(0)))
            .filter(F.col("source_norm").isin("amazon", "aliexpress"))
            .withColumn(
                "price_brl",
                F.round(F.col("original_price") * F.col("fx_rate_to_brl"), 2).cast("decimal(12,2)"),
            )
            .withColumn(
                "product_id",
                F.concat(
                    F.col("source_norm"),
                    F.lit(":"),
                    F.coalesce(
                        F.col("external_product_id_norm"),
                        F.concat(F.lit("wishlist_"), F.col("wishlist_id").cast("string")),
                    ),
                ),
            )
            .withColumn("collected_at_ts", F.to_timestamp(F.col("collected_at")))
            .filter(F.col("collected_at_ts").isNotNull())
            .withColumn(
                "dt_date",
                F.coalesce(F.to_date(F.col("dt")), F.to_date(F.col("collected_at_ts"))),
            )
        )

        # Deduplicate intra-batch by event_id keeping the latest ingested_at
        dedup_window = Window.partitionBy("event_id").orderBy(F.col("ingested_at").desc_nulls_last())
        silver_df = (
            cleaned_df.withColumn("_rn", F.row_number().over(dedup_window))
            .filter(F.col("_rn") == 1)
            .select(
                F.col("event_id").cast("string").alias("event_id"),
                F.col("product_id").cast("string").alias("product_id"),
                F.col("wishlist_id").cast("long").alias("wishlist_id"),
                F.col("source_norm").cast("string").alias("source"),
                F.col("external_product_id_norm").cast("string").alias("external_product_id"),
                F.col("url").cast("string").alias("url"),
                F.col("wishlist_product_name").cast("string").alias("product_name"),
                F.col("scraped_title").cast("string").alias("scraped_title"),
                F.col("raw_price_text").cast("string").alias("raw_price_text"),
                F.col("original_currency").cast("string").alias("original_currency"),
                F.col("original_price").cast("decimal(12,2)").alias("original_price"),
                F.col("fx_rate_to_brl").cast("decimal(10,4)").alias("fx_rate_to_brl"),
                F.col("price_brl").cast("decimal(12,2)").alias("price_brl"),
                F.col("availability_text").cast("string").alias("availability_text"),
                F.col("scraper_mode").cast("string").alias("scraper_mode"),
                F.col("collected_at_ts").cast("timestamp").alias("collected_at"),
                F.col("dt_date").cast("date").alias("dt"),
                F.current_timestamp().alias("processed_at"),
            )
            .cache()
        )

        valid_count = silver_df.count()
        dropped_count = total_bronze - valid_count
        print(
            f"[INFO] Silver candidate rows={valid_count}, filtered_out(blocked/invalid)={dropped_count}"
        )

        if valid_count == 0:
            print("[INFO] No valid rows to merge into Silver.")
            silver_df.unpersist()
            return 0

        if DeltaTable.isDeltaTable(spark, silver_path):
            silver_table = DeltaTable.forPath(spark, silver_path)
            (
                silver_table.alias("t")
                .merge(silver_df.alias("s"), "t.event_id = s.event_id")
                .whenMatchedUpdateAll()
                .whenNotMatchedInsertAll()
                .execute()
            )
            print(f"[OK] Merged {valid_count} cleaned row(s) into Silver Delta at {silver_path}")
        else:
            (
                silver_df.write.format("delta")
                .mode("overwrite")
                .partitionBy("source", "dt")
                .save(silver_path)
            )
            print(f"[OK] Created Silver Delta table at {silver_path} with {valid_count} row(s)")

        silver_df.unpersist()

        persisted = spark.read.format("delta").load(silver_path)
        print(f"[OK] Silver Delta verified at {silver_path}: total_rows={persisted.count()}")
        persisted.select(
            "product_id",
            "source",
            "original_currency",
            "original_price",
            "price_brl",
            "scraper_mode",
            "dt",
        ).orderBy("collected_at").show(truncate=False)

        print("=== BRONZE TO SILVER FINISHED ===")
        return 0
    finally:
        spark.stop()


if __name__ == "__main__":
    sys.exit(run_bronze_to_silver())
