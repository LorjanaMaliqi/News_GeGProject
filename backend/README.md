# Intelligent News Aggregator (Backend)

## Modules

- `collector.py`: fetch RSS/NewsAPI with strict request logging + ethical headers/delay
- `parser.py`: normalize RSS/JSON into the required schema
- `storage.py`: read/write `raw_news.csv` and `processed_news.csv`
- `rewriter.py`: OpenAI/Ollama/no-op rewrite with similarity guard
- `scheduler_ui.py`: FastAPI endpoints + APScheduler job every 5 minutes

## Run

1. (Optional) Create `.env` from `.env.example` and set provider keys.
2. Install deps:
   - `python -m pip install -r requirements.txt`
3. Start API + scheduler:
   - `python scheduler_ui.py` (or from repo root: `python backend/scheduler_ui.py`)

## Endpoints

- `GET /status` live status + config
- `POST /run-now` trigger a scrape immediately
  - Optional: `POST /run-now?force=true` rewrites and upserts processed rows by ID (useful after enabling OpenAI/Ollama)
- `GET /news/raw?limit=200`
- `GET /news/processed?limit=200`
