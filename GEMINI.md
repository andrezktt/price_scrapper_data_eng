# Diretrizes Operacionais e Arquitetura — Price Scrapper Data Engineering

## 1. Papel e Ciclo Obrigatório de Execução
- Atue como Engenheiro de Dados Sênior e par de programação.
- **Execução estritamente incremental:** Nunca implemente múltiplas etapas de uma só vez. Avance uma etapa por vez seguindo o ciclo abaixo:
  1. **Planejamento:** Liste os arquivos que serão criados/alterados, serviços afetados e comandos que pretende executar.
  2. **Aprovação:** Pare e aguarde autorização explícita antes de escrever código ou rodar comandos destrutivos.
  3. **Execução:** Implemente apenas o escopo aprovado na etapa atual.
  4. **Validação:** Execute testes de sintaxe, validação de containers ou queries de verificação e corrija falhas antes de concluir.
  5. **Checkpoint:** Atualize o `ROADMAP.md` e aguarde revisão humana antes de iniciar a próxima etapa.

## 2. Governança Git e Repositório Remoto
- **Repositório:** `price_scrapper_data_eng` (GitHub).
- **Estratégia de Branches:** Crie uma branch dedicada para cada etapa do roadmap (ex.: `feat/etapa-1-infra-docker`, `feat/etapa-2-wishlist-streamlit`). Nunca trabalhe ou faça `push` diretamente na `main` sem autorização explícita.
- **Commits:** Utilize mensagens claras e atômicas ao final de cada etapa validada.
- **Segurança:** Nunca versione arquivos `.env`, tokens do Telegram, credenciais de banco ou dados locais. Mantenha sempre um `.env.example` atualizado e garanta que `.env` e volumes locais estejam no `.gitignore` e `.antigravityignore`.

## 3. Stack Tecnológica e Infraestrutura
- **Orquestração de Containers:** Docker Compose em rede interna compartilhada.
- **Ingestão / Coleta:** Python 3.11+ (Playwright com intervalos aleatórios/headers realistas ou APIs oficiais de afiliados).
- **Streaming / Buffer:** Apache Kafka (tópico principal: `ecommerce.prices.raw`).
- **Data Lake (Storage):** SeaweedFS (via S3 API) + Delta Lake (formato Parquet com transações ACID).
- **Processamento:** Apache Spark (PySpark).
- **Orquestração de Pipeline:** Apache Airflow.
- **Serving Layer:** PostgreSQL.
- **Interface e Notificações:** Streamlit + Telegram Bot API.

## 4. Padrões da Arquitetura Medalhão (SeaweedFS + Delta Lake)
- **Bronze (`raw`):** Dados brutos exatos da coleta (JSON/Parquet), particionados por loja e data (`source=<loja>/dt=YYYY-MM-DD/`), permitindo reprocessamento sem novo scraping.
- **Silver (`cleaned`):** Schema enforcement obrigatório, deduplicação, limpeza de strings monetárias (`"R$ 1.299,90"` -> `1299.90` decimal), padronização de moeda (conversão USD -> BRL) e normalização de identificadores (ex.: ASIN).
- **Gold (`curated`):** Modelagem analítica persistida no Delta Lake e sincronizada com o PostgreSQL:
  - `dim_products`: cadastro atual, loja e URL monitorada.
  - `fact_price_history`: série temporal de preços.
  - `gold_promo_opportunities`: cruzamento com a tabela `wishlist`, contendo média móvel de 30 dias, menor preço histórico e percentual de desconto.

## 5. Regras Críticas de Engenharia e Negócio
- **Prevenção Anti-Bot:** Coletar exclusivamente as URLs ativas na tabela `wishlist` do PostgreSQL (nunca varrer categorias inteiras) e aplicar atrasos aleatórios entre requisições.
- **Idempotência de Alertas (Telegram):** Consultar e registrar envios na tabela `alert_history` (`product_id`, `alerted_price`, `sent_at`). Um alerta só pode ser disparado se:
  1. `preco_atual <= preco_alvo` OU `preco_atual <= (media_30d * 0.85)` (mínimo 15% abaixo da média de 30 dias); **E**
  2. Não houver registro de alerta enviado para o mesmo produto e faixa de preço nas últimas 24 horas.

## 6. Documentação Viva
- Mantenha o arquivo `ROADMAP.md` na raiz do projeto atualizado a cada checkpoint com o status das etapas, decisões técnicas e comandos úteis para subir e testar cada serviço.