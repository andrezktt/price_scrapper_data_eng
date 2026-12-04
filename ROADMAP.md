# ROADMAP — Price Scrapper Data Engineering

Documentação viva do projeto **Price Scrapper - Data Engineering**, seguindo as diretrizes de [GEMINI.md](GEMINI.md).

---

## Status Geral das Etapas

| Etapa | Branch | Escopo | Status |
| :--- | :--- | :--- | :--- |
| **Etapa 1** | `feat/etapa-1-infra-docker` | Infraestrutura base (Docker Compose: Postgres, SeaweedFS S3, Kafka KRaft, Spark + Delta, Airflow) | Concluída |
| **Etapa 2** | `feat/etapa-2-wishlist-streamlit` | Cadastro de produtos (`wishlist` no Postgres + interface inicial Streamlit) | Concluída |
| **Etapa 3** | `feat/etapa-3-bronze-ingestion` | Pipeline de ingestão Bronze (Coletor Python/Playwright -> Kafka -> SeaweedFS Bronze `raw`) | Concluída |
| **Etapa 4** | `feat/etapa-4-pyspark-silver-gold` | Transformações PySpark Delta Lake (Silver `cleaned`, Gold `curated` + carga no Postgres) | Concluída |
| **Etapa 5** | `feat/etapa-5-airflow-telegram` | Orquestração no Airflow + Bot Telegram com idempotência (`alert_history`) | Concluída |
| **Etapa 6** | `feat/etapa-6-streamlit-dashboard` | Dashboard analítico completo no Streamlit + documentação final | Implementada (aguardando validação de container) |

---

## Matriz de Versões e Decisões Técnicas

| Componente | Imagem / Versão | Decisão Técnica |
| :--- | :--- | :--- |
| **PostgreSQL** | `postgres:16-alpine` | Container único com 2 databases (`airflow` e `price_monitor`) criados via `infra/postgres/init.sql`. |
| **SeaweedFS (S3)** | `chrislusf/seaweedfs:3.79` | Executado em modo `weed server -filer -s3 -master.volumeSizeLimitMB=256 -volume.max=0` com `s3.json`; buckets `bronze`, `silver`, `gold` criados de forma idempotente via `seaweedfs-init`. |
| **Apache Kafka** | `apache/kafka:3.8.1` | Modo **KRaft** (sem ZooKeeper), listeners `INTERNAL://kafka:9092` e `EXTERNAL://localhost:29092`; tópico `ecommerce.prices.raw` criado via `kafka-init`. |
| **Apache Spark** | `apache/spark:3.5.3-python3` | Dockerfile customizado pré-baixando JARs compatíveis com Hadoop `3.3.4`: `delta-spark_2.12:3.2.1`, `delta-storage:3.2.1`, `hadoop-aws:3.3.4`, `aws-java-sdk-bundle:1.12.262`, `spark-sql-kafka-0-10_2.12:3.5.3`, `postgresql:42.7.4`. |
| **Delta Lake + S3A** | `delta-spark==3.2.1` | `fs.s3a.path.style.access=true`, `S3SingleDriverLogStore` e credenciais via `SimpleAWSCredentialsProvider` + `EnvironmentVariableCredentialsProvider`. |
| **Apache Airflow** | `apache/airflow:2.10.4-python3.11` | `LocalExecutor` com metadados no Postgres + SDK Python `docker==7.1.0` no scheduler (acionando `collector` e `spark-submit` sem duplicar Java/Playwright na imagem). |
| **Streamlit** | `python:3.11-slim` (`streamlit==1.40.2`) | Executa migrações SQL idempotentes (`infra/postgres/migrations/*.sql`) no startup e expõe gestão da `wishlist` na porta `8501`. |
| **Coletor (Scraper)** | `mcr.microsoft.com/playwright/python:v1.49.0-jammy` | Serviço on-demand (`profiles: ["jobs"]`) com modos `mock` e `playwright` (atrasos aleatórios, headers realistas, detecção de CAPTCHA sem bypass) publicando em `ecommerce.prices.raw`. |

---

## Detalhamento das Etapas

### Etapa 1 — Infraestrutura Base (Docker Compose)
- **Objetivo:** Subir rede compartilhada `price_scrapper_net` com todos os serviços core saudáveis e validar leitura/escrita Delta Lake no SeaweedFS S3.
- **Critérios de aceite:**
  - `docker compose up -d` com containers `healthy`.
  - Databases `airflow` e `price_monitor` disponíveis no PostgreSQL.
  - Buckets `bronze`, `silver` e `gold` criados no SeaweedFS S3.
  - Tópico `ecommerce.prices.raw` criado no Kafka.
  - Smoke test PySpark (`scripts/smoke_test_etapa1.py`) gravando e lendo tabela Delta em `s3a://bronze/_smoke_test`.

### Etapa 2 — Cadastro de Produtos (`wishlist` no Postgres + Streamlit Inicial)
- **Objetivo:** Criar tabela `wishlist` no PostgreSQL e interface Streamlit para cadastro, edição de preço-alvo e ativação/desativação de URLs da Amazon e AliExpress.

### Etapa 3 — Pipeline de Ingestão Bronze
- **Objetivo:** Coletor Python 3.11+ (Playwright com intervalos aleatórios e headers realistas + modo mock para testes) lendo exclusivamente URLs ativas da `wishlist`, publicando no Kafka (`ecommerce.prices.raw`) e persistindo na Bronze (`s3a://bronze/raw/source=<loja>/dt=YYYY-MM-DD/`).

### Etapa 4 — Transformações PySpark (Silver e Gold + Carga no Postgres)
- **Objetivo:**
  - **Silver (`cleaned`):** schema enforcement, deduplicação, limpeza monetária (`"R$ 1.299,90"` -> `1299.90`), conversão USD -> BRL e normalização de identificadores (ASIN).
  - **Gold (`curated`):** Delta Lake + sync PostgreSQL para `dim_products`, `fact_price_history` e `gold_promo_opportunities` (média móvel 30d, menor preço histórico e percentual de desconto).

### Etapa 5 — Orquestração no Airflow + Bot Telegram (`alert_history`)
- **Objetivo:** DAGs do Airflow orquestrando o pipeline completo e serviço de alertas Telegram respeitando a regra de idempotência (`preco_atual <= preco_alvo` OU `preco_atual <= media_30d * 0.85`, sem envio duplicado para o mesmo produto e faixa de preço nas últimas 24 horas).

### Etapa 6 — Dashboard Analítico Completo no Streamlit
- **Objetivo:** Painel multipágina com KPIs, séries temporais vs. preço-alvo e média de 30 dias, oportunidades (`gold_promo_opportunities`), gestão da `wishlist`, log de `alert_history` e documentação final.

---

## Comandos Úteis (Etapa 1)

```bash
# 1. Preparar variáveis de ambiente locais (não versionado)
cp .env.example .env

# 2. Validar sintaxe do Compose, construir imagens e subir serviços
docker compose config
docker compose build
docker compose up -d

# 3. Verificar status dos containers
docker compose ps

# 4. Executar smoke test (Delta Lake + SeaweedFS S3 + Postgres + Kafka)
docker compose exec spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  /opt/spark/scripts/smoke_test_etapa1.py

# 5. Derrubar ambiente (preservando volumes) ou limpando volumes
docker compose down
# docker compose down -v
```

## Comandos Úteis (Etapa 2)

```bash
# Subir/reconstruir apenas o serviço Streamlit conectado ao Postgres existente
docker compose up -d --build streamlit

# Verificar saúde do Streamlit
curl -fsS http://localhost:8501/_stcore/health

# Conferir tabela wishlist e registros no PostgreSQL
docker compose exec postgres psql -U price_admin -d price_monitor -c "\d wishlist"
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT id, product_name, source, external_product_id, target_price, currency, active FROM wishlist;"

# Rodar testes unitários
python3 -m unittest discover -s tests -v
```

## Comandos Úteis (Etapa 3)

```bash
# 1. Atualizar mounts de /opt/spark/jobs nos containers Spark e buildar coletor
docker compose up -d spark-master spark-worker
docker compose --profile jobs build collector

# 2. Executar coletor em modo mock (ou sobrescrevendo SCRAPER_MODE=playwright)
docker compose --profile jobs run --rm collector
# docker compose --profile jobs run --rm -e SCRAPER_MODE=playwright collector

# 3. Ingerir mensagens do Kafka para a camada Bronze Delta no SeaweedFS
docker compose exec spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  /opt/spark/jobs/kafka_to_bronze.py

# 4. Inspecionar partições source=<loja>/dt=YYYY-MM-DD/ no Filer do SeaweedFS
curl -fsS "http://localhost:8888/buckets/bronze/raw/?pretty=y"
```

## Comandos Úteis (Etapa 4)

```bash
# 1. Atualizar mounts/envs do spark-master (migrations + USD_TO_BRL_FALLBACK_RATE)
docker compose up -d spark-master spark-worker

# 2. Rodar transformação Bronze -> Silver Delta (SeaweedFS)
docker compose exec spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  /opt/spark/jobs/bronze_to_silver.py

# 3. Rodar transformação Silver -> Gold Delta + carga idempotente no PostgreSQL
docker compose exec spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  /opt/spark/jobs/silver_to_gold.py

# 4. Validar tabelas Gold no PostgreSQL
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT product_id, product_name, target_price_brl, active FROM dim_products;"
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT product_id, price_brl, original_currency, scraper_mode, collected_at FROM fact_price_history ORDER BY collected_at;"
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT product_id, current_price_brl, target_price_brl, avg_price_30d_brl, min_price_historical_brl, discount_vs_avg_30d_pct, is_promo_opportunity FROM gold_promo_opportunities;"
```

## Comandos Úteis (Etapa 5)

```bash
# 1. Reconstruir e subir serviços do Airflow com DAG, alerts e Docker SDK
docker compose up -d --build airflow-init airflow-webserver airflow-scheduler

# 2. Verificar se a DAG foi carregada sem erros de import
docker compose exec airflow-scheduler airflow dags list
docker compose exec airflow-scheduler airflow dags list-import-errors

# 3. Executar a DAG ponta a ponta (usando modo mock ou playwright via conf)
docker compose exec airflow-scheduler airflow dags unpause price_monitor_medallion_pipeline
docker compose exec airflow-scheduler airflow dags trigger price_monitor_medallion_pipeline --conf '{"scraper_mode": "mock"}'

# 4. Testar o serviço de alertas diretamente (e reexecutar para confirmar idempotência 24h)
docker compose exec airflow-scheduler python -m alerts.main

# 5. Conferir registros gravados em alert_history no PostgreSQL
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT id, product_id, alerted_price, target_price, avg_price_30d, trigger_reason, status, sent_at FROM alert_history ORDER BY sent_at DESC;"
```

## Comandos Úteis (Etapa 6)

```bash
# 1. Reconstruir e subir o dashboard multipágina Streamlit
docker compose up -d --build streamlit

# 2. Verificar saúde do container Streamlit
curl -fsS http://localhost:8501/_stcore/health

# 3. Rodar a suíte completa de testes unitários
python3 -m unittest discover -s tests -v
```

---

## Checkpoints

- **Etapa 1 (`feat/etapa-1-infra-docker`) — Concluída (2026-12-03):**
  - **Implementado:** `.gitignore`, `.antigravityignore`, `.env.example`, `docker-compose.yml`, `infra/postgres/init.sql`, `infra/seaweedfs/s3.json`, `infra/seaweedfs/init_buckets.py`, `infra/spark/Dockerfile`, `infra/spark/conf/spark-defaults.conf`, `infra/airflow/Dockerfile` e `scripts/smoke_test_etapa1.py`.
  - **Validado em runtime:** todos os 10 containers da stack subiram saudáveis (`postgres`, `seaweedfs`, `kafka`, `spark-master`, `spark-worker`, `airflow-webserver`, `airflow-scheduler` + init containers `seaweedfs-init`, `kafka-init` e `airflow-init` com exit 0); databases `airflow` e `price_monitor` verificados; tópico `ecommerce.prices.raw` (3 partições) criado; `smoke_test_etapa1.py` passou validando escrita/leitura Delta Lake ACID (`versions=[1, 0]`, `rows=3`) em `s3a://bronze/_smoke_test/etapa1_delta` e driver JDBC PostgreSQL no Spark; Airflow `/health` retornou `metadatabase=healthy` e `scheduler=healthy`.
  - **Nota técnica:** corrigido `entrypoint: /bin/bash` no serviço `airflow-init` para evitar conflito com o `/entrypoint` da imagem oficial do Airflow (`exit 2`).
- **Etapa 2 (`feat/etapa-2-wishlist-streamlit`) — Concluída (2026-12-03):**
  - **Implementado:** migração SQL idempotente `infra/postgres/migrations/001_create_wishlist.sql`, camada de acesso/validação (`app/db.py`, `app/validators.py`, `app/wishlist_repository.py`), interface Streamlit (`app/streamlit_app.py`), container (`app/Dockerfile`, `app/requirements.txt`, serviço `streamlit` no `docker-compose.yml`) e 16 testes unitários (`tests/test_wishlist_validators.py`, `tests/test_wishlist_repository.py`).
  - **Validado em runtime:** 16/16 testes unitários passando (`unittest`), container `ps-streamlit` saudável na porta `8501`, migração automática da tabela `wishlist` no banco `price_monitor` e fluxo completo de cadastro/edição/toggle/exclusão refletido corretamente no PostgreSQL.
- **Etapa 3 (`feat/etapa-3-bronze-ingestion`) — Concluída (2026-12-03):**
  - **Implementado:** coletor Python (`collector/models.py`, `collector/parsers.py`, `collector/scrapers.py`, `collector/producer.py`, `collector/main.py`, `collector/Dockerfile`, `collector/requirements.txt`), serviço on-demand `collector` (`profiles: ["jobs"]`), job PySpark incremental `spark_jobs/kafka_to_bronze.py` e 13 novos testes unitários/contrato (total 29/29 passando).
  - **Validado em runtime:** coletor testado em modo `mock` (`total=2, ok=2`) e `playwright` real (Amazon coletado ao vivo `R$269,87`, AliExpress `blocked_captcha` tratado sem queda + delay anti-bot `4.25s`); 4 eventos confirmados no tópico `ecommerce.prices.raw`; 1ª execução do `kafka_to_bronze.py` ingeriu 4 eventos em `s3a://bronze/raw` particionados em `source=amazon/dt=2026-12-03/` e `source=aliexpress/dt=2026-12-03/`; 2ª execução confirmou idempotência (`No new events`, mantendo `total_rows=4`).
  - **Nota técnica:** adotada leitura batch incremental do Kafka + `left_anti` join por `(kafka_topic, kafka_partition, kafka_offset)` contra o próprio Delta Lake `s3a://bronze/raw`, evitando `ParentNotDirectoryException` do `FileContextBasedCheckpointFileManager` do Spark Streaming com diretórios S3A no SeaweedFS 3.79.
- **Etapa 4 (`feat/etapa-4-pyspark-silver-gold`) — Concluída (2026-12-03):**
  - **Implementado:** migração SQL idempotente `infra/postgres/migrations/002_create_gold_tables.sql` (`dim_products`, `fact_price_history`, `gold_promo_opportunities`), regras puras e contratos em `spark_jobs/transformations.py`, job PySpark `spark_jobs/bronze_to_silver.py` (schema enforcement, limpeza monetária, conversão USD -> BRL, normalização de ASIN/Item ID e `MERGE INTO` em `s3a://silver/cleaned/prices`), job PySpark `spark_jobs/silver_to_gold.py` (Delta Lake em `s3a://gold/curated/...` + UPSERT transacional idempotente no PostgreSQL) e 9 novos testes unitários (total 38/38 passando).
  - **Validado em runtime:** execução de `bronze_to_silver.py` e `silver_to_gold.py`, reexecução idempotente sem duplicação em Delta Lake e PostgreSQL, e verificação das 3 tabelas Gold (`dim_products`, `fact_price_history`, `gold_promo_opportunities`) no banco `price_monitor`.
  - **Notas técnicas:** (1) simplificada `_clean_price_expression` em `bronze_to_silver.py` para evitar estouro de 64 KB no codegen Janino do Spark, adicionando `.coalesce(1)` e timeouts explícitos no S3A; (2) ajustado SeaweedFS para `-volume.max=0 -master.volumeSizeLimitMB=256`, eliminando o esgotamento de volumes entre collections multi-bucket (`bronze`, `silver`, `gold`).
- **Etapa 5 (`feat/etapa-5-airflow-telegram`) — Concluída (2026-12-03):**
  - **Implementado:** migração SQL idempotente `infra/postgres/migrations/003_create_alert_history.sql`, pacote `alerts/` (`rules.py`, `telegram_client.py`, `service.py`, `main.py`) com regra `preco_atual <= preco_alvo` OU `preco_atual <= media_30d * 0.85` e idempotência de 24h por produto/faixa de preço (suportando `dry_run` automático sem credenciais), DAG `airflow/dags/price_monitor_pipeline.py` (`price_monitor_medallion_pipeline`), atualização do `infra/airflow/Dockerfile` (`docker==7.1.0`) e `docker-compose.yml`, além de 13 novos testes unitários (`tests/test_alerts.py`, `tests/test_airflow_dag.py`).
  - **Validado em runtime:** rebuild leve do Airflow (`docker==7.1.0`), carregamento da DAG `price_monitor_medallion_pipeline` sem erros de import, execução end-to-end das 5 tasks orquestradas (`collect_wishlist_prices` -> `kafka_to_bronze` -> `bronze_to_silver` -> `silver_to_gold` -> `dispatch_telegram_alerts`) e confirmação de idempotência de 24h em `alert_history`.
- **Etapa 6 (`feat/etapa-6-streamlit-dashboard`) — Implementada (aguardando validação de container):**
  - **Implementado:** camada analítica `app/analytics_repository.py`, gráficos Altair interativos em `app/charts.py`, dashboard multipágina em `app/streamlit_app.py` + `app/views/` (`overview.py`, `price_history.py`, `wishlist_manager.py`, `alerts_log.py`), documentação final completa `README.md` (incluindo guia do Bot Telegram e uso diário/agendamento no Windows) e 6 novos testes unitários (`tests/test_analytics_repository.py`, total 57/57 passando).
  - **Validado localmente:** `py_compile`, 57/57 testes unitários passando (`unittest`) e `docker compose --profile jobs config --quiet`.
  - **Pendente de validação em runtime:** rebuild do container `streamlit`, healthcheck `:8501` e navegação nas 4 visões do dashboard.
