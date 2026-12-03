"""Etapa 1 Smoke Test: validates Spark + Delta Lake + SeaweedFS S3 + PostgreSQL + Kafka connectivity."""

from __future__ import annotations

import os
import socket
import sys

import psycopg2
from delta.tables import DeltaTable
from pyspark.sql import SparkSession


def check_tcp(host: str, port: int, label: str) -> None:
    with socket.create_connection((host, port), timeout=5):
        print(f"[OK] TCP connectivity verified for {label} ({host}:{port})")


def check_postgres() -> None:
    host = os.environ.get("POSTGRES_HOST", "postgres")
    port = int(os.environ.get("POSTGRES_PORT", "5432"))
    user = os.environ.get("POSTGRES_USER", "price_admin")
    password = os.environ.get("POSTGRES_PASSWORD", "change_me_postgres_dev")
    app_db = os.environ.get("APP_DB_NAME", "price_monitor")
    airflow_db = os.environ.get("AIRFLOW_DB_NAME", "airflow")

    conn = psycopg2.connect(host=host, port=port, user=user, password=password, dbname=app_db)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT datname FROM pg_database WHERE datname IN (%s, %s);", (app_db, airflow_db))
            found = sorted(row[0] for row in cur.fetchall())
            assert found == sorted([app_db, airflow_db]), f"Expected DBs {[app_db, airflow_db]}, got {found}"
            print(f"[OK] PostgreSQL verified databases: {found}")
    finally:
        conn.close()


def check_spark_delta_and_jdbc() -> None:
    endpoint = os.environ.get("SEAWEEDFS_S3_ENDPOINT", "http://seaweedfs:8333")
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "seaweedfs_admin")
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "seaweedfs_secret_dev")
    bronze_bucket = os.environ.get("S3_BUCKET_BRONZE", "bronze")

    pg_host = os.environ.get("POSTGRES_HOST", "postgres")
    pg_port = os.environ.get("POSTGRES_PORT", "5432")
    pg_user = os.environ.get("POSTGRES_USER", "price_admin")
    pg_password = os.environ.get("POSTGRES_PASSWORD", "change_me_postgres_dev")
    app_db = os.environ.get("APP_DB_NAME", "price_monitor")

    spark = (
        SparkSession.builder.appName("Etapa1SmokeTest")
        .config("spark.hadoop.fs.s3a.endpoint", endpoint)
        .config("spark.hadoop.fs.s3a.access.key", access_key)
        .config("spark.hadoop.fs.s3a.secret.key", secret_key)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .getOrCreate()
    )

    try:
        delta_path = f"s3a://{bronze_bucket}/_smoke_test/etapa1_delta"

        # 1. Write initial Delta table to SeaweedFS S3
        df_initial = spark.createDataFrame(
            [
                ("amazon", "B09V3KXJPB", 1299.90),
                ("aliexpress", "100500123456", 249.50),
            ],
            ["source", "product_code", "price_brl"],
        )
        df_initial.write.format("delta").mode("overwrite").save(delta_path)
        print(f"[OK] Delta Lake write succeeded at {delta_path}")

        # 2. Append a second commit to verify ACID Delta log handling on S3A
        df_append = spark.createDataFrame(
            [("amazon", "B09V3KXJPB", 1199.90)],
            ["source", "product_code", "price_brl"],
        )
        df_append.write.format("delta").mode("append").save(delta_path)

        # 3. Read back and verify Delta table history + row count
        df_read = spark.read.format("delta").load(delta_path)
        count = df_read.count()
        assert count == 3, f"Expected 3 rows from Delta table, got {count}"

        delta_table = DeltaTable.forPath(spark, delta_path)
        versions = [row["version"] for row in delta_table.history().select("version").collect()]
        assert len(versions) >= 2, f"Expected >= 2 Delta versions, got {versions}"
        print(f"[OK] Delta Lake read & ACID history verified: rows={count}, versions={versions}")

        # 4. Verify PostgreSQL JDBC driver inside Spark
        jdbc_url = f"jdbc:postgresql://{pg_host}:{pg_port}/{app_db}"
        jdbc_df = (
            spark.read.format("jdbc")
            .option("url", jdbc_url)
            .option("dbtable", "(SELECT 1 AS status_ok) AS t")
            .option("user", pg_user)
            .option("password", pg_password)
            .option("driver", "org.postgresql.Driver")
            .load()
        )
        status_val = jdbc_df.collect()[0]["status_ok"]
        assert status_val == 1, f"Expected JDBC status_ok=1, got {status_val}"
        print("[OK] Spark PostgreSQL JDBC connectivity verified")
    finally:
        spark.stop()


def main() -> int:
    check_tcp("seaweedfs", 8333, "SeaweedFS S3")
    check_tcp("kafka", 9092, "Kafka Broker")
    check_tcp("postgres", 5432, "PostgreSQL")
    check_postgres()
    check_spark_delta_and_jdbc()
    print("=== ETAPA 1 SMOKE TEST PASSED ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
