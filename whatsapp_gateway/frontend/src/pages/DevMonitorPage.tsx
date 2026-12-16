import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AnimatedButton,
  FloatingLabelInput,
  GlassCard,
  StatusBadge,
  type StatusBadgeVariant,
} from "../components/ui";
import { cn } from "../lib/cn";
import type {
  AgentInstance,
  DiagnosticLogItem,
  MirroredChat,
  MirroredMessage,
  RawStreamEvent,
  SocketStatus,
} from "../types/whatsapp";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:5001").replace(/\/$/, "");
const DEV_API_KEY = (import.meta.env.VITE_DEV_CONSOLE_API_KEY || "").trim();

const SOCKET_STATUS_VARIANT: Record<SocketStatus, StatusBadgeVariant> = {
  OPEN: "success",
  CONNECTING: "accent",
  QR_REQUIRED: "accent",
  CLOSE: "danger",
  CONFLICT: "warning",
  BANNED_OR_RESTRICTED: "danger",
  SERVICE_PAUSED: "neutral",
  CREATED: "neutral",
};

const ACK_META: Record<MirroredMessage["ack_status"], { text: string; className: string }> = {
  READ: { text: "✓✓ READ", className: "text-[#3ECF8E]" },
  DELIVERY_ACK: { text: "✓✓ DELIVERED", className: "text-zinc-400" },
  SERVER_ACK: { text: "✓ SERVER", className: "text-zinc-400" },
  ERROR: { text: "! ERROR", className: "text-rose-400" },
  PENDING: { text: "◷ PENDING", className: "text-amber-400" },
};

function formatTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export const DevMonitorPage: React.FC = () => {
  const [role, setRole] = useState<"DEV" | "OWNER" | "AGENT">("DEV");
  const [agentIdFilter, setAgentIdFilter] = useState<string>("");

  const [instances, setInstances] = useState<AgentInstance[]>([]);
  const [selectedInstanceId, setSelectedInstanceId] = useState<number | "ALL">("ALL");
  const [chats, setChats] = useState<MirroredChat[]>([]);
  const [selectedChat, setSelectedChat] = useState<MirroredChat | null>(null);
  const [messages, setMessages] = useState<MirroredMessage[]>([]);
  const [chatSearch, setChatSearch] = useState("");
  const [unreadOnly, setUnreadOnly] = useState(false);

  const [streamEvents, setStreamEvents] = useState<RawStreamEvent[]>([]);
  const [streamPaused, setStreamPaused] = useState(false);
  const [streamFilter, setStreamFilter] = useState("");
  const [queueDepths, setQueueDepths] = useState<Record<string, number>>({});
  const [diagLogs, setDiagLogs] = useState<DiagnosticLogItem[]>([]);
  const [urgentAlerts, setUrgentAlerts] = useState<string[]>([]);

  const [qrModalInstance, setQrModalInstance] = useState<AgentInstance | null>(null);
  const [provisionOpen, setProvisionOpen] = useState(false);
  const [newAgentId, setNewAgentId] = useState("");
  const [newAgentName, setNewAgentName] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const streamPausedRef = useRef(streamPaused);
  streamPausedRef.current = streamPaused;
  const selectedChatRef = useRef(selectedChat);
  selectedChatRef.current = selectedChat;

  const mediaQuerySuffix = useMemo(() => {
    const params = new URLSearchParams({ role });
    if (role === "AGENT" && agentIdFilter) params.set("agent_id", agentIdFilter);
    if (DEV_API_KEY) params.set("api_key", DEV_API_KEY);
    return `?${params.toString()}`;
  }, [role, agentIdFilter]);

  const authHeaders = useMemo(
    () => ({
      "Content-Type": "application/json",
      "X-Role": role,
      ...(role === "AGENT" && agentIdFilter ? { "X-Agent-Id": agentIdFilter } : {}),
      ...(DEV_API_KEY ? { "X-Api-Key": DEV_API_KEY } : {}),
    }),
    [role, agentIdFilter]
  );

  const fetchInstances = useCallback(async () => {
    const res = await fetch(`${API_BASE}/api/dev/instances`, { headers: authHeaders });
    if (res.ok) {
      const data = await res.json();
      setInstances(data.instances || []);
    }
  }, [authHeaders]);

  const fetchChats = useCallback(async () => {
    const params = new URLSearchParams();
    if (selectedInstanceId !== "ALL") params.set("instance_id", String(selectedInstanceId));
    if (unreadOnly) params.set("unread_only", "true");
    if (chatSearch.trim()) params.set("q", chatSearch.trim());
    const res = await fetch(`${API_BASE}/api/dev/chats?${params.toString()}`, { headers: authHeaders });
    if (res.ok) {
      const data = await res.json();
      setChats(data.chats || []);
    }
  }, [authHeaders, selectedInstanceId, unreadOnly, chatSearch]);

  const fetchMessages = useCallback(
    async (chatId: number) => {
      const res = await fetch(`${API_BASE}/api/dev/chats/${chatId}/messages`, { headers: authHeaders });
      if (res.ok) {
        const data = await res.json();
        setMessages(data.messages || []);
      }
    },
    [authHeaders]
  );

  const fetchDiagnostics = useCallback(async () => {
    if (role === "AGENT") return;
    const res = await fetch(`${API_BASE}/api/dev/diagnostics`, { headers: authHeaders });
    if (res.ok) {
      const data = await res.json();
      setQueueDepths(data.queue_depths || {});
      setDiagLogs(data.logs || []);
    }
  }, [authHeaders, role]);

  useEffect(() => {
    fetchInstances();
    fetchChats();
    fetchDiagnostics();
  }, [fetchInstances, fetchChats, fetchDiagnostics]);

  useEffect(() => {
    if (selectedChat) {
      fetchMessages(selectedChat.id);
    } else {
      setMessages([]);
    }
  }, [selectedChat, fetchMessages]);

  // Real-time SSE subscription for live webhooks, QR scans, socket health, and messages
  useEffect(() => {
    const params = new URLSearchParams({ role });
    if (role === "AGENT" && agentIdFilter) params.set("agent_id", agentIdFilter);
    if (DEV_API_KEY) params.set("api_key", DEV_API_KEY);

    const es = new EventSource(`${API_BASE}/api/dev/stream?${params.toString()}`);
    es.addEventListener("monitor", (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent).data) as {
          type: string;
          ts: string;
          data: Record<string, unknown>;
        };

        if (!streamPausedRef.current) {
          setStreamEvents((prev) => [
            {
              id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
              ts: parsed.ts,
              type: parsed.type,
              data: parsed.data,
            },
            ...prev.slice(0, 149),
          ]);
        }

        if (parsed.type === "instance_updated" || parsed.type === "qr_updated") {
          const updated = parsed.data as unknown as AgentInstance;
          setInstances((prev) => prev.map((inst) => (inst.id === updated.id ? { ...inst, ...updated } : inst)));
          setQrModalInstance((curr) => {
            if (!curr || curr.id !== updated.id) return curr;
            if (updated.socket_status === "OPEN") return null;
            return { ...curr, ...updated };
          });
        } else if (parsed.type === "new_message") {
          const msg = parsed.data as unknown as MirroredMessage;
          fetchChats();
          if (selectedChatRef.current && selectedChatRef.current.id === msg.chat_id) {
            setMessages((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]));
          }
        } else if (parsed.type === "message_updated") {
          const msg = parsed.data as unknown as MirroredMessage;
          if (selectedChatRef.current && selectedChatRef.current.id === msg.chat_id) {
            setMessages((prev) => prev.map((m) => (m.id === msg.id ? msg : m)));
          }
        } else if (parsed.type === "urgent_alert") {
          const text = String((parsed.data as { message?: string }).message || "Urgent WhatsApp alert");
          setUrgentAlerts((prev) => [text, ...prev.slice(0, 4)]);
          fetchInstances();
        } else if (parsed.type === "gap_scan_completed") {
          fetchInstances();
          fetchDiagnostics();
          fetchChats();
        }
      } catch {
        // Ignore malformed SSE frames
      }
    });

    return () => {
      es.close();
    };
  }, [role, agentIdFilter, fetchChats, fetchDiagnostics, fetchInstances]);

  const handleScanQr = async (inst: AgentInstance) => {
    setBusyAction(`qr-${inst.id}`);
    setQrModalInstance((curr) => curr || inst);
    try {
      const res = await fetch(`${API_BASE}/api/dev/instances/${inst.id}/qr`, { headers: authHeaders });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.instance) {
        setQrModalInstance(data.instance);
        await fetchInstances();
      } else {
        setUrgentAlerts((prev) => [`QR fetch failed (${res.status}): ${data.error || "Unknown error"}`, ...prev.slice(0, 4)]);
      }
    } catch (err) {
      setUrgentAlerts((prev) => [`QR request failed: ${String(err)}`, ...prev.slice(0, 4)]);
    } finally {
      setBusyAction(null);
    }
  };

  const handleForceGapSync = async (instId: number) => {
    setBusyAction(`sync-${instId}`);
    try {
      await fetch(`${API_BASE}/api/dev/instances/${instId}/gap-sync?inline=true`, {
        method: "POST",
        headers: authHeaders,
      });
      await Promise.all([fetchInstances(), fetchChats(), fetchDiagnostics()]);
      if (selectedChat) await fetchMessages(selectedChat.id);
    } finally {
      setBusyAction(null);
    }
  };

  const handleRestart = async (instId: number) => {
    setBusyAction(`restart-${instId}`);
    try {
      await fetch(`${API_BASE}/api/dev/instances/${instId}/restart`, {
        method: "POST",
        headers: authHeaders,
      });
      await fetchInstances();
    } finally {
      setBusyAction(null);
    }
  };

  const handleLogout = async (instId: number) => {
    setBusyAction(`logout-${instId}`);
    try {
      await fetch(`${API_BASE}/api/dev/instances/${instId}/logout`, {
        method: "POST",
        headers: authHeaders,
      });
      await fetchInstances();
    } finally {
      setBusyAction(null);
    }
  };

  const handleProvision = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction("provision");
    try {
      const res = await fetch(`${API_BASE}/api/dev/instances`, {
        method: "POST",
        headers: authHeaders,
        body: JSON.stringify({
          agent_id: newAgentId,
          agent_name: newAgentName,
          phone_number: newPhone,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.instance) {
        setProvisionOpen(false);
        setNewAgentId("");
        setNewAgentName("");
        setNewPhone("");
        await fetchInstances();
        if (data.instance.socket_status !== "OPEN") {
          setQrModalInstance(data.instance);
        }
      } else {
        setUrgentAlerts((prev) => [
          `Failed to create/generate QR (${res.status}): ${data.error || "Check backend connection"}`,
          ...prev.slice(0, 4),
        ]);
      }
    } catch (err) {
      setUrgentAlerts((prev) => [`Request failed: ${String(err)}`, ...prev.slice(0, 4)]);
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeepHistory = async () => {
    if (!selectedChat) return;
    setBusyAction("deep-history");
    try {
      await fetch(`${API_BASE}/api/dev/chats/${selectedChat.id}/deep-history`, {
        method: "POST",
        headers: authHeaders,
        body: JSON.stringify({ start_page: 2, pages: 2 }),
      });
      await fetchMessages(selectedChat.id);
    } finally {
      setBusyAction(null);
    }
  };

  const filteredStream = useMemo(() => {
    const q = streamFilter.trim().toLowerCase();
    if (!q) return streamEvents;
    return streamEvents.filter(
      (ev) => ev.type.toLowerCase().includes(q) || JSON.stringify(ev.data).toLowerCase().includes(q)
    );
  }, [streamEvents, streamFilter]);

  return (
    <div className="min-h-screen flex flex-col bg-zinc-950 text-zinc-100">
      {/* Top Bar */}
      <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-4 border-b border-zinc-800/60 bg-zinc-950/85 px-5 py-3 backdrop-blur-md">
        <div>
          <h1 className="text-base font-semibold tracking-tight text-zinc-50">
            WhatsApp Passive Mirror &amp; Dev Diagnostics Console
          </h1>
          <p className="mt-0.5 text-xs text-zinc-400">
            Triple-Layer Zero-Loss Architecture · Passive Mode (readMessages=false, alwaysOnline=false)
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs font-medium text-zinc-400">
            <span>View Role</span>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as "DEV" | "OWNER" | "AGENT")}
              className="rounded-lg border border-white/10 bg-zinc-900/70 px-3 py-1.5 text-sm text-zinc-100 transition-colors hover:border-white/20 focus:border-[#4328EB] focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
            >
              <option value="DEV">Developer (Full Internals)</option>
              <option value="OWNER">Company Owner (Super-View)</option>
              <option value="AGENT">Sales Agent (Own Line Only)</option>
            </select>
          </label>

          {role === "AGENT" && (
            <FloatingLabelInput
              label="Agent ID"
              value={agentIdFilter}
              onChange={(e) => setAgentIdFilter(e.target.value)}
              containerClassName="w-36"
            />
          )}

          {role !== "AGENT" && (
            <AnimatedButton variant="primary" onClick={() => setProvisionOpen(true)}>
              + Add Agent Line
            </AnimatedButton>
          )}
        </div>
      </header>

      {/* Urgent Alerts Banner (401 / 403 / 440) */}
      {urgentAlerts.length > 0 && (
        <div className="flex items-center justify-between gap-3 border-b border-rose-500/30 bg-rose-950/60 px-5 py-2.5 text-sm text-rose-200">
          <span>⚠ {urgentAlerts[0]}</span>
          <AnimatedButton
            variant="danger"
            onClick={() => setUrgentAlerts([])}
            className="px-2.5 py-1 text-xs"
          >
            Dismiss
          </AnimatedButton>
        </div>
      )}

      {/* Top Panel: Multi-Agent Line Health Matrix */}
      <section className="border-b border-zinc-800/60 bg-zinc-950/70 px-5 py-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {instances.map((inst) => {
            const badgeVariant = SOCKET_STATUS_VARIANT[inst.socket_status] || "neutral";
            const parity = inst.parity_24h || {
              webhook_24h: 0,
              scanner_recovered_24h: 0,
              history_sync_24h: 0,
              webhook_capture_pct: 100,
            };
            const isSelected = selectedInstanceId === inst.id;
            return (
              <GlassCard
                key={inst.id}
                className={cn(
                  "p-5 transition-colors",
                  isSelected && "border-[#4328EB]/70 ring-1 ring-indigo-500/30"
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold text-zinc-100">{inst.agent_name}</div>
                    <div className="mt-0.5 truncate text-xs text-zinc-400">
                      +{inst.phone_number} · <code className="font-mono text-zinc-300">{inst.instance_name}</code>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-end gap-1.5">
                    {inst.socket_status === "OPEN" && inst.sleep_state === "sleeping" && (
                      <StatusBadge variant="neutral">SLEEPING</StatusBadge>
                    )}
                    <StatusBadge
                      variant={badgeVariant}
                      dot={inst.socket_status === "OPEN" || inst.socket_status === "CONNECTING"}
                    >
                      {inst.socket_status}
                    </StatusBadge>
                  </div>
                </div>

                {inst.last_disconnect_code && (
                  <div className="mt-3 rounded-lg border border-rose-500/25 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300">
                    Last Disconnect [{inst.last_disconnect_code}]: {inst.last_disconnect_reason}
                  </div>
                )}

                <div className="mt-4 grid grid-cols-2 gap-3">
                  <div>
                    <div className="text-xs font-medium uppercase tracking-wider text-zinc-500">Webhook 24h</div>
                    <div className="mt-0.5 text-lg font-semibold tabular-nums text-zinc-100">
                      {parity.webhook_24h}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs font-medium uppercase tracking-wider text-zinc-500">Recovered</div>
                    <div
                      className={cn(
                        "mt-0.5 text-lg font-semibold tabular-nums",
                        parity.scanner_recovered_24h > 0 ? "text-amber-300" : "text-[#3ECF8E]"
                      )}
                    >
                      {parity.scanner_recovered_24h}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs font-medium uppercase tracking-wider text-zinc-500">Parity</div>
                    <div className="mt-0.5 text-lg font-semibold tabular-nums text-zinc-100">
                      {parity.webhook_capture_pct}%
                    </div>
                  </div>
                  <div>
                    <div className="text-xs font-medium uppercase tracking-wider text-zinc-500">Last Msg</div>
                    <div className="mt-0.5 text-sm font-semibold tabular-nums text-zinc-100">
                      {formatTime(inst.last_message_at)}
                    </div>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap gap-2">
                  <AnimatedButton
                    variant="primary"
                    onClick={() => handleScanQr(inst)}
                    isLoading={busyAction === `qr-${inst.id}`}
                    className="px-2.5 py-1.5 text-xs"
                  >
                    Scan QR Code
                  </AnimatedButton>
                  <AnimatedButton
                    variant="secondary"
                    onClick={() => handleForceGapSync(inst.id)}
                    isLoading={busyAction === `sync-${inst.id}`}
                    className="px-2.5 py-1.5 text-xs"
                  >
                    {busyAction === `sync-${inst.id}` ? "Syncing..." : "Force Gap Sync Now"}
                  </AnimatedButton>
                  <AnimatedButton
                    variant="secondary"
                    onClick={() => handleRestart(inst.id)}
                    isLoading={busyAction === `restart-${inst.id}`}
                    className="px-2.5 py-1.5 text-xs"
                  >
                    Soft Restart
                  </AnimatedButton>
                  <AnimatedButton
                    variant="danger"
                    onClick={() => handleLogout(inst.id)}
                    isLoading={busyAction === `logout-${inst.id}`}
                    className="px-2.5 py-1.5 text-xs"
                  >
                    Logout &amp; Wipe
                  </AnimatedButton>
                </div>
              </GlassCard>
            );
          })}
        </div>
      </section>

      {/* Main 3-Pane Split View */}
      <div
        className={cn(
          "flex-1 grid min-h-[540px] grid-cols-1",
          role === "DEV" ? "lg:grid-cols-[320px_1fr_420px]" : "lg:grid-cols-[340px_1fr]"
        )}
      >
        {/* Left Pane: Global Chat List */}
        <aside className="flex flex-col border-b border-zinc-800/60 bg-zinc-950 lg:border-r lg:border-b-0">
          <div className="flex flex-col gap-2.5 border-b border-zinc-800/60 p-3">
            <select
              value={selectedInstanceId}
              onChange={(e) => setSelectedInstanceId(e.target.value === "ALL" ? "ALL" : Number(e.target.value))}
              className="w-full rounded-lg border border-white/10 bg-zinc-900/70 px-3 py-2 text-sm text-zinc-100 transition-colors hover:border-white/20 focus:border-[#4328EB] focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
            >
              <option value="ALL">All Agent Lines Combined</option>
              {instances.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.agent_name} (+{i.phone_number})
                </option>
              ))}
            </select>
            <div className="flex items-center gap-2.5">
              <FloatingLabelInput
                label="Search name, phone, message"
                value={chatSearch}
                onChange={(e) => setChatSearch(e.target.value)}
                containerClassName="flex-1"
              />
              <label className="flex shrink-0 cursor-pointer items-center gap-1.5 text-xs text-zinc-400 hover:text-zinc-200">
                <input
                  type="checkbox"
                  checked={unreadOnly}
                  onChange={(e) => setUnreadOnly(e.target.checked)}
                  className="h-3.5 w-3.5 rounded accent-[#4328EB]"
                />
                Unread
              </label>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-zinc-800/50">
            {chats.map((ch) => (
              <button
                key={ch.id}
                type="button"
                onClick={() => setSelectedChat(ch)}
                className={cn(
                  "w-full text-start px-3.5 py-2.5 transition-colors cursor-pointer",
                  "hover:bg-white/[0.04]",
                  selectedChat?.id === ch.id && "bg-[#4328EB]/15 border-s-2 border-s-[#4328EB]"
                )}
              >
                <div className="flex items-center justify-between gap-2 text-sm font-semibold text-zinc-100">
                  <span className="truncate">{ch.contact_name}</span>
                  <span className="shrink-0 text-[11px] font-normal tabular-nums text-zinc-500">
                    {formatTime(ch.last_message_at)}
                  </span>
                </div>
                <div className="mt-0.5 text-xs text-indigo-400">
                  Line: {ch.agent_name || ch.instance_name}
                </div>
                <div className="mt-1 truncate text-xs text-zinc-400">
                  {ch.last_message_from_me ? "↗ Agent: " : "↙ Client: "}
                  {ch.last_message_preview || "—"}
                </div>
              </button>
            ))}
          </div>
        </aside>

        {/* Center Pane: Full Conversation Mirror */}
        <main className="flex flex-col bg-[#0d1117]">
          {selectedChat ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800/60 bg-zinc-950/75 px-4 py-3 backdrop-blur-sm">
                <div className="min-w-0">
                  <div className="truncate text-sm font-semibold text-zinc-100">{selectedChat.contact_name}</div>
                  <div className="truncate text-xs text-zinc-400">
                    {selectedChat.remote_jid} · Agent: {selectedChat.agent_name}
                  </div>
                </div>
                <AnimatedButton
                  variant="secondary"
                  onClick={handleDeepHistory}
                  isLoading={busyAction === "deep-history"}
                  className="px-3 py-1.5 text-xs"
                >
                  {busyAction === "deep-history" ? "Loading..." : "Load Older History from Phone"}
                </AnimatedButton>
              </div>

              <div className="flex-1 flex flex-col gap-3 overflow-y-auto p-4">
                {messages.map((m) => {
                  const tick = ACK_META[m.ack_status] || ACK_META.PENDING;
                  const isOutbound = m.from_me;
                  return (
                    <div
                      key={m.id}
                      className={cn(
                        "max-w-[78%] rounded-xl border px-3.5 py-2.5 backdrop-blur-sm shadow-sm",
                        isOutbound ? "self-end" : "self-start",
                        m.is_deleted_on_phone
                          ? "border-rose-500/40 bg-rose-950/40"
                          : isOutbound
                            ? "border-[#4328EB]/35 bg-[#4328EB]/15"
                            : "border-white/10 bg-zinc-900/65"
                      )}
                    >
                      <div className="mb-1.5 flex flex-wrap gap-1.5">
                        <StatusBadge variant={isOutbound ? "accent" : "success"}>
                          {m.sender_role === "AGENT_PHONE"
                            ? "OUTBOUND (Agent Phone)"
                            : m.sender_role === "CRM_API"
                              ? "OUTBOUND (CRM API)"
                              : "INBOUND (Client)"}
                        </StatusBadge>
                        <StatusBadge
                          variant={m.sync_source === "ACTIVE_SCANNER_BACKFILL" ? "warning" : "neutral"}
                        >
                          {m.sync_source === "ACTIVE_SCANNER_BACKFILL" ? "SCANNER_RECOVERED" : m.sync_source}
                        </StatusBadge>
                        {m.is_deleted_on_phone && (
                          <StatusBadge variant="danger">Deleted by Agent on Phone</StatusBadge>
                        )}
                        {m.edit_history && m.edit_history.length > 0 && (
                          <StatusBadge variant="accent">Edited ({m.edit_history.length}x)</StatusBadge>
                        )}
                      </div>

                      {m.quoted_preview && (
                        <div className="mb-1.5 border-s-2 border-[#4328EB] ps-2 text-xs text-zinc-400">
                          Reply to: {m.quoted_preview}
                        </div>
                      )}

                      <div className="whitespace-pre-wrap text-sm text-zinc-100">{m.body || "[Empty payload]"}</div>

                      {m.media_status === "PERSISTED" && m.media_mime_type?.startsWith("image/") && (
                        <img
                          src={`${API_BASE}/api/dev/media/${m.id}${mediaQuerySuffix}`}
                          alt="Mirrored attachment"
                          className="mt-2 max-w-[260px] rounded-lg border border-white/10"
                        />
                      )}
                      {m.media_status === "PERSISTED" && m.media_mime_type?.startsWith("audio/") && (
                        <audio
                          controls
                          src={`${API_BASE}/api/dev/media/${m.id}${mediaQuerySuffix}`}
                          className="mt-2 max-w-full"
                        />
                      )}

                      {m.edit_history && m.edit_history.length > 0 && (
                        <details className="mt-2 text-xs text-zinc-300">
                          <summary className="cursor-pointer text-zinc-400 hover:text-zinc-200">
                            Edit Audit History
                          </summary>
                          {m.edit_history.map((eh, idx) => (
                            <div key={idx} className="mt-1 text-zinc-400">
                              Before: &ldquo;{eh.previous_body}&rdquo; → After: &ldquo;{eh.new_body}&rdquo; (
                              {formatTime(eh.edited_at)})
                            </div>
                          ))}
                        </details>
                      )}

                      <div className="mt-1.5 flex items-center justify-between gap-4 text-[11px] text-zinc-400">
                        <span className="tabular-nums">{formatTime(m.message_timestamp)}</span>
                        <span className={cn("font-medium", tick.className)}>{tick.text}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          ) : (
            <div className="m-auto px-6 text-center text-sm text-zinc-400">
              Select a mirrored chat thread from the left pane to inspect real-time messages.
            </div>
          )}
        </main>

        {/* Right Pane: Dev Raw Event & Webhook Inspector */}
        {role === "DEV" && (
          <aside className="flex flex-col border-t border-zinc-800/60 bg-zinc-900/30 lg:border-t-0 lg:border-l">
            <div className="border-b border-zinc-800/60 bg-zinc-950/75 p-3">
              <div className="flex items-center justify-between gap-2">
                <strong className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
                  Live Webhook &amp; Sync Firehose (SSE)
                </strong>
                <div className="flex gap-1.5">
                  <AnimatedButton
                    variant="secondary"
                    onClick={() => setStreamPaused((p) => !p)}
                    className="px-2.5 py-1 text-xs"
                  >
                    {streamPaused ? "Resume" : "Pause"}
                  </AnimatedButton>
                  <AnimatedButton
                    variant="secondary"
                    onClick={() => setStreamEvents([])}
                    className="px-2.5 py-1 text-xs"
                  >
                    Clear
                  </AnimatedButton>
                </div>
              </div>

              <div className="mt-2.5">
                <FloatingLabelInput
                  label="Filter JSON events (messages.upsert, 428...)"
                  value={streamFilter}
                  onChange={(e) => setStreamFilter(e.target.value)}
                />
              </div>

              {Object.keys(queueDepths).length > 0 && (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {Object.entries(queueDepths).map(([q, depth]) => (
                    <StatusBadge key={q} variant="neutral">
                      {q}: <strong className="text-zinc-100">{depth}</strong>
                    </StatusBadge>
                  ))}
                </div>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-2.5 font-mono text-xs">
              {filteredStream.map((ev) => (
                <GlassCard key={ev.id} spotlight={false} className="mb-2 p-2.5">
                  <div className="mb-1 flex items-center justify-between gap-2 text-indigo-400">
                    <span className="truncate font-semibold">{ev.type}</span>
                    <span className="shrink-0 text-[11px] tabular-nums text-zinc-500">{formatTime(ev.ts)}</span>
                  </div>
                  <pre className="m-0 max-h-40 overflow-auto whitespace-pre-wrap break-words text-[11px] text-zinc-300">
                    {JSON.stringify(ev.data, null, 2)}
                  </pre>
                </GlassCard>
              ))}

              {diagLogs.length > 0 && (
                <div className="mt-3 border-t border-zinc-800/60 pt-2.5">
                  <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                    Recent Recovery &amp; Scanner Diagnostics
                  </div>
                  {diagLogs.slice(0, 15).map((log) => (
                    <div
                      key={log.id}
                      className={cn(
                        "mb-1 text-[11px]",
                        log.severity === "CRITICAL" ? "text-rose-400" : "text-zinc-400"
                      )}
                    >
                      [{formatTime(log.created_at)}] [{log.source}] {log.message}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </aside>
        )}
      </div>

      {/* QR Scan Modal */}
      {qrModalInstance && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <GlassCard className="w-full max-w-sm p-6 text-center">
            <h3 className="text-base font-semibold text-zinc-100">
              Scan QR Code — {qrModalInstance.agent_name}
            </h3>
            <p className="mt-1.5 text-xs text-zinc-400">
              Open WhatsApp on +{qrModalInstance.phone_number} → Linked Devices → Link a Device.
            </p>
            {qrModalInstance.qr_code_base64 ? (
              <img
                src={
                  qrModalInstance.qr_code_base64.startsWith("data:")
                    ? qrModalInstance.qr_code_base64
                    : `data:image/png;base64,${qrModalInstance.qr_code_base64}`
                }
                alt="WhatsApp Pairing QR"
                className="mx-auto mt-4 h-60 w-60 rounded-xl bg-white p-2"
              />
            ) : (
              <div className="mt-4 rounded-xl border border-amber-500/20 bg-amber-500/10 p-6 text-xs text-amber-300">
                Waiting for QR code from Evolution API...
              </div>
            )}
            {qrModalInstance.pairing_code && (
              <div className="mt-3 text-base font-bold tracking-wider text-zinc-100">
                Pairing Code: {qrModalInstance.pairing_code}
              </div>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <AnimatedButton
                variant="primary"
                onClick={() => handleScanQr(qrModalInstance)}
                isLoading={busyAction === `qr-${qrModalInstance.id}`}
              >
                Refresh QR
              </AnimatedButton>
              <AnimatedButton variant="secondary" onClick={() => setQrModalInstance(null)}>
                Close
              </AnimatedButton>
            </div>
          </GlassCard>
        </div>
      )}

      {/* Provision Modal */}
      {provisionOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <GlassCard className="w-full max-w-sm p-6">
            <form onSubmit={handleProvision} className="space-y-3 text-start">
              <h3 className="text-base font-semibold text-zinc-100">Provision Agent Passive Mirror Line</h3>
              <p className="text-xs text-zinc-400">Create a dedicated passive mirror instance and pairing QR.</p>
              <FloatingLabelInput
                required
                label="Agent ID (e.g. 101)"
                value={newAgentId}
                onChange={(e) => setNewAgentId(e.target.value)}
              />
              <FloatingLabelInput
                required
                label="Agent Full Name"
                value={newAgentName}
                onChange={(e) => setNewAgentName(e.target.value)}
              />
              <FloatingLabelInput
                required
                label="WhatsApp Phone (e.g. 201001234567)"
                value={newPhone}
                onChange={(e) => setNewPhone(e.target.value)}
              />
              <div className="flex justify-end gap-2 pt-2">
                <AnimatedButton variant="secondary" onClick={() => setProvisionOpen(false)}>
                  Cancel
                </AnimatedButton>
                <AnimatedButton
                  type="submit"
                  variant="primary"
                  isLoading={busyAction === "provision"}
                >
                  {busyAction === "provision" ? "Creating..." : "Create & Generate QR"}
                </AnimatedButton>
              </div>
            </form>
          </GlassCard>
        </div>
      )}
    </div>
  );
};

export default DevMonitorPage;
