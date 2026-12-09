#!/bin/bash
# Downloads logs of failed GitHub Actions jobs of public repositories into corpus/logs (not committed).
# Usage: corpus/collect.sh   (needs gh, logged in, and jq). About 500 API requests.
set -o pipefail  # a failed gh api before jq removes the job's files
cd "$(dirname "$0")" && mkdir -p logs
for R in pola-rs/polars pytest-dev/pytest pandas-dev/pandas scikit-learn/scikit-learn pydantic/pydantic huggingface/transformers \
         astral-sh/ruff astral-sh/uv meilisearch/meilisearch tokio-rs/tokio rust-lang/cargo \
         hashicorp/terraform grafana/grafana prometheus/prometheus cli/cli etcd-io/etcd \
         vitest-dev/vitest vitejs/vite facebook/react vercel/next.js jestjs/jest withastro/astro; do
  for run in $(gh run list --repo "$R" --status failure --limit 4 --json databaseId -q '.[].databaseId'); do
    gh api "repos/$R/actions/runs/$run" -q '{repo:.repository.full_name,run:.id,attempt:.run_attempt,branch:.head_branch,sha:.head_sha,event:.event,workflow:.name,default:.repository.default_branch}' > /dev/null 2>&1 || continue
    gh api "repos/$R/actions/runs/$run/jobs?filter=latest&per_page=100" -q '.jobs[]|select(.conclusion=="failure")|"\(.id)\t\(.name)\t\([.steps[]|select(.conclusion=="failure")|.name]|join(";"))"' | head -2 | while IFS=$'\t' read -r job name steps; do
      out="logs/${R//\//__}__${run}__${job}"
      [ -s "$out.log" ] && continue
      gh api "repos/$R/actions/jobs/$job/logs" --allow-escape-sequences 2>/dev/null | head -c 6000000 > "$out.log"
      [ -s "$out.log" ] || { rm -f "$out.log"; continue; }
      gh api "repos/$R/actions/runs/$run" | jq --argjson job "$job" --arg name "$name" --arg steps "$steps" '{repo:.repository.full_name,run:.id,attempt:.run_attempt,branch:.head_branch,sha:.head_sha,event:.event,workflow:.name,default_branch:.repository.default_branch,job:$job,job_name:$name,failed_steps:$steps}' > "$out.json" || rm -f "$out.log" "$out.json"
    done
  done
done
ls logs/*.log | wc -l
