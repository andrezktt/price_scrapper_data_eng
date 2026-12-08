# Price Scrapper — Data Engineering Lakehouse

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Apache Spark](https://img.shields.io/badge/Apache%20Spark-3.5.3-E25A1C?style=flat-square&logo=apachespark&logoColor=white)
![Delta Lake](https://img.shields.io/badge/Delta%20Lake-3.2.1-00ADD8?style=flat-square&logo=databricks&logoColor=white)
![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-3.8.1%20KRaft-231F20?style=flat-square&logo=apachekafka&logoColor=white)
![Apache Airflow](https://img.shields.io/badge/Apache%20Airflow-2.10.4-017CEE?style=flat-square&logo=apacheairflow&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![SeaweedFS](https://img.shields.io/badge/SeaweedFS-3.79%20S3-2E7D32?style=flat-square)
![Streamlit](https://img.shields.io/badge/Streamlit-1.40.2-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker%20Compose-v2-2496ED?style=flat-square&logo=docker&logoColor=white)

Pipeline completo de **Engenharia de Dados (Lakehouse Medalhão)** para monitoramento automatizado de preços na **Amazon** e **AliExpress**, com ingestão desacoplada por streaming, processamento distribuído ACID em **PySpark + Delta Lake** sobre **SeaweedFS S3**, orquestração via **Apache Airflow** (ou **Modo Efêmero** de baixíssimo consumo de RAM no Windows), **Serving Layer em PostgreSQL**, alertas idempotentes no **Telegram** e dashboard analítico multipágina em **Streamlit** (Dark & Light Mode).

---

## Sumário

- [Visão Executiva & Diferenciais](#visão-executiva--diferenciais)
- [Documentação Gráfica (Mermaid)](#documentação-gráfica-mermaid)
  - [1. Arquitetura Medalhão End-to-End](#1-arquitetura-medalhão-end-to-end)
  - [2. Sequência de Execução de um Ciclo](#2-sequência-de-execução-de-um-ciclo)
  - [3. Modelagem de Dados (Serving Layer PostgreSQL)](#3-modelagem-de-dados-serving-layer-postgresql)
  - [4. Árvore de Decisão e Idempotência dos Alertas Telegram](#4-árvore-de-decisão-e-idempotência-dos-alertas-telegram)
  - [5. Topologia de Containers & Modo Efêmero](#5-topologia-de-containers--modo-efêmero)
- [Stack Tecnológica e Portas Locais](#stack-tecnológica-e-portas-locais)
- [Decisões Arquiteturais (ADRs) e Consumo de RAM](#decisões-arquiteturais-adrs-e-consumo-de-ram)
- [Guia Completo de Execução](#guia-completo-de-execução)
  - [Pré-requisitos](#pré-requisitos)
  - [1. Instalação e Configuração Inicial](#1-instalação-e-configuração-inicial)
  - [2. Subir a Stack Completa (Modo Portfólio / Airflow 24/7)](#2-subir-a-stack-completa-modo-portfólio--airflow-247)
  - [3. Execução Manual Etapa por Etapa](#3-execução-manual-etapa-por-etapa)
  - [4. Configuração Real do Telegram Bot](#4-configuração-real-do-telegram-bot)
  - [5. Modo Efêmero Diário no Windows (~160 MB RAM ocioso)](#5-modo-efêmero-diário-no-windows-160-mb-ram-ocioso)
  - [6. Limpeza de Dados de Teste (Mock) Preservando a Wishlist](#6-limpeza-de-dados-de-teste-mock-preservando-a-wishlist)
- [Qualidade, Testes e Estrutura do Repositório](#qualidade-testes-e-estrutura-do-repositório)
- [Troubleshooting & Lições Aprendidas](#troubleshooting--lições-aprendidas)

---

## Visão Executiva & Diferenciais

- **Arquitetura Medalhão com Transações ACID:** separação estrita entre **Bronze** (`raw`, imutável e reprocessável sem novo scraping), **Silver** (`cleaned`, com schema enforcement, normalização de moeda e deduplicação via `MERGE INTO`) e **Gold** (`curated`, métricas analíticas sincronizadas via UPSERT transacional no PostgreSQL).
- **Idempotência Ponta a Ponta:** reexecutar qualquer etapa (`kafka_to_bronze`, `bronze_to_silver`, `silver_to_gold` ou `alerts`) nunca duplica registros no Data Lake, no PostgreSQL nem dispara spam no Telegram.
- **Coleta Ética e Anti-Bot:** coleta exclusivamente as URLs marcadas como `active = TRUE` na tabela `wishlist` (nunca varre categorias), aplica intervalos aleatórios entre requisições e headers realistas, além de registrar bloqueios de CAPTCHA (`blocked_captcha`) sem tentar burlá-los.
- **Operação Flexível (24/7 ou Efêmera):** suporta tanto orquestração contínua no **Apache Airflow** quanto execução efêmera *"Liga → Processa → Desliga"* no Windows, reduzindo o consumo ocioso de **~3,0 GB** para **~160 MB de RAM**.
- **Qualidade Verificada:** 58 testes unitários offline (stdlib `unittest`) cobrindo validadores, repositórios, parsers HTML/JSON-LD, contratos Bronze/Silver/Gold, regras de alerta 24h, topologia da DAG Airflow e camada analítica.

---

## Documentação Gráfica (Mermaid)

### 1. Arquitetura Medalhão End-to-End

```mermaid
flowchart LR
    subgraph Interface["Camada de Apresentação e Entrada"]
        UI["Streamlit Dashboard (:8501)\nVisão Geral · Histórico · Wishlist · Alertas"]
    end

    subgraph Serving["Serving Layer e Metadados"]
        PG[("PostgreSQL 16 (:5432)\nprice_monitor + airflow")]
    end

    subgraph Orchestration["Orquestração"]
        AF["Apache Airflow (:8088)\nprice_monitor_medallion_pipeline"]
        WIN["Windows Task Scheduler\nModo Efêmero (6h em 6h)"]
    end

    subgraph Ingestion["Ingestão e Buffer"]
        COL["Collector Python 3.11\nPlaywright / Mock + Anti-bot"]
        KFK["Apache Kafka 3.8.1 KRaft\necommerce.prices.raw (3 part.)"]
    end

    subgraph Lakehouse["Data Lakehouse — PySpark 3.5.3 + Delta Lake 3.2.1 (SeaweedFS S3 :8333)"]
        BRZ[("Bronze (raw)\ns3a://bronze/raw\nsource=loja/dt=YYYY-MM-DD")]
        SLV[("Silver (cleaned)\ns3a://silver/cleaned/prices\nBRL · ASIN · MERGE INTO")]
        GLD[("Gold (curated)\ns3a://gold/curated/\ndim · fact · promo")]
    end

    subgraph Notify["Notificações"]
        ALR["Alerts Service\nIdempotência 24h"]
        TG["Telegram Bot API\nNotificações HTML"]
    end

    UI -->|"CRUD wishlist"| PG
    PG -->|"URLs ativas"| COL
    AF -.->|"Orquestra 24/7"| COL
    WIN -.->|"Orquestra Efêmero"| COL
    COL -->|"JSON bruto"| KFK
    KFK -->|"Batch incremental (left_anti)"| BRZ
    BRZ -->|"Limpeza monetária + FX USD->BRL"| SLV
    SLV -->|"Média móvel 30d + Min histórico"| GLD
    PG -->|"wishlist (JDBC)"| GLD
    GLD -->|"UPSERT transacional"| PG
    PG -->|"gold_promo_opportunities + alert_history"| ALR
    ALR -->|"sendMessage (HTML)"| TG
    ALR -->|"Auditoria sent/dry_run/failed"| PG
    PG -->|"Leitura analítica"| UI
```

---

### 2. Sequência de Execução de um Ciclo

```mermaid
sequenceDiagram
    autonumber
    participant ORCH as Orquestrador (Airflow / PS1)
    participant PG as PostgreSQL (price_monitor)
    participant COL as Collector (Playwright)
    participant KFK as Kafka (ecommerce.prices.raw)
    participant SPK as PySpark + Delta (SeaweedFS)
    participant ALR as Alerts Service
    participant TG as Telegram Bot API

    ORCH->>COL: Inicia coleta (SCRAPER_MODE=playwright)
    COL->>PG: SELECT * FROM wishlist WHERE active = TRUE
    PG-->>COL: Lista de URLs ativas (Amazon / AliExpress)
    loop Para cada produto ativo (delay aleatório 3–8s)
        COL->>COL: Abre página, extrai preço/título ou marca blocked_captcha
        COL->>KFK: Publica evento JSON bruto (chave = product_id)
    end

    ORCH->>SPK: spark-submit kafka_to_bronze.py
    SPK->>KFK: Leitura batch (earliest -> latest)
    SPK->>SPK: left_anti join por (topic, partition, offset) vs Bronze
    SPK->>SPK: Append Delta em s3a://bronze/raw (source/dt)

    ORCH->>SPK: spark-submit bronze_to_silver.py
    SPK->>SPK: Filtra status=ok, limpa moeda, converte USD->BRL, normaliza ASIN
    SPK->>SPK: MERGE INTO s3a://silver/cleaned/prices por event_id

    ORCH->>SPK: spark-submit silver_to_gold.py
    SPK->>PG: Lê tabela wishlist via JDBC
    SPK->>SPK: Calcula média móvel 30d, min/max histórico e % desconto
    SPK->>SPK: Grava Gold Delta (dim_products, fact_price_history, gold_promo_opportunities)
    SPK->>PG: UPSERT transacional idempotente das 3 tabelas Gold

    ORCH->>ALR: Executa python -m alerts.main
    ALR->>PG: Lê gold_promo_opportunities + alert_history (últimas 24h)
    alt Elegível e sem alerta na mesma faixa nas últimas 24h
        ALR->>TG: POST /sendMessage (HTML formatado)
        TG-->>ALR: 200 OK (message_id)
        ALR->>PG: INSERT INTO alert_history (status='sent')
    else Já alertado na faixa em 24h ou fora dos critérios
        ALR->>ALR: Suprime envio (idempotência)
    end
```

---

### 3. Modelagem de Dados (Serving Layer PostgreSQL)

```mermaid
erDiagram
    wishlist {
        bigserial id PK
        varchar product_name
        varchar source "amazon | aliexpress"
        varchar external_product_id "ASIN ou Item ID"
        text url UK
        numeric target_price
        varchar currency "BRL | USD"
        boolean active
        timestamptz created_at
        timestamptz updated_at
    }

    dim_products {
        varchar product_id PK "source:external_id"
        bigint wishlist_id FK
        varchar source
        varchar external_product_id
        varchar product_name
        text latest_scraped_title
        text url
        numeric target_price_brl
        numeric target_price_original
        varchar target_currency
        boolean active
        timestamptz updated_at
    }

    fact_price_history {
        varchar event_id PK
        varchar product_id FK
        bigint wishlist_id FK
        varchar source
        numeric price_brl
        numeric original_price
        varchar original_currency
        numeric fx_rate_to_brl
        text availability_text
        varchar scraper_mode "playwright | mock"
        timestamptz collected_at
        date dt
    }

    gold_promo_opportunities {
        varchar product_id PK
        bigint wishlist_id FK
        varchar product_name
        varchar source
        varchar external_product_id
        text url
        boolean active
        numeric current_price_brl
        numeric target_price_brl
        numeric avg_price_30d_brl
        numeric min_price_historical_brl
        numeric max_price_historical_brl
        integer samples_30d
        numeric discount_vs_avg_30d_pct
        numeric discount_vs_target_pct
        boolean is_below_target
        boolean is_15pct_below_avg_30d
        boolean is_promo_opportunity
        timestamptz last_collected_at
        timestamptz updated_at
    }

    alert_history {
        bigserial id PK
        varchar product_id FK
        bigint wishlist_id FK
        varchar product_name
        varchar source
        numeric alerted_price
        numeric target_price
        numeric avg_price_30d
        numeric discount_vs_avg_30d_pct
        varchar trigger_reason "below_target | below_30d_avg_15pct | both"
        text message_text
        varchar status "sent | dry_run | failed"
        varchar telegram_message_id
        text error_message
        timestamptz sent_at
    }

    wishlist ||--o| dim_products : "normaliza para"
    dim_products ||--o{ fact_price_history : "possui série temporal"
    dim_products ||--o| gold_promo_opportunities : "consolida métricas 30d"
    dim_products ||--o{ alert_history : "audita envios"
    wishlist ||--o{ alert_history : "referencia opcional"
```

---

### 4. Árvore de Decisão e Idempotência dos Alertas Telegram

```mermaid
flowchart TD
    START(["Para cada produto ativo em gold_promo_opportunities"]) --> CRIT{"preco_atual ≤ preco_alvo\nOU\npreco_atual ≤ media_30d × 0.85?"}
    CRIT -- "Não" --> SKIP_CRIT["Ignorar (not_eligible)"]
    CRIT -- "Sim" --> HIST{"Existe registro sent/dry_run\npara o mesmo product_id\nnas últimas 24h?"}
    HIST -- "Não" --> CRED
    HIST -- "Sim" --> BAND{"Nova queda abaixo da faixa anterior?\n(queda > ALERT_PRICE_BAND_PCT%)"}
    BAND -- "Não (mesma faixa ou subiu)" --> SUPP["Suprimir envio (idempotência 24h)"]
    BAND -- "Sim (nova queda relevante)" --> CRED{"TELEGRAM_BOT_TOKEN e\nTELEGRAM_CHAT_ID configurados?"}
    CRED -- "Não" --> DRY["Modo dry_run:\ngrava status='dry_run' em alert_history"]
    CRED -- "Sim" --> SEND["POST Telegram Bot API /sendMessage"]
    SEND --> OK{"HTTP 200 e ok=true?"}
    OK -- "Sim" --> SENT["Grava status='sent' + message_id\nem alert_history"]
    OK -- "Não" --> FAIL["Grava status='failed' + erro mascarado\n(não bloqueia retentativa)"]
```

---

### 5. Topologia de Containers & Modo Efêmero

```mermaid
flowchart TB
    subgraph Net["Rede Docker Interna — price_scrapper_net"]
        subgraph AlwaysOn["Sempre Ativos no Modo Efêmero (~160 MB RAM)"]
            PG["ps-postgres\npostgres:16-alpine\n:5432 · ~50 MB"]
            ST["ps-streamlit\nDashboard Dark/Light\n:8501 · ~110 MB"]
        end

        subgraph Ephemeral["Motores Efêmeros (~90s a cada 6h — 0 MB ocioso)"]
            SW["ps-seaweedfs\nS3 :8333 · Filer :8888"]
            KF["ps-kafka (KRaft)\n:9092 / :29092"]
            SM["ps-spark-master\n:7077 · UI :8080"]
            SWK["ps-spark-worker\n2 cores · 1536m"]
            COL["collector (profile: jobs)\nPlaywright · efêmero --rm"]
            ALR["alerts (profile: jobs)\nTelegram · efêmero --rm"]
        end

        subgraph Optional247["Orquestração Contínua Opcional (Modo 24/7 / VPS)"]
            AFW["ps-airflow-webserver\nUI :8088"]
            AFS["ps-airflow-scheduler\nLocalExecutor + Docker SDK"]
        end
    end

    ST --> PG
    COL --> PG
    COL --> KF
    SM --> SWK
    SM --> KF
    SM --> SW
    SM --> PG
    ALR --> PG
    AFS -.-> COL
    AFS -.-> SM
    AFW -.-> PG
```

---

## Stack Tecnológica e Portas Locais

| Componente | Imagem / Versão | Porta Local | Função |
| :--- | :--- | :---: | :--- |
| **Dashboard & UI** | `streamlit==1.40.2` + `altair` | `8501` | Gestão da `wishlist`, visão de oportunidades, séries temporais e auditoria de alertas |
| **Serving & Metadados** | `postgres:16-alpine` | `5432` | Databases `price_monitor` (dados analíticos/app) e `airflow` (metadados) |
| **Data Lake S3** | `chrislusf/seaweedfs:3.79` | `8333` / `8888` / `9333` | Armazenamento compatível com S3 (`bronze`, `silver`, `gold`) com Delta Lake ACID |
| **Streaming / Buffer** | `apache/kafka:3.8.1` (KRaft) | `29092` | Tópico `ecommerce.prices.raw` (3 partições, sem ZooKeeper) |
| **Processamento** | `apache/spark:3.5.3` + Delta `3.2.1` | `8080` / `8081` | Jobs PySpark `kafka_to_bronze`, `bronze_to_silver` e `silver_to_gold` |
| **Orquestração 24/7** | `apache/airflow:2.10.4-python3.11` | `8088` | DAG `price_monitor_medallion_pipeline` (`LocalExecutor` + Docker SDK `7.1.0`) |
| **Coletor (On-Demand)** | `playwright/python:v1.49.0-jammy` | — | Coleta URLs ativas da `wishlist` com atrasos aleatórios e detecção de CAPTCHA |
| **Alertas (On-Demand)** | `price-scrapper-streamlit:3.11` | — | Cliente leve Telegram Bot API (`urllib.request`) com idempotência de 24h |

---

## Decisões Arquiteturais (ADRs) e Consumo de RAM

### Principais Decisões de Engenharia

| Decisão | Contexto / Problema | Solução Adotada |
| :--- | :--- | :--- |
| **Batch incremental no Kafka (`left_anti`) em vez de Structured Streaming checkpoint** | SeaweedFS 3.79 retorna `HTTP 200` em `HEAD` de diretórios sem barra final, causando `ParentNotDirectoryException` no `FileContextBasedCheckpointFileManager` do Spark Streaming. | `kafka_to_bronze.py` lê em batch (`earliest` → `latest`) e aplica `left_anti` join por `(kafka_topic, kafka_partition, kafka_offset)` contra a própria tabela Delta Bronze, garantindo idempotência sem checkpoint S3A. |
| **SeaweedFS multi-bucket (`-volume.max=0`)** | Cada bucket S3 no SeaweedFS cria uma collection que aloca 7 volumes na primeira escrita; um limite fixo `-volume.max=10` esgotava slots ao gravar na Silver. | Configurado `-volume.max=0 -master.volumeSizeLimitMB=256`, permitindo alocação dinâmica para `bronze`, `silver` e `gold` sem inflar disco. |
| **Expressão Catalyst enxuta + `.coalesce(1)`** | Expressões regex muito aninhadas em `Filter` estouravam o limite de 64 KB do compilador Janino no Spark (`WholeStageCodegenExec`). | Simplificação de `_clean_price_expression` para 3 branches + `.coalesce(1)` nas escritas Delta e timeouts S3A explícitos (`15s`, 3 tentativas). |
| **Airflow leve com `docker==7.1.0`** | Instalar Java + Spark + Playwright dentro da imagem do Airflow inflaria >1,5 GB e duplicaria dependências. | O `airflow-scheduler` monta `/var/run/docker.sock` (mantendo o `webserver` sem acesso ao socket) e executa `spark-submit` via Docker Exec API e o `collector` em container efêmero. |
| **Modo Efêmero no Windows (6h em 6h)** | Manter Airflow + Kafka + Spark ligados 24/7 consome ~3 GB de RAM ociosa em máquinas pessoais de 8–16 GB. | `scripts/run_pipeline_ephemeral.ps1` sobe os motores apenas durante os ~90–120s de processamento e encerra tudo no bloco `finally`, mantendo apenas `postgres` + `streamlit` ativos. |

### Comparativo de Consumo de Memória RAM

| Modo de Operação | Serviços Ativos em Repouso | RAM Ociosa Estimada | Pico durante Coleta (~2 min) | Melhor Caso de Uso |
| :--- | :--- | :---: | :---: | :--- |
| **Stack Completa 24/7 (Airflow)** | Todos os 8 containers core | **~2,5 – 3,2 GB** | ~3,5 GB | VPS Linux / Oracle Cloud Free Tier / Demo completa |
| **Modo Efêmero + Dashboard (Recomendado Local)** | `ps-postgres` + `ps-streamlit` | **~150 – 180 MB** | ~1,8 GB (sem Airflow) | Uso diário no Windows/Desktop |
| **Modo Efêmero Ultra-Leve (`-StopAllAfterRun`)** | Nenhum | **0 MB** | ~1,8 GB | Máquinas com RAM muito restrita |

---

## Guia Completo de Execução

### Pré-requisitos
- **Docker Desktop** (Compose v2) com mínimo de **8 GB de RAM** na máquina.
- **Git** e **PowerShell** (Windows) ou **Bash** (Linux/macOS).

---

### 1. Instalação e Configuração Inicial

```powershell
# 1. Clonar o repositório
git clone https://github.com/andrezktt/price_scrapper_data_eng.git
cd price_scrapper_data_eng

# 2. Criar seu arquivo .env local (nunca versionado)
Copy-Item .env.example .env
```
*(No Linux/macOS: `cp .env.example .env`.)*

Principais variáveis do `.env`:

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `SCRAPER_MODE` | `mock` | Use `mock` para testes determinísticos ou `playwright` para scraping real |
| `USD_TO_BRL_FALLBACK_RATE` | `5.50` | Taxa de conversão `USD → BRL` aplicada na camada Silver |
| `TELEGRAM_BOT_TOKEN` | *(vazio)* | Token do `@BotFather` (vazio = modo `dry_run` automático) |
| `TELEGRAM_CHAT_ID` | *(vazio)* | ID do seu chat no Telegram |
| `ALERT_DEDUP_WINDOW_HOURS` | `24` | Janela de idempotência em horas para alertas repetidos |
| `ALERT_PRICE_BAND_PCT` | `2.0` | Tolerância percentual da faixa de preço para supressão de duplicados |

---

### 2. Subir a Stack Completa (Modo Portfólio / Airflow 24/7)

```powershell
# Construir todas as imagens (Spark + Delta, Airflow, Streamlit e Collector Playwright)
docker compose build
docker compose --profile jobs build collector

# Subir todos os serviços core
docker compose up -d
docker compose ps
```

Interfaces disponíveis:
- **Streamlit Dashboard:** `http://localhost:8501` — cadastre seus produtos da Amazon ou AliExpress em **Wishlist**.
- **Apache Airflow UI:** `http://localhost:8088` (`admin` / senha em `AIRFLOW_ADMIN_PASSWORD`).
- **Spark Master UI:** `http://localhost:8080`
- **SeaweedFS Filer:** `http://localhost:8888/buckets/`

Para rodar o pipeline completo pelo Airflow:
```powershell
docker compose exec airflow-scheduler airflow dags unpause price_monitor_medallion_pipeline
docker compose exec airflow-scheduler airflow dags trigger price_monitor_medallion_pipeline
```

---

### 3. Execução Manual Etapa por Etapa

Útil para depuração ou demonstração técnica de cada camada Medalhão:

```powershell
# Etapa A — Coletar URLs ativas da wishlist e publicar no Kafka (ecommerce.prices.raw)
docker compose --profile jobs run --rm collector

# Etapa B — Ingestão incremental Kafka -> Bronze Delta (s3a://bronze/raw)
docker compose exec spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark/jobs/kafka_to_bronze.py

# Etapa C — Limpeza, conversão USD->BRL, ASIN e MERGE INTO -> Silver Delta (s3a://silver/cleaned/prices)
docker compose exec spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark/jobs/bronze_to_silver.py

# Etapa D — Métricas 30d + Gold Delta + UPSERT transacional no PostgreSQL
docker compose exec spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark/jobs/silver_to_gold.py

# Etapa E — Avaliar oportunidades e disparar alertas idempotentes no Telegram
docker compose --profile jobs run --rm alerts
```

Consultas rápidas de verificação no PostgreSQL:
```powershell
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT product_id, current_price_brl, target_price_brl, avg_price_30d_brl, discount_vs_avg_30d_pct, is_promo_opportunity FROM gold_promo_opportunities;"
docker compose exec postgres psql -U price_admin -d price_monitor -c "SELECT id, product_id, alerted_price, trigger_reason, status, sent_at FROM alert_history ORDER BY sent_at DESC LIMIT 10;"
```

---

### 4. Configuração Real do Telegram Bot

1. No Telegram, abra **`@BotFather`**, envie `/newbot` e copie o **HTTP API Token**.
2. Abra o link do bot criado (`t.me/<seu_bot>`), clique em **Iniciar / Start** e envie uma mensagem (`oi`).
3. Descubra seu `TELEGRAM_CHAT_ID` (ou use o `@userinfobot` no Telegram):
   ```powershell
   curl.exe -s "https://api.telegram.org/bot<SEU_TOKEN>/getUpdates"
   ```
4. Preencha no `.env`:
   ```dotenv
   TELEGRAM_BOT_TOKEN=123456789:ABCdef...
   TELEGRAM_CHAT_ID=123456789
   SCRAPER_MODE=playwright
   ```
5. Teste o disparo imediato:
   ```powershell
   docker compose --profile jobs run --rm alerts
   ```

---

### 5. Modo Efêmero Diário no Windows (~160 MB RAM ocioso)

Ideal para rodar no seu PC pessoal a cada **6 horas** enquanto o computador estiver ligado, mantendo apenas `ps-postgres` e `ps-streamlit` ativos no dia a dia:

1. **Habilitar devolução automática de RAM do WSL 2** (`%USERPROFILE%\.wslconfig`):
   ```powershell
   Set-Content -Path "$env:USERPROFILE\.wslconfig" -Value "[wsl2]`r`nmemory=4GB`r`nautoMemoryReclaim=gradual" -Encoding ASCII
   ```
   *(Marque também **Start Docker Desktop when you sign in to your computer** em **Docker Desktop → Settings → General** e reinicie o Docker Desktop uma vez.)*

2. **Construir apenas as imagens necessárias e manter só Postgres + Streamlit rodando:**
   ```powershell
   docker compose build streamlit spark-master
   docker compose --profile jobs build collector
   docker compose stop airflow-webserver airflow-scheduler kafka spark-worker spark-master seaweedfs
   docker compose up -d postgres streamlit
   ```

3. **Testar 1 execução efêmera completa (~2 min) e registrar o agendamento de 6 em 6 horas:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\run_pipeline_ephemeral.ps1
   powershell -ExecutionPolicy Bypass -File .\scripts\register_windows_task.ps1
   ```
   - **Disparo manual em 1 clique pelo navegador:** no dashboard `http://localhost:8501`, basta clicar em **Atualizar dados** na barra lateral para ligar os motores efêmeros, coletar preços, executar Bronze → Silver → Gold, avaliar alertas Telegram e liberar a RAM automaticamente, acompanhando o progresso em tempo real.
   - Acompanhar logs do agendamento: `Get-Content .\logs\ephemeral_pipeline.log -Tail 50`
   - Disparar manualmente pelo Agendador: `Start-ScheduledTask -TaskName 'PriceScrapperEvery6Hours'`
   - Remover agendamento: `powershell -ExecutionPolicy Bypass -File .\scripts\register_windows_task.ps1 -Unregister`

---

### 6. Limpeza de Dados de Teste (Mock) Preservando a Wishlist

Para zerar apenas coletas de teste antes de iniciar o monitoramento real (sem apagar os produtos cadastrados na tabela `wishlist`):

```powershell
# 1. Recriar tópico Kafka vazio
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --delete --topic ecommerce.prices.raw
Start-Sleep -Seconds 2
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists --topic ecommerce.prices.raw --partitions 3 --replication-factor 1

# 2. Limpar pastas Delta no SeaweedFS mantendo os buckets
curl.exe -X DELETE "http://localhost:8888/buckets/bronze/raw?recursive=true"
curl.exe -X DELETE "http://localhost:8888/buckets/silver/cleaned?recursive=true"
curl.exe -X DELETE "http://localhost:8888/buckets/gold/curated?recursive=true"

# 3. Limpar tabelas analíticas e alertas no PostgreSQL (preserva wishlist)
docker compose exec postgres psql -U price_admin -d price_monitor -c "TRUNCATE TABLE alert_history, gold_promo_opportunities, fact_price_history, dim_products RESTART IDENTITY;"
```

---

## Qualidade, Testes e Estrutura do Repositório

### Executar a Suíte de Testes Unitários (58 testes, sem dependências externas)

```powershell
python -m unittest discover -s tests -v
```

### Estrutura de Diretórios

```text
price_scrapper_data_eng/
├── .streamlit/
│   └── config.toml                   # Tema Dark roxo-azulado padrão
├── airflow/dags/
│   └── price_monitor_pipeline.py     # DAG Airflow (5 tasks encadeadas)
├── alerts/
│   ├── rules.py                      # Gatilhos (alvo / -15% 30d) e idempotência 24h
│   ├── telegram_client.py            # Cliente Bot API com fallback dry_run
│   ├── service.py                    # Orquestração de alertas + Postgres alert_history
│   └── main.py                       # CLI standalone (python -m alerts.main)
├── app/
│   ├── streamlit_app.py              # Shell multipágina com alternância Dark/Light
│   ├── theme.py                      # Tokens CSS unificados (indigo-violet)
│   ├── charts.py                     # Gráficos Altair adaptativos ao tema
│   ├── db.py                         # Conexão Postgres + runner de migrations SQL
│   ├── validators.py                 # Validação/canonicalização de URLs e ASIN/Item ID
│   ├── wishlist_repository.py        # CRUD da tabela wishlist
│   ├── analytics_repository.py       # Consultas analíticas Gold + alert_history
│   └── views/                        # overview.py · price_history.py · wishlist_manager.py · alerts_log.py
├── collector/
│   ├── models.py · parsers.py        # Contrato de evento bruto + parsers Amazon/AliExpress
│   ├── scrapers.py · producer.py     # Playwright anti-bot / Mock + produtor Kafka
│   └── main.py                       # CLI do coletor on-demand
├── infra/
│   ├── airflow/Dockerfile            # Airflow 2.10.4 + Docker SDK 7.1.0
│   ├── spark/                        # Dockerfile Spark 3.5.3 + JARs Delta/S3A/Kafka/JDBC
│   ├── seaweedfs/                    # s3.json + init_buckets.py
│   └── postgres/                     # init.sql + migrations 001, 002, 003
├── scripts/
│   ├── smoke_test_etapa1.py          # Teste ACID Delta Lake + S3A + Postgres
│   ├── run_pipeline_ephemeral.ps1    # Runner efêmero Windows (baixa RAM)
│   └── register_windows_task.ps1     # Registro no Agendador de Tarefas (6h)
├── spark_jobs/
│   ├── transformations.py            # Regras puras testáveis (moeda, FX, ASIN, promo)
│   ├── kafka_to_bronze.py            # Kafka -> Bronze Delta incremental
│   ├── bronze_to_silver.py           # Bronze -> Silver Delta (MERGE INTO)
│   └── silver_to_gold.py             # Silver -> Gold Delta + UPSERT Postgres
├── tests/                            # 58 testes unitários (unittest)
├── docker-compose.yml
├── .env.example
├── GEMINI.md                         # Diretrizes de arquitetura e governança
└── ROADMAP.md                        # Histórico vivo das 6 etapas e checkpoints
```

---

## Troubleshooting & Lições Aprendidas

- **Troca de engine no Docker Desktop (Docker VMM ↔ WSL 2):** os dois modos utilizam discos virtuais independentes. Ao alternar entre eles, imagens e volumes do outro backend ficam preservados separadamente (não são apagados).
- **AliExpress retornando `blocked_captcha`:** comportamento esperado de proteção anti-bot; o coletor registra o evento na camada **Bronze** para auditoria e a camada **Silver** coloca automaticamente o registro em quarentena sem interromper a coleta dos demais produtos.
- **`getUpdates` do Telegram retornando `{"ok":true,"result":[]}`:** o token é válido, mas o bot ainda não recebeu nenhuma mensagem recente. Abra a conversa com o bot (`t.me/<username>`), clique em **Iniciar**, envie uma mensagem e repita o comando (ou consulte seu `chat_id` no `@userinfobot`).
- **Histórico completo de evolução:** consulte [ROADMAP.md](ROADMAP.md) para ver todas as decisões técnicas, checkpoints validados e PRs de cada etapa.