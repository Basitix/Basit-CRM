export type SocketStatus =
  | "CREATED"
  | "CONNECTING"
  | "OPEN"
  | "CLOSE"
  | "QR_REQUIRED"
  | "CONFLICT"
  | "BANNED_OR_RESTRICTED"
  | "SERVICE_PAUSED";

export interface ParityStats24h {
  webhook_24h: number;
  scanner_recovered_24h: number;
  history_sync_24h: number;
  webhook_capture_pct: number;
}

export interface AgentInstance {
  id: number;
  agent_id: string;
  agent_name: string;
  phone_number: string;
  instance_name: string;
  evolution_instance_id?: string | null;
  avatar_url?: string | null;
  socket_status: SocketStatus;
  last_disconnect_code?: number | null;
  last_disconnect_reason?: string | null;
  qr_code_base64?: string | null;
  pairing_code?: string | null;
  qr_updated_at?: string | null;
  phone_battery?: number | null;
  phone_plugged?: boolean | null;
  phone_online: boolean;
  last_heartbeat_at?: string | null;
  last_message_at?: string | null;
  reconnect_attempts: number;
  sleep_state?: "awake" | "sleeping" | "unopened";
  mirror_settings?: Record<string, unknown>;
  parity_24h?: ParityStats24h;
}

export interface MirroredChat {
  id: number;
  instance_id: number;
  instance_name?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  remote_jid: string;
  contact_name: string;
  profile_pic_url?: string | null;
  is_group: boolean;
  unread_count: number;
  last_message_at?: string | null;
  last_scanned_at?: string | null;
  last_message_preview?: string | null;
  last_message_from_me?: boolean | null;
  lead_tag?: string | null;
}

export interface MessageEditEntry {
  previous_body: string | null;
  new_body: string;
  edited_at: string;
}

export interface MirroredMessage {
  id: number;
  instance_id: number;
  chat_id: number;
  remote_jid: string;
  wa_message_id: string;
  from_me: boolean;
  sender_role: "CUSTOMER" | "AGENT_PHONE" | "CRM_API";
  participant_jid?: string | null;
  message_type: string;
  body?: string | null;
  caption?: string | null;
  media_mime_type?: string | null;
  media_local_path?: string | null;
  media_status: "NONE" | "PENDING" | "PERSISTED" | "FAILED";
  quoted_wa_message_id?: string | null;
  quoted_preview?: string | null;
  ack_status: "PENDING" | "SERVER_ACK" | "DELIVERY_ACK" | "READ" | "ERROR";
  ack_code?: number | null;
  sync_source:
    | "LIVE_WEBHOOK"
    | "ACTIVE_SCANNER_BACKFILL"
    | "HISTORY_SYNC"
    | "DEEP_HISTORY_PULL";
  is_deleted_on_phone: boolean;
  deleted_at?: string | null;
  edit_history: MessageEditEntry[];
  message_timestamp: string;
  captured_at: string;
}

export interface RawStreamEvent {
  id: string;
  ts: string;
  type: string;
  data: Record<string, unknown>;
}

export interface DiagnosticLogItem {
  id: number;
  instance_id?: number | null;
  event_type: string;
  source: string;
  severity: "INFO" | "WARN" | "ERROR" | "CRITICAL";
  status_code?: number | null;
  latency_ms?: number | null;
  message: string;
  created_at: string;
}
