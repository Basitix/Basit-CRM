# Official Meta (WhatsApp Cloud) API

## Purpose
Stateless HTTP client for Meta's official WhatsApp Cloud Graph API handling webhook signature verification, outbound message/template/media sends, typing indicators, inbound media downloads, and WABA subscription diagnostics.

## Where it lives
- `app/integrations/whatsapp.py` (183 lines — Graph API client & `WhatsAppError`)
- Shared webhook routes & cost tracking: `app/routes/whatsapp.py` (`/webhook`, `/webhook/<line_id>`, `/usage`, `/diagnostics`), `app/routes/developer.py` (shared/per-line Meta setup & test), `app/static/js/cost.js`
- Tests: `tests/test_whatsapp.py`, `tests/test_agent_lines.py`, `tests/test_whatsapp_diagnostics.py`

## How it works
- **Config**: `config()` resolves shared credentials; `config_for(line=None)` resolves per-agent `WhatsAppPhoneNumber` token (`wa_line_{line.id}_token`) falling back to shared `verify_token` and `app_secret`.
- **Transport & Error Taxonomy**: All HTTP calls route through `_request()` (test patch seam) → `_call()` → `_classify()`, raising structured `WhatsAppError(kind, message, status, code, payload)` with `.retryable` (`rate_limited | temporary`) and kinds `token_expired`, `rate_limited`, `window_closed`, `temporary`, `rejected`.
- **Operations**: `verify_signature()` (`X-Hub-Signature-256` HMAC-SHA256), `send()`, `upload_media()`, `send_typing()`, `media_meta()`, `download()` (chunked streaming with `max_bytes` cap), `phone_number_info()`, `app_subscriptions()`, `waba_apps()`, `subscribe_waba()`.

## External dependencies
- **Third-party API**: Meta Graph API (`https://graph.facebook.com/{WHATSAPP_API_VERSION}`).
- **Libraries**: `requests`, stdlib `hashlib`, `hmac`, `os`.
- **Env vars**: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `META_APP_SECRET`, `WHATSAPP_API_VERSION` (default `"v26.0"`), plus cost estimator env vars in `routes/whatsapp.py` (`WHATSAPP_COST_PER_MESSAGE_USD`, `WHATSAPP_COST_TEXT_USD`, `WHATSAPP_COST_TEMPLATE_USD`, `WHATSAPP_COST_RECEIVED_USD`).
- **Secrets (`AppSecret`)**: Shared (`whatsapp_access_token`, `whatsapp_phone_number_id`, `whatsapp_verify_token`, `meta_app_secret`) and per-line (`wa_line_{id}_token`, `wa_line_{id}_verify_token`, `wa_line_{id}_app_secret`).
- **Rate limits & costs**: Paid per conversation/message under Meta pricing (24-hour customer-service window enforced in [messaging-orchestration.md](./messaging-orchestration.md) and [evolution-anti-ban-outbound-queue.md](./evolution-anti-ban-outbound-queue.md)); Meta Graph API tier rate limits (`429` / codes `4, 80007, 130429, 131056`).

## Data & DB
- **Reads**: `app_secrets` indirectly via `secrets_store.resolve()` / `get_secret()`, plus attributes of passed `WhatsAppPhoneNumber` (`id`, `agent_id`, `phone_number_id`).
- **Writes**: None.
- **Migrations needed**: None for the client itself.

## Coupling
- **Imports from app**: Only lazy imports of `app.secrets_store.resolve` and `get_secret`. Zero CRM/real-estate logic.
- **App imports from it**: `integrations/evolution.py` (reuses `WhatsAppError`), `messaging.py`, `routes/whatsapp.py`, `routes/developer.py`, `outbound_queue.py`, `ops.py`.
- **Hard-coded values**: Graph base URL `https://graph.facebook.com`, default `WHATSAPP_API_VERSION = "v26.0"`, timeouts `(5, 20)` and `(10, 120)` for media uploads, download chunk size `65536`.
- **Global state**: None.

## Configuration today
- **DB (`AppSecret`) > Env**: All 4 shared credentials via `secrets_store.resolve()`. Per-line tokens are DB-only (`AppSecret`).
- **Env only**: `WHATSAPP_API_VERSION`.
- **Hard-coded**: Base URL, HTTP timeouts, chunk size.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — 183-line stateless client with zero CRM coupling and only two lazy `secrets_store` imports.
- **Editability: 5/5** — Small, cohesive module with a single `_request()` seam and clean `WhatsAppError` taxonomy.
- **Configurability: 4/5** — Credentials and API version are configurable; timeouts and base URL are hard-coded but trivial to parameterize.
- **Test coverage / verifiability: 4/5** — Heavily exercised via 77 tests in `tests/test_whatsapp.py`, `test_agent_lines.py`, and `test_whatsapp_diagnostics.py` (HTTP-mocked; static audit did not run `pytest` or live Meta sandbox).
- **Overall Core-readiness: 4.5/5**

## Extraction plan
1. Lift `app/integrations/whatsapp.py` into `packages/py-core/basitix_core/whatsapp/cloud_client.py`.
2. Decouple `config()`/`config_for()` from `secrets_store` by accepting a `WhatsAppCloudConfig` dataclass (keep a thin adapter in app code or `basitix_core.secrets`).
3. Move `WhatsAppError` to `packages/py-core/basitix_core/whatsapp/errors.py` so both Cloud API and Evolution share it without cross-importing.
4. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class WhatsAppCloudConfig:
       access_token: str
       phone_number_id: str
       verify_token: str = ""
       app_secret: str = ""
       api_version: str = "v26.0"
       base_url: str = "https://graph.facebook.com"
       timeout: tuple[float, float] = (5.0, 20.0)
       upload_timeout: tuple[float, float] = (10.0, 120.0)

   class WhatsAppCloudClient:
       def __init__(self, cfg: WhatsAppCloudConfig, session: requests.Session | None = None): ...
       @staticmethod
       def verify_signature(raw_body: bytes, signature_header: str, app_secret: str) -> bool: ...
       def send(self, payload: dict) -> dict: ...
       def upload_media(self, data: bytes, mime: str, filename: str) -> str: ...
       def send_typing(self, message_id: str) -> None: ...
       def media_meta(self, media_id: str) -> dict: ...
       def download_media(self, url: str, max_bytes: int) -> tuple[bytes, str]: ...
       def phone_number_info(self) -> dict: ...
       def subscribe_waba(self, waba_id: str) -> dict: ...
   ```
5. **Extension points**: Custom `requests.Session` / tracer hook, credential resolver callback.

## Risks & blockers
- **Default `WHATSAPP_API_VERSION = "v26.0"`**: Hard-coded default may fall out of sync with Meta Graph API deprecation cycles; must stay env-configurable.
- **Token expiration & key rotation**: Non-System-User tokens expire; `AppSecret` decryption breaks silently if `SECRET_KEY` rotates without `MM_SECRETS_KEY` (see [secrets-and-settings.md](./secrets-and-settings.md)).
- **Multi-app shared webhook validation**: In `app/routes/whatsapp.py:_receive_shared()`, a single `X-Hub-Signature-256` header is validated against all matched line configs (breaks if one webhook payload spans lines from different Meta Apps).

## Effort
**S** — No upstream dependencies (only requires injecting credentials instead of importing `secrets_store`). Ideal first messaging extraction.
