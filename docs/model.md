# Classification boundary

Offline mode searches full product phrases and removes excluded matches. The longest unique matching example wins. Uncertain products stay unclassified. No provider is called and usage is explicitly marked not_used.

The optional CLI mode bedrock requires INVOICE_REGION, INVOICE_MODEL and INVOICE_APPROVED set to the exact region/model pair separated by a slash. Use only an approved sandbox with short-lived credentials and a verified [Converse tool model](https://docs.aws.amazon.com/bedrock/latest/userguide/tool-use-client-side.html). No live model has been exercised. Test doubles exist only in tests.

At most 12 lines enter one conversation. A search returns definitions without rates. Context lookup is limited to this invoice. A valid recommendation must also agree with the independent phrase check to auto-complete. This conservative design limits gains over the baseline. No model determines amounts.

The loop caps calls at six across recorded attempts. Each request allows 1,536 output tokens, 12,000 serialized message characters and a 12-second read timeout. It stops starting calls after 55 seconds or 16,000 observed cumulative tokens. Up to one JSON repair is permitted. A last call may cross the threshold. Missing usage makes the corresponding total unknown. A transport timeout cannot prove whether billing occurred. Usage events record request ID, attempt, model, region, prompt revision, latency and tool names. No invoice text is logged. Model drift, prices, region support and access must be verified before enabling calls.
