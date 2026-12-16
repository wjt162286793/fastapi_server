# Internationalization

The API uses the request's `Accept-Language` header to return supported user-facing prompts in English while preserving Chinese as the default. The frontend sends this header with API requests; it can also be set by other API clients.

The frontend locale and request integration are documented in the [frontend internationalization guide](https://github.com/wjt162286793/integration_project/blob/main/docs/internationalization.md).

## Localized Messages

Add stable Chinese-to-English message pairs to `app/i18n.py`. `prefers_english()` parses language preferences and quality weights. The response middleware localizes JSON message fields and adds `Vary: Accept-Language` so caches distinguish language variants.

Only the `msg`, `detail`, and `error` fields are eligible for automatic translation. General `message` fields and values under `data` are deliberately left unchanged. This protects user records and other response content from being treated as interface text.

Server-Sent Events are not JSON responses. The chat route translates its user-facing error events explicitly. The DevOps plain-text log-not-found response is also localized explicitly; downloaded log contents are not modified.

## Adding Coverage

1. Add fixed prompts to `MESSAGES` in `app/i18n.py`.
2. For variable prompts, add narrowly scoped handling in `translate_message()` rather than rewriting arbitrary response data.
3. Add tests that verify both the English prompt and the unchanged non-message data.

## Validation

From the repository root, activate the project virtual environment if one is in use, then run:

```powershell
python -m pytest -q
```

The tests cover language negotiation, nested validation details, response-field boundaries, and localized authentication prompts.
