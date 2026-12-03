FROM apache/spark:3.5.3-python3

USER root

# Ensure curl is available for fetching Maven artifacts
RUN if ! command -v curl >/dev/null 2>&1; then \
        apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*; \
    fi

# Pre-download compatible JARs for Spark 3.5.3 (Hadoop 3.3.4, Scala 2.12):
# - Delta Lake 3.2.1
# - Hadoop AWS 3.3.4 + AWS Java SDK Bundle 1.12.262 (matches bundled Hadoop 3.3.4)
# - Spark SQL Kafka 0-10 3.5.3 + transitive Kafka clients / token provider / commons-pool2
# - PostgreSQL JDBC 42.7.4
ARG MAVEN_BASE=https://repo1.maven.org/maven2
RUN set -eux; \
    JARS_DIR=/opt/spark/jars; \
    curl -fsSL -o "${JARS_DIR}/delta-spark_2.12-3.2.1.jar" \
        "${MAVEN_BASE}/io/delta/delta-spark_2.12/3.2.1/delta-spark_2.12-3.2.1.jar"; \
    curl -fsSL -o "${JARS_DIR}/delta-storage-3.2.1.jar" \
        "${MAVEN_BASE}/io/delta/delta-storage/3.2.1/delta-storage-3.2.1.jar"; \
    curl -fsSL -o "${JARS_DIR}/hadoop-aws-3.3.4.jar" \
        "${MAVEN_BASE}/org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar"; \
    curl -fsSL -o "${JARS_DIR}/aws-java-sdk-bundle-1.12.262.jar" \
        "${MAVEN_BASE}/com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar"; \
    curl -fsSL -o "${JARS_DIR}/spark-sql-kafka-0-10_2.12-3.5.3.jar" \
        "${MAVEN_BASE}/org/apache/spark/spark-sql-kafka-0-10_2.12/3.5.3/spark-sql-kafka-0-10_2.12-3.5.3.jar"; \
    curl -fsSL -o "${JARS_DIR}/spark-token-provider-kafka-0-10_2.12-3.5.3.jar" \
        "${MAVEN_BASE}/org/apache/spark/spark-token-provider-kafka-0-10_2.12/3.5.3/spark-token-provider-kafka-0-10_2.12-3.5.3.jar"; \
    curl -fsSL -o "${JARS_DIR}/kafka-clients-3.4.1.jar" \
        "${MAVEN_BASE}/org/apache/kafka/kafka-clients/3.4.1/kafka-clients-3.4.1.jar"; \
    curl -fsSL -o "${JARS_DIR}/commons-pool2-2.11.1.jar" \
        "${MAVEN_BASE}/org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar"; \
    curl -fsSL -o "${JARS_DIR}/postgresql-42.7.4.jar" \
        "${MAVEN_BASE}/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar"

# Install delta-spark Python bindings without replacing bundled PySpark 3.5.3
RUN python3 -m pip install --no-cache-dir --no-deps delta-spark==3.2.1 && \
    python3 -m pip install --no-cache-dir importlib-metadata psycopg2-binary

COPY conf/spark-defaults.conf /opt/spark/conf/spark-defaults.conf
RUN chown -R spark:spark /opt/spark/conf /opt/spark/jars

USER spark
