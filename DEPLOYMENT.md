# Docker deployment patch

Replace `Dockerfile`, `docker-compose.yml`, `.dockerignore`, and `.gitignore`
with the files in this bundle. Copy `.env.production.example` to `.env` and
set either `GOOGLE_CLOUD_PROJECT` (with ADC credentials) or `GEMINI_API_KEY`.
Never commit `.env`.

## Start locally (PowerShell)

```powershell
Copy-Item .env.production.example .env
# Edit .env and enter the model credentials.
docker compose config
docker compose build --no-cache
docker compose up -d
docker compose ps
docker compose logs -f expense-api expense-portal
```

URLs:
- Web app: http://localhost:8000
- Streamlit: http://localhost:8501
- OpenAPI: http://localhost:8000/docs
- API health: http://localhost:8000/api/v1/health

Stop while retaining data:

```powershell
docker compose down
```

The named volume `enterprise-expense-data` persists SQLite, LangGraph
checkpoints, Chroma, uploads, and generated samples. Do not use
`docker compose down -v` unless you intend to delete all persisted data.

## Google Cloud authentication

For local Vertex AI development, run `gcloud auth application-default login`
on the host. The container must receive the ADC credential configuration
through a read-only mount at the correct container path. The exact Windows
host path is machine-specific and is intentionally not guessed in this file.
For production on Google Cloud, prefer an attached least-privilege service
account. For external platforms, prefer Workload Identity Federation where
supported. Avoid service-account key files.

Official guidance:
- https://docs.cloud.google.com/docs/authentication/application-default-credentials
- https://docs.cloud.google.com/iam/docs/workload-identity-federation

## Important limitations before public production

This patch improves container health checks, startup ordering, persistence,
and secret exclusion. It does NOT make the app safe for public internet
exposure by itself.

1. The FastAPI browser UI calls protected API endpoints, but its JavaScript
   does not attach `X-API-Key`. Setting `API_KEY` therefore breaks browser
   actions until frontend authentication is implemented. Use an authenticating
   reverse proxy / IAP / VPN and keep the service private meanwhile.
2. Both FastAPI and Streamlit currently use embedded SQLite and embedded
   Chroma from the same data directory. This is a single-host demo / pilot
   arrangement, not a horizontally scalable production architecture. Load
   test it and move to managed database/vector infrastructure before scaling.
3. Health checks confirm process responsiveness, not end-to-end Gemini, OCR,
   RAG, or adjudication correctness. Run regression tests and a synthetic
   end-to-end claim.
4. TLS, user identity, role-based authorization, backups, restore drills,
   retention, monitoring, and tamper-resistant audit storage remain deployment
   requirements.

## Remove the accidentally tracked SQLite WAL file

The latest GitHub commit contains `data/langgraph_checkpoints.db-wal`.
After confirming that tracked runtime snapshot is not needed, run:

```powershell
git rm --cached --ignore-unmatch data/langgraph_checkpoints.db-wal
git commit -m "Remove generated SQLite WAL runtime file"
git push
```

## Verification

```powershell
docker compose config
docker compose build --no-cache
docker compose up -d
docker compose ps
Invoke-RestMethod http://localhost:8000/api/v1/health
Invoke-WebRequest http://localhost:8000
Invoke-WebRequest http://localhost:8501/_stcore/health
pytest
ruff check src tests
```

Then test one receipt upload, policy search, reviewer decision, and report
download. A successful image build alone does not prove production readiness.
