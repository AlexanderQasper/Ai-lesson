# Local transcription queue

Launch: `docker compose -f compose.yml -f compose.transcription.yml up -d --build backend asr-worker`.

The dedicated worker processes full recordings with faster-whisper 1.2.1, large-v3-turbo, CPU int8, two threads. It reads the previously downloaded model from `.asr-cache/whisper`. The model cache and uploaded audio are mounted read-only; the worker has no internet access or OpenAI credentials.

The PostgreSQL queue survives Redis/worker restarts. Jobs record source size/mtime, status, progress, lease and attempts. Duplicate requests reuse the existing job/result. Interrupted jobs are retried from the start after the three-minute lease expiry, with at most three automatic attempts. Ordinary processing errors show a manual retry. Completion and transcript insertion share a transaction; superseded leases cannot publish results.

Trimming/deletion is blocked while a job is queued/running. Cancellation prevents publication and is detected at the next segment or stage boundary. It may take time for a current inference call to finish. Transcripts remain unverified, private to the owner, and have no speaker labels in this stage. The old benchmark drafts remain separate.

Progress is the furthest processed audio timestamp, not an ETA. Silent spans may cause jumps. API transcription and lesson analysis are not triggered by this button.

Checks: `docker compose exec -T backend python - < scripts/test-queue.py` uses disposable users/audio and a stub recognizer to check authorization, CSRF, duplicate start, cancellation/retry, edit locks, source version and transactional results. Stop the dedicated worker while running those isolated checks, then start it again. A real-audio smoke test is also required before declaring deployment verified.
