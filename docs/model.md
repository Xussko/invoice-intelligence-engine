# Classification boundary

Offline mode searches full product phrases and removes excluded matches. The longest unique matching example wins. Uncertain products stay unclassified. No provider is called and usage is explicitly marked not_used.

The optional CLI mode bedrock requires INVOICE_REGION, INVOICE_MODEL and INVOICE_APPROVED set to the exact region/model pair separated by a slash. Use only an approved sandbox with short-lived credentials and a verified [Converse tool model](https://docs.aws.amazon.com/bedrock/latest/userguide/tool-use-client-side.html). No live model has been exercised. Test doubles exist only in tests.

At most 12 lines enter one conversation. A search returns definitions without rates. Context lookup is limited to this invoice. A valid recommendation must also agree with the independent phrase check to auto-complete. This conservative design limits gains over the baseline. No model determines amounts.

A worker durably reserves a unique slot under its classification lease before
calling the provider. The same attempt ID links the reservation to a response
or transport-error receipt. Replaying an identical receipt keeps one entry.
An interrupted reservation consumes one of six slots across recovery and
manual retries. The record cannot establish whether the provider received or
billed an interrupted request. A later invocation starts a new conversation
within the remaining budget. Stored model, region and prompt revisions pin
recovery, including legacy usage rows.

Each request allows 1,536 output tokens, 12,000 serialized message characters
and a 12-second read timeout. The loop stops starting calls after 55 seconds
or 16,000 known cumulative tokens. A last call can cross the token threshold.
One JSON repair is allowed per conversation. Missing usage keeps the
corresponding aggregate unknown, with known usage retained in individual
receipts. The ledger contains attempt ID, model, region, prompt revision,
state, provider request ID when supplied, latency and allowlisted tool names.
Invoice text stays out of the ledger and metrics. Cloud worker metrics count
reservations and report token totals for that delivery when known.
