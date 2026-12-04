# Price Scrapper — Data Engineering Lakehouse

Pipeline ponta a ponta de Engenharia de Dados para monitoramento automatizado de preços na **Amazon** e **AliExpress**, construído com **Arquitetura Medalhão (Bronze / Silver / Gold)** em containers Docker Compose, processamento distribuído em **PySpark + Delta Lake**, streaming com **Apache Kafka**, armazenamento S3 com **SeaweedFS**, orquestração com **Apache Airflow**, alertas idempotentes via **Telegram Bot** e dashboard analítico multipágina em **Streamlit**.

---

## Arquitetura do Pipeline

```mermaid
flowchart LR
    UI["Streamlit UI (:8501)<br/>Wishlist & Analytics"] -->|CRUD wishlist| PG[("PostgreSQL 16<br/>price_monitor + airflow")]
    AF["Apache Airflow (:8088)<br/>price_monitor_medallion_pipeline"] -->|1. Coleta URLs ativas| COL["Collector Python 3.11<br/>Playwright / Mock + Anti-bot"]
    PG -->|URLs ativas| COL
    COL -->|JSON bruto| KFK["Apache Kafka KRaft<br/>ecommerce.prices.raw"]
    AF -->|2. spark-submit| SPK["Apache Spark 3.5.3<br/>+ Delta Lake 3.2.1"]
    KFK -->|Batch incremental| SPK
    SPK -->|Bronze raw| S3B[("SeaweedFS S3 (:8333)<br/>s3a://bronze/raw")]
    S3B -->|3. Limpeza & FX USD->BRL| SPK
    SPK -->|Silver cleaned| S3S[("SeaweedFS S3<br/>s3a://silver/cleaned/prices")]
    S3S -->|4. Média 30d & Min hist.| SPK
    SPK -->|Gold curated| S3G[("SeaweedFS S3<br/>s3a://gold/curated/...")]
    SPK -->|UPSERT idempotente| PG
    AF -->|5. Idempotência 24h| TG["Alerts Service<br/>Telegram Bot API"]
    PG -->|gold_promo_opportunities<br/>+ alert_history| TG
    PG -->|Leitura analítica| UI
```

---

## Stack Tecnológica e Portas Locais

| Componente | Tecnologia / Versão | Porta Local | Papel no Pipeline |
| :--- | :--- | :---: | :--- |
| **Interface & Dashboard** | Streamlit `1.40.2` + Altair | `8501` | Gestão da `wishlist`, visão de oportunidades, séries temporais e log de alertas |
| **Orquestração** | Apache Airflow `2.10.4` (`LocalExecutor`) | `8088` | Agendamento e execução encadeada das 5 etapas do pipeline |
| **Serving & Metadados** | PostgreSQL `16-alpine` | `5432` | Databases `price_monitor` (Wishlist, Gold, Alertas) e `airflow` |
| **Streaming / Buffer** | Apache Kafka `3.8.1` (KRaft) | `29092` | Tópico `ecommerce.prices.raw` desacoplando coleta e ingestão |
| **Data Lake (S3)** | SeaweedFS `3.79` (Filer + S3 API) | `8333` / `8888` / `9333` | Buckets `bronze`, `silver` e `gold` com Delta Lake ACID |
| **Processamento** | Apache Spark `3.5.3` + Delta `3.2.1` | `8080` / `8081` | Jobs PySpark `kafka_to_bronze`, `bronze_to_silver`, `silver_to_gold` |
| **Coletor (On-Demand)** | Python `3.11` + Playwright | — | Coleta somente URLs ativas da `wishlist` com atrasos aleatórios e headers realistas |
| **Notificações** | Telegram Bot API (`urllib`) | — | Alertas HTML com deduplicação de 24h via `alert_history` e modo `dry_run` |

---

## Regras de Engenharia e Negócio

- **Arquitetura Medalhão (SeaweedFS + Delta Lake):**
  - **Bronze (`s3a://bronze/raw`):** payload bruto particionado por `source=<loja>/dt=YYYY-MM-DD/` com deduplicação incremental por `(kafka_topic, kafka_partition, kafka_offset)`.
  - **Silver (`s3a://silver/cleaned/prices`):** schema enforcement, quarentena de eventos bloqueados/inválidos, limpeza monetária (`"R$ 1.299,90"` → `1299.90`), conversão `USD → BRL`, normalização de ASIN/Item ID e `MERGE INTO` por `event_id`.
  - **Gold (`s3a://gold/curated/...` + PostgreSQL):** `dim_products`, `fact_price_history` e `gold_promo_opportunities` (média móvel de 30 dias, menor/maior preço histórico e percentual de desconto).
- **Prevenção Anti-Bot:** coleta exclusivamente URLs com `active = TRUE` na tabela `wishlist` (nunca varre categorias inteiras), aplica atrasos aleatórios (`SCRAPER_MIN_DELAY_SEC`..`SCRAPER_MAX_DELAY_SEC`) e registra bloqueios de CAPTCHA (`blocked_captcha`) sem tentar burlá-los.
- **Idempotência de Alertas (Telegram):** consulta e grava em `alert_history`. Um alerta só é disparado quando:
  1. `preco_atual <= preco_alvo` **OU** `preco_atual <= (media_30d * 0.85)` (≥15% abaixo da média de 30 dias); **E**
  2. Não existe alerta (`sent` ou `dry_run`) enviado para o mesmo produto na mesma faixa de preço (tolerância `ALERT_PRICE_BAND_PCT`, padrão `2%`) nas últimas `24` horas. Se o preço cair ainda mais abaixo da faixa, um novo alerta é disparado.

---

## Quickstart (Primeira Execução)

### Pré-requisitos
- **Docker Desktop** (com Compose v2) e pelo menos **8 GB de RAM** disponíveis.
- **Git**.

### 1. Clonar e configurar variáveis de ambiente
```powershell
git clone https://github.com/andrezktt/price_scrapper_data_eng.git
cd price_scrapper_data_eng
Copy-Item .env.example .env
```
*(No Linux/macOS: `cp .env.example .env`. Nunca versione o arquivo `.env`.)*

### 2. Construir imagens e subir a stack
```powershell
docker compose build
docker compose --profile jobs build collector
docker compose up -d
docker compose ps
```

### 3. Acessar as interfaces
- **Streamlit Dashboard:** `http://localhost:8501`
  - Cadastre seus produtos da Amazon ou AliExpress na aba **🛒 Gestão da Wishlist**.
- **Apache Airflow:** `http://localhost:8088` (usuário padrão `admin` / senha definida em `AIRFLOW_ADMIN_PASSWORD` no `.env`).
- **Spark Master UI:** `http://localhost:8080`
- **SeaweedFS Filer:** `http://localhost:8888/buckets/`

### 4. Executar o pipeline ponta a ponta pelo Airflow
```powershell
docker compose exec airflow-scheduler airflow dags unpause price_monitor_medallion_pipeline
docker compose exec airflow-scheduler airflow dags trigger price_monitor_medallion_pipeline
```

---

## Configuração do Telegram Bot (Notificações Reais)

Sem `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`, o serviço executa automaticamente em modo `dry_run` (registrando em `alert_history` sem disparar requisições HTTP). Para ativar notificações reais no seu celular/desktop:

1. **Criar o Bot no `@BotFather`:**
   - Abra o Telegram, procure por `@BotFather` e envie `/newbot`.
   - Escolha um nome e um username terminado em `bot` (ex.: `meu_monitor_precos_bot`).
   - Copie o **HTTP API Token** gerado (formato `123456789:ABCdef...`).
2. **Iniciar conversa com o Bot:**
   - Abra o link do seu novo bot (`t.me/<seu_bot>`) e clique em **Iniciar / Start** (envie um `oi`).
3. **Obter o seu `TELEGRAM_CHAT_ID`:**
   - No PowerShell, substitua `<SEU_TOKEN>` e rode:
     ```powershell
     curl.exe -s "https://api.telegram.org/bot<SEU_TOKEN>/getUpdates"
     ```
   - Procure pelo campo `"chat":{"id": 123456789}` e copie esse número.
4. **Atualizar o `.env` e reiniciar o Airflow:**
   ```dotenv
   TELEGRAM_BOT_TOKEN=123456789:ABCdef...
   TELEGRAM_CHAT_ID=123456789
   SCRAPER_MODE=playwright
   ```
   ```powershell
   docker compose up -d airflow-webserver airflow-scheduler
   ```
5. **Testar o envio imediato:**
   ```powershell
   docker compose exec airflow-scheduler python -m alerts.main
   ```

---

## Adequação para Uso Diário no Windows (Auto-Start & Horários)

### Opção A — Subir automaticamente ao ligar o computador (recomendado)
1. No **Docker Desktop**, abra **Settings → General** e marque **Start Docker Desktop when you sign in to your computer**.
2. Como todos os serviços core (`postgres`, `seaweedfs`, `kafka`, `spark-master`, `spark-worker`, `airflow-webserver`, `airflow-scheduler`, `streamlit`) usam `restart: unless-stopped`, basta deixá-los rodando (sem rodar `docker compose down`): ao reiniciar o Windows, o Docker Desktop sobe todos automaticamente!
3. Com a DAG `price_monitor_medallion_pipeline` **despausada** no Airflow, ela rodará automaticamente a cada 6 horas (`0 */6 * * *`) sempre que o PC estiver ligado (`catchup=False` evita rodar atrasos acumulados).

### Opção B — Executar em horários fixos específicos (ex.: 09:00 e 19:00)
1. **Ajustando o cron no Airflow:** altere `DAG_SCHEDULE` em `airflow/dags/price_monitor_pipeline.py` (lembrando que o Airflow usa UTC por padrão; ex.: `0 12,22 * * *` = 09:00 e 19:00 em Brasília BRT/UTC-3).
2. **Ou via Agendador de Tarefas do Windows (Task Scheduler)** para ligar a stack, rodar 1 ciclo e economizar RAM depois:
   - Crie um script local `run_daily_check.ps1` (fora do git ou em pasta pessoal) executando:
     ```powershell
     Set-Location "C:\Users\andre\Development\projects\engenharia_de_dados\price_scrapper_data_eng"
     docker compose up -d
     docker compose exec -T airflow-scheduler airflow dags trigger price_monitor_medallion_pipeline
     ```
   - No **Agendador de Tarefas do Windows**, crie uma tarefa básica com gatilho *Ao fazer logon* ou *Diariamente às 09:00* apontando para `powershell.exe -ExecutionPolicy Bypass -File "C:\caminho\run_daily_check.ps1"`.

---

## Estrutura do Projeto

```text
price_scrapper_data_eng/
├── airflow/dags/            # DAG principal (price_monitor_pipeline.py)
├── alerts/                  # Regras de idempotência 24h, cliente Telegram e dispatcher
├── app/                     # Dashboard multipágina Streamlit + repositórios Postgres
│   └── views/               # Visão Geral, Histórico de Preços, Wishlist, Log de Alertas
├── collector/               # Scraper Python (Playwright/Mock) + produtor Kafka
├── infra/                   # Dockerfiles (Spark, Airflow), configs SeaweedFS e migrations SQL
├── scripts/                 # Smoke tests de infraestrutura
├── spark_jobs/              # Jobs PySpark (Bronze, Silver, Gold + transformações puras)
├── tests/                   # Suíte de testes unitários (stdlib unittest)
├── docker-compose.yml
├── .env.example
├── GEMINI.md
└── ROADMAP.md
```

## Testes Unitários

```powershell
python -m unittest discover -s tests -v
```