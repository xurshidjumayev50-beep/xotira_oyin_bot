#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-}"
REGION="${REGION:-us-central1}"
SERVICE_NAME="${SERVICE_NAME:-mahliyo-ai}"

if [[ -z "$PROJECT_ID" ]]; then
  echo "PROJECT_ID not set. Example: export PROJECT_ID=your-gcp-project-id"
  exit 1
fi

if ! command -v gcloud >/dev/null 2>&1; then
  echo "Google Cloud SDK (gcloud) topilmadi. Ilovangizdan oldin gcloud ni o'rnating."
  exit 1
fi

if [[ ! -f .env ]]; then
  echo ".env fayli topilmadi. .env.example dan nusxa oling: cp .env.example .env"
  exit 1
fi

set -a
source .env
set +a

SECRET_KEY="${SECRET_KEY:-}"
OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-}"
GEMINI_API_KEY="${GEMINI_API_KEY:-}"

if [[ -z "$SECRET_KEY" || "$SECRET_KEY" == "replace-with-a-random-secret" ]]; then
  echo "SECRET_KEY noto'g'ri yoki bo'sh. .env ni to'ldiring."
  exit 1
fi

if [[ -z "$OPENROUTER_API_KEY" && -z "$GEMINI_API_KEY" ]]; then
  echo "Hech bo'lmaganda bitta API kaliti kerak: OPENROUTER_API_KEY yoki GEMINI_API_KEY"
  exit 1
fi

gcloud auth login

gcloud config set project "$PROJECT_ID"

gcloud run deploy "$SERVICE_NAME" \
  --source . \
  --region "$REGION" \
  --platform managed \
  --allow-unauthenticated \
  --set-env-vars "PORT=8080,SECRET_KEY=$SECRET_KEY,OPENROUTER_API_KEY=$OPENROUTER_API_KEY,OPENROUTER_MODEL=${OPENROUTER_MODEL:-meta-llama/llama-3.3-70b-instruct:free},GEMINI_API_KEY=$GEMINI_API_KEY"

SERVICE_URL=$(gcloud run services describe "$SERVICE_NAME" --region "$REGION" --format='value(status.url)')

echo
printf 'Sayt tayyor: %s\n' "$SERVICE_URL"
printf "Domain bog'lash uchun: %s\n" "$SERVICE_URL"
printf 'Hamma API kalitlari cloud run set-env-vars ichida kiritildi.\n'
