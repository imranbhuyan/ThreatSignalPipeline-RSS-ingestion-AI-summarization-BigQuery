# ThreatSignalPipeline — RSS ingestion, AI summarization, BigQuery

Lightweight pipeline: RSS → Vertex AI (Gemini) → BigQuery → Slack.

Overview
- Collects RSS feeds, deduplicates (ID + semantic), filters relevance with Gemini, generates translations/summaries, stores results in BigQuery, and optionally posts to Slack.
- Key files:
  - main.py — entrypoint (Functions Framework HTTP handler: run_news_job)
  - feed_parser.py — RSS parsing and ID generation
  - gemini_summarizer.py — Vertex AI (Gemini) calls (relevance, summaries, embeddings)
  - database.py — BigQuery integration (init_db, insert_news, queries)
  - slack_notifier.py — Slack webhook poster
  - gcs_utils.py — optional GCS helpers
  - utils.py — helpers (URL normalization)
  - feeds.csv — feed list
  - requirements.txt — Python deps

Requirements
- Python 3.10+ recommended
- Google Cloud SDK (gcloud) for deployment
- Service account with BigQuery & Vertex AI permissions (and GCS if used)

Important environment variables
- GCP_PROJECT_ID (required)
- BIGQUERY_DATASET_ID (required)
- GCS_BUCKET_NAME (required only if using GCS for feeds.csv)
- SLACK_WEBHOOK_URL (optional)
- SLACK_ENABLED ("true"/"false", optional)

Local setup (Windows PowerShell)
1. Create virtualenv and install:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate
   pip install -r requirements.txt
   ```
2. Set env vars (example):
   ```powershell
   $env:GCP_PROJECT_ID="your-gcp-project"
   $env:BIGQUERY_DATASET_ID="your_dataset"
   $env:SLACK_WEBHOOK_URL="https://hooks.slack.com/..."
   $env:SLACK_ENABLED="true"
   ```
3. Run locally using Functions Framework:
   ```powershell
   functions-framework --target run_news_job --port 8080
   ```
   Trigger with a POST (example curl):
   ```powershell
   curl -X POST http://localhost:8080/ -H "Content-Type: application/json" -d '{"mode":"daily_run","lookback_days":1}'
   ```
   To run pending-summary mode:
   ```powershell
   curl -X POST http://localhost:8080/ -H "Content-Type: application/json" -d '{"mode":"summarize_pending"}'
   ```

Deployment
- Cloud Functions (example):
  ```bash
  gcloud functions deploy run_news_job \
    --runtime python310 \
    --trigger-http \
    --entry-point run_news_job \
    --set-env-vars GCP_PROJECT_ID=...,BIGQUERY_DATASET_ID=...,GCS_BUCKET_NAME=...,SLACK_WEBHOOK_URL=...,SLACK_ENABLED=true
  ```
- Or build a Docker container and deploy to Cloud Run.

Notes & troubleshooting
- database.init_db() will attempt to create dataset/table; ensure service account has bigquery.datasets.create and bigquery.tables.create.
- The BigQuery table is named `news`. Schema is defined in database.py.
- Vertex AI (Gemini) calls occur in gemini_summarizer.py — ensure Vertex AI API is enabled and the service account has Vertex AI access.
- If feeds.csv is in GCS, gcs_utils.py reads it; otherwise modify feed_parser to read locally.

License
- MIT