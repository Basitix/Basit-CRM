"""HTTP client wrapper for Evolution API v2 endpoints."""
import logging
from typing import Any, Optional
import requests

from config import settings

logger = logging.getLogger(__name__)


class EvolutionAPIError(Exception):
    """Raised when Evolution API returns an error or network failure."""

    def __init__(self, message: str, status_code: int = 0, payload: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.payload = payload or {}


class EvolutionClient:
    """Thin, fault-tolerant REST client for Evolution API v2."""

    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None):
        self.base_url = (base_url or settings.evolution_api_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.evolution_api_key

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.api_key,
            "Content-Type": "application/json",
        }

    def _request(self, method: str, path: str, json_body: Optional[dict] = None, params: Optional[dict] = None, timeout: tuple[int, int] = (5, 25)) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            resp = requests.request(
                method=method,
                url=url,
                headers=self._headers(),
                json=json_body,
                params=params,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise EvolutionAPIError(f"Network error calling {path}: {exc}", status_code=0) from exc

        try:
            data = resp.json() if resp.content else {}
        except ValueError:
            data = {"raw": resp.text}

        if resp.status_code >= 400:
            msg = data.get("message") or data.get("error") or f"HTTP {resp.status_code}"
            raise EvolutionAPIError(str(msg), status_code=resp.status_code, payload=data if isinstance(data, dict) else {"data": data})
        return data

    def create_instance(self, payload: dict[str, Any]) -> dict:
        return self._request("POST", "/instance/create", json_body=payload)

    def set_settings(self, instance_name: str, mirror_settings: dict[str, Any]) -> dict:
        return self._request("POST", f"/settings/set/{instance_name}", json_body=mirror_settings)

    def set_webhook(self, instance_name: str, webhook_payload: dict[str, Any]) -> dict:
        body = webhook_payload if "webhook" in webhook_payload else {"webhook": {"enabled": True, **webhook_payload}}
        return self._request("POST", f"/webhook/set/{instance_name}", json_body=body)

    def connect_instance(self, instance_name: str, phone_number: Optional[str] = None) -> dict:
        params = {"number": phone_number} if phone_number else None
        return self._request("GET", f"/instance/connect/{instance_name}", params=params)

    def connection_state(self, instance_name: str) -> dict:
        return self._request("GET", f"/instance/connectionState/{instance_name}", timeout=(3, 10))

    def restart_instance(self, instance_name: str) -> dict:
        return self._request("POST", f"/instance/restart/{instance_name}")

    def logout_instance(self, instance_name: str) -> dict:
        return self._request("DELETE", f"/instance/logout/{instance_name}")

    def delete_instance(self, instance_name: str) -> dict:
        return self._request("DELETE", f"/instance/delete/{instance_name}")

    def fetch_instances(self) -> Any:
        return self._request("GET", "/instance/fetchInstances")

    def find_chats(self, instance_name: str, where: Optional[dict] = None) -> list[dict]:
        body = {"where": where} if where else {}
        data = self._request("POST", f"/chat/findChats/{instance_name}", json_body=body, timeout=(5, 30))
        if isinstance(data, list):
            return data
        return data.get("chats", data.get("records", [])) if isinstance(data, dict) else []

    def find_messages(
        self,
        instance_name: str,
        remote_jid: str,
        page: int = 1,
        offset: int = 50,
    ) -> list[dict]:
        """Query stored messages preserving the full @s.whatsapp.net or @g.us remoteJid suffix."""
        payload = {
            "where": {
                "key": {
                    "remoteJid": remote_jid,
                }
            },
            "page": page,
            "offset": offset,
        }
        data = self._request("POST", f"/chat/findMessages/{instance_name}", json_body=payload, timeout=(5, 30))
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            msgs = data.get("messages")
            if isinstance(msgs, dict):
                return msgs.get("records", [])
            if isinstance(msgs, list):
                return msgs
            return data.get("records", [])
        return []

    def get_base64_from_media_message(self, instance_name: str, message_key: dict[str, Any], convert_to_mp4: bool = False) -> dict:
        payload = {
            "message": {"key": message_key},
            "convertToMp4": convert_to_mp4,
        }
        return self._request("POST", f"/chat/getBase64FromMediaMessage/{instance_name}", json_body=payload, timeout=(5, 45))

    def fetch_profile_picture_url(self, instance_name: str, number: str) -> Optional[str]:
        data = self._request("POST", f"/chat/fetchProfilePictureUrl/{instance_name}", json_body={"number": number})
        if isinstance(data, dict):
            return data.get("profilePictureUrl") or data.get("wpi")
        return None
