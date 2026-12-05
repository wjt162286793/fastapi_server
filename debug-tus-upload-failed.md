# Tus Upload Failure: Current Status

## Original symptom

The large-file page reported `Upload failed` and `0 of 1 file uploaded` for `webpdf.zip`. The screenshot did not include the failed request or response.

## Root cause

The Uppy page sent Tus protocol requests to `/fileMode`, while the FastAPI service only implemented multipart `/fileMode/upload`. FastAPI therefore could not handle Tus creation and chunk requests.

## Current implementation

- Tus protocol handling now runs in the official `tusd` v2.10.4 binary; FastAPI no longer implements Tus endpoints.
- tusd stores data files and JSON `.info` metadata in the same directory FastAPI uses for downloads.
- FastAPI validates Tus creation Hooks and registers completed files by calculating SHA-256 on the server.
- The frontend has distinct local/standalone and main-app sub-application Tus paths.
- The README contains Windows/Linux launch commands and an Nginx example with streaming, HTTPS proxying, CORS preflight, and per-request authentication.

## Verification

- Backend test suite: `8 passed`.
- Bigdata production build: passed; existing CSS syntax and large-chunk warnings remain.
- Official tusd Windows and Linux v2.10.4 release archive checksums match the pinned values in the launch script.
- Real tusd smoke test: CORS preflight passed; missing-token creation was rejected with HTTP 401.
- Real tusd authenticated flow: creation returned HTTP 201, PATCH returned HTTP 204, and the uploaded data and `.info` metadata were persisted.
- Important storage behavior: tusd may keep `Offset` at `0` in `.info` after completion. The backend therefore checks the data file size against `Size`; it does not use `.info.Offset` as the completion signal.

## Remaining deployment checks

- Restart the existing FastAPI process so it loads the new Hook and `auth-check` routes. A smoke test against the previously running process returned 405 because that process was started before these routes were added.
- The repository does not contain the live production reverse-proxy configuration. Apply the Nginx example from `README.md`, use HTTPS, and keep tusd bound to loopback unless the proxy is on another host.
- Retry `webpdf.zip` in the actual browser after restarting the backend and tusd. The running local browser application has not yet been retried.
