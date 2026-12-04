"""Etapa 4 — PySpark job: Silver Delta -> Gold Delta (`curated`) + idempotent PostgreSQL sync.

Builds the 3 analytical tables defined in GEMINI.md:
  1. `dim_products`
  2. `fact_price_history`
  3. `gold_promo_opportunities` (30-day rolling avg, historical min, discount %, alert flags)

Persists all 3 in SeaweedFS Gold Delta Lake (`s3a://gold/curated/...`) and synchronizes them
idempotently into PostgreSQL (`price_monitor`) preserving primary keys and indexes.
"""

from __future__ import annotations

from decimal import Decimal
import os
from pathlib import Path
import sys
from typing import Any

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
        SparkSession.builder.appName("SilverToGoldCurated")
        .config("spark.hadoop.fs.s3a.endpoint", endpoint)
        .config("spark.hadoop.fs.s3a.access.key", access_key)
        .config("spark.hadoop.fs.s3a.secret.key", secret_key)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config("spark.hadoop.fs.s3a.connection.timeout", "15000")
        .config("spark.hadoop.fs.s3a.connection.establish.timeout", "15000")
        .config("spark.hadoop.fs.s3a.attempts.maximum", "3")
        .getOrCreate()
    )


def _get_pg_params() -> dict[str, Any]:
    return {
        "host": os.environ.get("POSTGRES_HOST", "postgres"),
        "port": int(os.environ.get("POSTGRES_PORT", "5432")),
        "user": os.environ.get("POSTGRES_USER", "price_admin"),
        "password": os.environ.get("POSTGRES_PASSWORD", "change_me_postgres_dev"),
        "dbname": os.environ.get("APP_DB_NAME", "price_monitor"),
    }


def _apply_gold_migration(pg_params: dict[str, Any]) -> None:
    import psycopg2

    migrations_dir = Path(os.environ.get("MIGRATIONS_DIR", "/opt/spark/migrations"))
    migration_file = migrations_dir / "002_create_gold_tables.sql"
    if not migration_file.exists():
        # Fallback for host execution
        migration_file = (
            Path(__file__).resolve().parent.parent
            / "infra"
            / "postgres"
            / "migrations"
            / "002_create_gold_tables.sql"
        )
    sql = migration_file.read_text(encoding="utf-8")
    conn = psycopg2.connect(**pg_params)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(sql)
        print(f"[OK] Verified PostgreSQL Gold DDL via {migration_file.name}")
    finally:
        conn.close()


def _sync_gold_to_postgres(
    pg_params: dict[str, Any],
    dim_rows: list[tuple[Any, ...]],
    fact_rows: list[tuple[Any, ...]],
    promo_rows: list[tuple[Any, ...]],
) -> None:
    """Atomically upsert Gold tables into PostgreSQL while preserving PKs and indexes."""
    import psycopg2
    from psycopg2.extras import execute_values

    conn = psycopg2.connect(**pg_params)
    try:
        with conn:
            with conn.cursor() as cur:
                if dim_rows:
                    execute_values(
                        cur,
                        """
                        INSERT INTO dim_products (
                            product_id, wishlist_id, source, external_product_id,
                            product_name, latest_scraped_title, url,
                            target_price_brl, target_price_original, target_currency,
                            active, updated_at
                        ) VALUES %s
                        ON CONFLICT (product_id) DO UPDATE SET
                            wishlist_id = EXCLUDED.wishlist_id,
                            source = EXCLUDED.source,
                            external_product_id = EXCLUDED.external_product_id,
                            product_name = EXCLUDED.product_name,
                            latest_scraped_title = EXCLUDED.latest_scraped_title,
                            url = EXCLUDED.url,
                            target_price_brl = EXCLUDED.target_price_brl,
                            target_price_original = EXCLUDED.target_price_original,
                            target_currency = EXCLUDED.target_currency,
                            active = EXCLUDED.active,
                            updated_at = EXCLUDED.updated_at;
                        """,
                        dim_rows,
                    )
                    dim_ids = [r[0] for r in dim_rows]
                    cur.execute("DELETE FROM dim_products WHERE NOT (product_id = ANY(%s));", (dim_ids,))
                else:
                    cur.execute("DELETE FROM dim_products;")

                if fact_rows:
                    execute_values(
                        cur,
                        """
                        INSERT INTO fact_price_history (
                            event_id, product_id, wishlist_id, source,
                            price_brl, original_price, original_currency, fx_rate_to_brl,
                            availability_text, scraper_mode, collected_at, dt
                        ) VALUES %s
                        ON CONFLICT (event_id) DO UPDATE SET
                            product_id = EXCLUDED.product_id,
                            wishlist_id = EXCLUDED.wishlist_id,
                            source = EXCLUDED.source,
                            price_brl = EXCLUDED.price_brl,
                            original_price = EXCLUDED.original_price,
                            original_currency = EXCLUDED.original_currency,
                            fx_rate_to_brl = EXCLUDED.fx_rate_to_brl,
                            availability_text = EXCLUDED.availability_text,
                            scraper_mode = EXCLUDED.scraper_mode,
                            collected_at = EXCLUDED.collected_at,
                            dt = EXCLUDED.dt;
                        """,
                        fact_rows,
                    )

                if promo_rows:
                    execute_values(
                        cur,
                        """
                        INSERT INTO gold_promo_opportunities (
                            product_id, wishlist_id, product_name, source, external_product_id,
                            url, active, current_price_brl, target_price_brl,
                            avg_price_30d_brl, min_price_historical_brl, max_price_historical_brl,
                            samples_30d, discount_vs_avg_30d_pct, discount_vs_target_pct,
                            is_below_target, is_15pct_below_avg_30d, is_promo_opportunity,
                            last_collected_at, updated_at
                        ) VALUES %s
                        ON CONFLICT (product_id) DO UPDATE SET
                            wishlist_id = EXCLUDED.wishlist_id,
                            product_name = EXCLUDED.product_name,
                            source = EXCLUDED.source,
                            external_product_id = EXCLUDED.external_product_id,
                            url = EXCLUDED.url,
                            active = EXCLUDED.active,
                            current_price_brl = EXCLUDED.current_price_brl,
                            target_price_brl = EXCLUDED.target_price_brl,
                            avg_price_30d_brl = EXCLUDED.avg_price_30d_brl,
                            min_price_historical_brl = EXCLUDED.min_price_historical_brl,
                            max_price_historical_brl = EXCLUDED.max_price_historical_brl,
                            samples_30d = EXCLUDED.samples_30d,
                            discount_vs_avg_30d_pct = EXCLUDED.discount_vs_avg_30d_pct,
                            discount_vs_target_pct = EXCLUDED.discount_vs_target_pct,
                            is_below_target = EXCLUDED.is_below_target,
                            is_15pct_below_avg_30d = EXCLUDED.is_15pct_below_avg_30d,
                            is_promo_opportunity = EXCLUDED.is_promo_opportunity,
                            last_collected_at = EXCLUDED.last_collected_at,
                            updated_at = EXCLUDED.updated_at;
                        """,
                        promo_rows,
                    )
                    promo_ids = [r[0] for r in promo_rows]
                    cur.execute(
                        "DELETE FROM gold_promo_opportunities WHERE NOT (product_id = ANY(%s));",
                        (promo_ids,),
                    )
                else:
                    cur.execute("DELETE FROM gold_promo_opportunities;")

        print(
            "[OK] Synchronized Gold tables to PostgreSQL: "
            f"dim_products={len(dim_rows)}, fact_price_history={len(fact_rows)}, "
            f"gold_promo_opportunities={len(promo_rows)}"
        )
    finally:
        conn.close()


def run_silver_to_gold() -> int:
    from delta.tables import DeltaTable
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    silver_bucket = os.environ.get("S3_BUCKET_SILVER", "silver")
    gold_bucket = os.environ.get("S3_BUCKET_GOLD", "gold")
    usd_to_brl = Decimal(os.environ.get("USD_TO_BRL_FALLBACK_RATE", "5.50"))
    pg_params = _get_pg_params()

    paths = build_medallion_paths(silver_bucket=silver_bucket, gold_bucket=gold_bucket)
    silver_path = paths["silver_prices"]
    dim_path = paths["gold_dim_products"]
    fact_path = paths["gold_fact_price_history"]
    promo_path = paths["gold_promo_opportunities"]

    _apply_gold_migration(pg_params)

    spark = _build_spark_session()
    try:
        if not DeltaTable.isDeltaTable(spark, silver_path):
            print(f"[INFO] Silver Delta table not found at {silver_path}. Nothing to curate.")
            return 0

        silver_df = spark.read.format("delta").load(silver_path).cache()

        jdbc_url = f"jdbc:postgresql://{pg_params['host']}:{pg_params['port']}/{pg_params['dbname']}"
        wishlist_raw_df = (
            spark.read.format("jdbc")
            .option("url", jdbc_url)
            .option("dbtable", "wishlist")
            .option("user", pg_params["user"])
            .option("password", pg_params["password"])
            .option("driver", "org.postgresql.Driver")
            .load()
        )

        # Normalize wishlist fields + compute target_price_brl and deterministic product_id
        source_w = F.lower(F.trim(F.col("source")))
        ext_w = F.when(
            F.trim(F.col("external_product_id")).isNotNull()
            & (F.trim(F.col("external_product_id")) != ""),
            F.when(source_w == F.lit("amazon"), F.upper(F.trim(F.col("external_product_id")))).otherwise(
                F.trim(F.col("external_product_id"))
            ),
        ).otherwise(F.lit(None).cast("string"))

        wishlist_dedup_win = Window.partitionBy("product_id").orderBy(
            F.col("active").desc(),
            F.col("wishlist_id").asc(),
        )
        wishlist_df = (
            wishlist_raw_df.select(
                F.col("id").cast("long").alias("wishlist_id"),
                F.col("product_name").cast("string").alias("product_name"),
                source_w.alias("source"),
                ext_w.alias("external_product_id"),
                F.col("url").cast("string").alias("url"),
                F.col("target_price").cast("decimal(12,2)").alias("target_price_original"),
                F.upper(F.trim(F.col("currency"))).cast("string").alias("target_currency"),
                F.col("active").cast("boolean").alias("active"),
            )
            .withColumn(
                "product_id",
                F.concat(
                    F.col("source"),
                    F.lit(":"),
                    F.coalesce(
                        F.col("external_product_id"),
                        F.concat(F.lit("wishlist_"), F.col("wishlist_id").cast("string")),
                    ),
                ),
            )
            .withColumn(
                "target_price_brl",
                F.when(
                    F.col("target_currency") == F.lit("USD"),
                    F.round(
                        F.col("target_price_original") * F.lit(str(usd_to_brl)).cast("decimal(10,4)"),
                        2,
                    ).cast("decimal(12,2)"),
                ).otherwise(F.col("target_price_original")),
            )
            .withColumn("_w_rn", F.row_number().over(wishlist_dedup_win))
            .filter(F.col("_w_rn") == 1)
            .drop("_w_rn")
            .cache()
        )

        # Latest scraped observation per product_id
        latest_win = Window.partitionBy("product_id").orderBy(
            F.col("collected_at").desc(),
            F.col("event_id").desc(),
        )
        latest_silver_df = (
            silver_df.withColumn("_rn", F.row_number().over(latest_win))
            .filter(F.col("_rn") == 1)
            .select(
                F.col("product_id"),
                F.col("scraped_title").alias("latest_scraped_title"),
                F.col("price_brl").alias("current_price_brl"),
                F.col("collected_at").alias("last_collected_at"),
            )
        )

        # 1. dim_products
        dim_products_df = (
            wishlist_df.alias("w")
            .join(latest_silver_df.alias("ls"), on="product_id", how="left")
            .select(
                F.col("w.product_id"),
                F.col("w.wishlist_id"),
                F.col("w.source"),
                F.col("w.external_product_id"),
                F.col("w.product_name"),
                F.col("ls.latest_scraped_title"),
                F.col("w.url"),
                F.col("w.target_price_brl"),
                F.col("w.target_price_original"),
                F.col("w.target_currency"),
                F.col("w.active"),
                F.current_timestamp().alias("updated_at"),
            )
            .cache()
        )

        # 2. fact_price_history
        fact_price_history_df = (
            silver_df.select(
                F.col("event_id"),
                F.col("product_id"),
                F.col("wishlist_id"),
                F.col("source"),
                F.col("price_brl"),
                F.col("original_price"),
                F.col("original_currency"),
                F.col("fx_rate_to_brl"),
                F.col("availability_text"),
                F.col("scraper_mode"),
                F.col("collected_at"),
                F.col("dt"),
            )
            .cache()
        )

        # 3. gold_promo_opportunities (30-day rolling avg + historical min/max + % discount + alert flags)
        hist_stats_df = silver_df.groupBy("product_id").agg(
            F.min("price_brl").cast("decimal(12,2)").alias("min_price_historical_brl"),
            F.max("price_brl").cast("decimal(12,2)").alias("max_price_historical_brl"),
        )

        rolling_30d_df = (
            silver_df.alias("s")
            .join(
                latest_silver_df.select("product_id", "last_collected_at").alias("l"),
                on="product_id",
                how="inner",
            )
            .filter(
                F.col("s.collected_at")
                >= (F.col("l.last_collected_at") - F.expr("INTERVAL 30 DAYS"))
            )
            .groupBy("product_id")
            .agg(
                F.round(F.avg("s.price_brl"), 2).cast("decimal(12,2)").alias("avg_price_30d_brl"),
                F.count("s.event_id").cast("integer").alias("samples_30d"),
            )
        )

        promo_opportunities_df = (
            wishlist_df.alias("w")
            .join(latest_silver_df.alias("ls"), on="product_id", how="inner")
            .join(hist_stats_df.alias("hs"), on="product_id", how="inner")
            .join(rolling_30d_df.alias("r30"), on="product_id", how="inner")
            .withColumn(
                "discount_vs_avg_30d_pct",
                F.round(
                    ((F.col("r30.avg_price_30d_brl") - F.col("ls.current_price_brl")) / F.col("r30.avg_price_30d_brl"))
                    * F.lit(100),
                    2,
                ).cast("decimal(8,2)"),
            )
            .withColumn(
                "discount_vs_target_pct",
                F.round(
                    ((F.col("w.target_price_brl") - F.col("ls.current_price_brl")) / F.col("w.target_price_brl"))
                    * F.lit(100),
                    2,
                ).cast("decimal(8,2)"),
            )
            .withColumn(
                "is_below_target",
                F.col("ls.current_price_brl") <= F.col("w.target_price_brl"),
            )
            .withColumn(
                "is_15pct_below_avg_30d",
                F.col("ls.current_price_brl")
                <= F.round(F.col("r30.avg_price_30d_brl") * F.lit("0.85").cast("decimal(4,2)"), 2),
            )
            .withColumn(
                "is_promo_opportunity",
                F.col("is_below_target") | F.col("is_15pct_below_avg_30d"),
            )
            .select(
                F.col("w.product_id"),
                F.col("w.wishlist_id"),
                F.col("w.product_name"),
                F.col("w.source"),
                F.col("w.external_product_id"),
                F.col("w.url"),
                F.col("w.active"),
                F.col("ls.current_price_brl"),
                F.col("w.target_price_brl"),
                F.col("r30.avg_price_30d_brl"),
                F.col("hs.min_price_historical_brl"),
                F.col("hs.max_price_historical_brl"),
                F.col("r30.samples_30d"),
                F.col("discount_vs_avg_30d_pct"),
                F.col("discount_vs_target_pct"),
                F.col("is_below_target"),
                F.col("is_15pct_below_avg_30d"),
                F.col("is_promo_opportunity"),
                F.col("ls.last_collected_at"),
                F.current_timestamp().alias("updated_at"),
            )
            .cache()
        )

        # Persist all 3 curated tables to SeaweedFS Gold Delta Lake
        dim_products_df.coalesce(1).write.format("delta").mode("overwrite").option(
            "overwriteSchema", "true"
        ).save(dim_path)
        print(f"[OK] Gold Delta written: {dim_path} (rows={dim_products_df.count()})")

        if DeltaTable.isDeltaTable(spark, fact_path):
            (
                DeltaTable.forPath(spark, fact_path)
                .alias("t")
                .merge(fact_price_history_df.coalesce(1).alias("s"), "t.event_id = s.event_id")
                .whenMatchedUpdateAll()
                .whenNotMatchedInsertAll()
                .execute()
            )
        else:
            (
                fact_price_history_df.coalesce(1)
                .write.format("delta")
                .mode("overwrite")
                .partitionBy("dt")
                .save(fact_path)
            )
        print(f"[OK] Gold Delta written: {fact_path} (rows={fact_price_history_df.count()})")

        promo_opportunities_df.coalesce(1).write.format("delta").mode("overwrite").option(
            "overwriteSchema", "true"
        ).save(promo_path)
        print(f"[OK] Gold Delta written: {promo_path} (rows={promo_opportunities_df.count()})")

        # Synchronize idempotently into PostgreSQL serving layer
        dim_rows = [tuple(row) for row in dim_products_df.collect()]
        fact_rows = [tuple(row) for row in fact_price_history_df.collect()]
        promo_rows = [tuple(row) for row in promo_opportunities_df.collect()]
        _sync_gold_to_postgres(pg_params, dim_rows, fact_rows, promo_rows)

        print("[INFO] Preview of gold_promo_opportunities:")
        promo_opportunities_df.select(
            "product_id",
            "product_name",
            "current_price_brl",
            "target_price_brl",
            "avg_price_30d_brl",
            "min_price_historical_brl",
            "discount_vs_avg_30d_pct",
            "is_promo_opportunity",
        ).show(truncate=False)

        silver_df.unpersist()
        wishlist_df.unpersist()
        dim_products_df.unpersist()
        fact_price_history_df.unpersist()
        promo_opportunities_df.unpersist()

        print("=== SILVER TO GOLD FINISHED ===")
        return 0
    finally:
        spark.stop()


if __name__ == "__main__":
    sys.exit(run_silver_to_gold())
