#!/usr/bin/env bash
set -euo pipefail
cd /home/deploy/lesson-ai
umask 077
mkdir -p asr-results/new-lesson-pilot
docker compose up -d --build --no-deps backend
docker compose -f compose.yml -f compose.asr.yml --profile asr build asr-test
for model in small large-v3-turbo; do
 docker compose -f compose.yml -f compose.asr.yml --profile asr run --rm --no-deps -T --entrypoint python asr-test /output/local-audio-pilot.py --engine "$model"
done
docker compose -f compose.yml -f compose.asr.yml -f compose.parakeet.yml --profile asr build asr-test
docker compose -f compose.yml -f compose.asr.yml -f compose.parakeet.yml --profile asr run --rm --no-deps -T --entrypoint python asr-test /output/local-audio-pilot.py --engine parakeet
echo LOCAL_ASR_COMPLETE
docker compose exec -T backend python - --audio /data/audio/1/2f233ed7-4127-41ca-bfe5-3e09a35cb666.mp3 --output /data/asr-pilot/2f233ed7-4127-41ca-bfe5-3e09a35cb666 --seconds 120 < scripts/api-audio-pilot.py
docker compose cp backend:/data/asr-pilot/2f233ed7-4127-41ca-bfe5-3e09a35cb666/openai-diarized.json asr-results/new-lesson-pilot/openai-diarized.json
python3 scripts/import-audio-pilot.py
echo PILOT_COMPLETE
