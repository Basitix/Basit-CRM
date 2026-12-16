#!/usr/bin/env python3
"""One-off migration/reconciliation script to discover LID -> phone mappings and merge split Evolution chats.

Discovers deterministic LID <-> phone pairs per WhatsApp line from:
  1. Existing `whatsapp_lid_mappings` rows
  2. Exact `provider_message_id` overlaps across conversations on the same line
  3. Quoted `context_provider_id` (`stanzaId`) cross-links and safe `quoted_participant` (excluding self LID)
  4. Historical `evolution_webhook_events` (same message ID across `MESSAGES_UPSERT`/`SEND_MESSAGE`/`MESSAGES_SET`/`MESSAGES_UPDATE`,
     plus any payload exposing both `@lid` and a real phone JID)
  5. Optional live Evolution API `/chat/findMessages` check for remaining unmapped `lid:` chats

Never maps contacts by `pushName` alone.

Usage:
  python scripts/merge_split_lid_conversations.py --dry-run
  python scripts/merge_split_lid_conversations.py
  python scripts/merge_split_lid_conversations.py --line-id 1 --no-evolution-api
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import create_app
from app.extensions import db
from app import clients_service
from app.integrations import evolution
from app.models import (
    ClientContact,
    Conversation,
    EvolutionWebhookEvent,
    Message,
    WhatsAppLidMapping,
    WhatsAppPhoneNumber,
)


def _discover_self_lid(line: WhatsAppPhoneNumber) -> str:
    """Identify `line`'s own WhatsApp LID from stored messages so it is never mapped to a client."""
    existing = evolution.get_line_self_lid(line)
    if existing:
        return existing

    # 1. Any inbound message whose quoted_participant is a different @lid than its own @lid remote_jid
    # 2. Any message quoting a known direction='out' message on this line
    rows = (
        db.session.query(Message, ClientContact)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(ClientContact, ClientContact.id == Conversation.contact_id)
        .filter(Conversation.number_id == line.id)
        .all()
    )
    dir_by_pid: dict[str, set[str]] = defaultdict(set)
    for m, _ in rows:
        if m.provider_message_id:
            dir_by_pid[m.provider_message_id].add(m.direction)

    votes: dict[str, int] = defaultdict(int)
    convs_per_qp: dict[str, set[int]] = defaultdict(set)
    for m, cc in rows:
        meta = m.meta if isinstance(m.meta, dict) else {}
        qp_lid = evolution._extract_lid_digits(meta.get("quoted_participant"))
        if not qp_lid:
            continue
        convs_per_qp[qp_lid].add(m.conversation_id)
        cur_lid = evolution._extract_lid_digits(meta.get("remote_jid") or cc.phone)
        if m.direction == "in" and cur_lid and qp_lid != cur_lid:
            votes[qp_lid] += 5
        if m.context_provider_id and "out" in dir_by_pid.get(m.context_provider_id, ()):
            votes[qp_lid] += 3

    if not votes:
        # Fallback: a quoted_participant appearing across >= 3 distinct conversations is the line owner's own LID
        multi = [(len(cids), lid) for lid, cids in convs_per_qp.items() if len(cids) >= 3]
        if multi:
            multi.sort(reverse=True)
            return multi[0][1]
        return ""
    return max(votes.items(), key=lambda kv: kv[1])[0]


def _discover_mappings_for_line(
    line: WhatsAppPhoneNumber,
    *,
    self_lid: str,
    use_evolution_api: bool = True,
) -> dict[str, tuple[str, str]]:
    """Return `{lid_digits: (canonical_phone, source)}` discovered strictly from deterministic ID links."""
    self_phone = evolution._line_self_phone(line)
    candidates: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    def _add(lid_raw: str, phone_raw: str, src: str) -> None:
        ld = evolution._extract_lid_digits(lid_raw) or evolution.sanitize_phone(str(lid_raw or "").split("@", 1)[0].split(":", 1)[0])
        pn = evolution._extract_pn_phone(phone_raw)
        if len(ld) < 7 or not pn:
            return
        if self_lid and ld == self_lid:
            return
        if self_phone and pn == self_phone:
            return
        candidates[ld][pn].add(src)

    # Source 1: Existing DB mappings
    for row in WhatsAppLidMapping.query.filter_by(line_id=line.id).all():
        _add(row.lid, row.phone, f"existing:{row.source or 'db'}")

    # Load all messages & contacts on this line once
    msg_rows = (
        db.session.query(Message, Conversation, ClientContact)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(ClientContact, ClientContact.id == Conversation.contact_id)
        .filter(Conversation.number_id == line.id)
        .all()
    )
    by_pid: dict[str, list[tuple[Message, Conversation, ClientContact]]] = defaultdict(list)
    for m, conv, cc in msg_rows:
        if m.provider_message_id:
            by_pid[m.provider_message_id].append((m, conv, cc))

    # Source 2: Exact provider_message_id shared between a lid: conv and a phone conv
    for pid, entries in by_pid.items():
        lids: set[str] = set()
        phones: set[str] = set()
        for m, _, cc in entries:
            c_lid = evolution._extract_lid_digits(cc.phone)
            if c_lid:
                lids.add(c_lid)
            elif clients_service.is_known_phone(cc.phone):
                phones.add(cc.phone)
            meta = m.meta if isinstance(m.meta, dict) else {}
            m_lid = evolution._extract_lid_digits(meta.get("remote_jid") or meta.get("lid_jid"))
            if m_lid:
                lids.add(m_lid)
            m_pn = evolution._extract_pn_phone(meta.get("remote_jid"))
            if m_pn:
                phones.add(m_pn)
        if len(lids) == 1 and len(phones) == 1:
            _add(next(iter(lids)), next(iter(phones)), "shared_message_id")

    # Source 3: Quoted stanzaId cross-links & safe quoted_participant on PN conversations
    for m, conv, cc in msg_rows:
        meta = m.meta if isinstance(m.meta, dict) else {}
        qp_lid = evolution._extract_lid_digits(meta.get("quoted_participant"))
        cur_lid = evolution._extract_lid_digits(cc.phone) or evolution._extract_lid_digits(meta.get("remote_jid"))
        cur_pn = cc.phone if clients_service.is_known_phone(cc.phone) else ""

        if m.context_provider_id and m.context_provider_id in by_pid:
            for tm, tconv, tcc in by_pid[m.context_provider_id]:
                if tm.direction == "in" and qp_lid and cur_pn and qp_lid != self_lid:
                    _add(qp_lid, cur_pn, "quoted_context")
                t_lid = evolution._extract_lid_digits(tcc.phone)
                if t_lid and cur_pn:
                    _add(t_lid, cur_pn, "quoted_stanza")
                elif clients_service.is_known_phone(tcc.phone) and cur_lid:
                    _add(cur_lid, tcc.phone, "quoted_stanza")
        elif m.direction == "out" and cur_pn and qp_lid and self_lid and qp_lid != self_lid:
            _add(qp_lid, cur_pn, "quoted_context")

    # Source 4: Historical evolution_webhook_events for this line
    ev_jids_by_mid: dict[str, set[str]] = defaultdict(set)
    ev_rows = (
        EvolutionWebhookEvent.query.filter(
            EvolutionWebhookEvent.line_id == line.id,
            EvolutionWebhookEvent.event_type.in_(
                ("MESSAGES_UPSERT", "SEND_MESSAGE", "MESSAGES_SET", "MESSAGES_UPDATE", "CONTACTS_UPSERT", "CONTACTS_UPDATE", "CHATS_UPSERT", "CHATS_UPDATE")
            ),
        )
        .order_by(EvolutionWebhookEvent.id.asc())
        .all()
    )
    for ev in ev_rows:
        payload = ev.payload if isinstance(ev.payload, dict) else {}
        data = payload.get("data")
        et = ev.event_type

        if et in ("CONTACTS_UPSERT", "CONTACTS_UPDATE", "CHATS_UPSERT", "CHATS_UPDATE"):
            items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
            for it in items:
                if not isinstance(it, dict):
                    continue
                lm = it.get("lastMessage") if isinstance(it.get("lastMessage"), dict) else None
                lm_key = lm.get("key") if isinstance(lm, dict) and isinstance(lm.get("key"), dict) else None
                ld, pn = evolution._extract_jid_pair_from_payload("", it, lm, lm_key)
                if ld and pn:
                    _add(ld, pn, "webhook_contact_payload")
            continue

        if et == "MESSAGES_UPDATE":
            items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
            for upd in items:
                if not isinstance(upd, dict):
                    continue
                k = upd.get("key") if isinstance(upd.get("key"), dict) else {}
                mid = str(k.get("id") or upd.get("keyId") or upd.get("id") or "").strip()
                rj = str(k.get("remoteJid") or upd.get("remoteJid") or "").strip()
                if mid and rj and not rj.endswith(("@g.us", "@newsletter", "@broadcast")):
                    ev_jids_by_mid[mid].add(rj)
                    if mid in by_pid:
                        upd_lid = evolution._extract_lid_digits(rj)
                        upd_pn = evolution._extract_pn_phone(rj)
                        for _, _, cc in by_pid[mid]:
                            if upd_lid and clients_service.is_known_phone(cc.phone):
                                _add(upd_lid, cc.phone, "webhook_message_update")
                            elif upd_pn and cc.is_lid_scoped:
                                _add(cc.phone, upd_pn, "webhook_message_update")
            continue

        # MESSAGES_UPSERT / SEND_MESSAGE / MESSAGES_SET
        if et == "MESSAGES_SET":
            if isinstance(data, list):
                recs = data
            elif isinstance(data, dict) and isinstance(data.get("messages"), list):
                recs = data["messages"]
            else:
                recs = []
        else:
            recs = data if isinstance(data, list) else [data] if isinstance(data, dict) else []

        for rec in recs:
            if not isinstance(rec, dict):
                continue
            k = rec.get("key") if isinstance(rec.get("key"), dict) else {}
            mid = str(k.get("id") or rec.get("id") or "").strip()
            rj = str(k.get("remoteJid") or rec.get("remoteJid") or "").strip()
            if not rj or rj.endswith(("@g.us", "@newsletter", "@broadcast")):
                continue
            ld, pn = evolution._extract_jid_pair_from_payload(rj, k, rec)
            if ld and pn:
                _add(ld, pn, "webhook_alt_jid")
            if mid:
                ev_jids_by_mid[mid].add(rj)

    for mid, rjs in ev_jids_by_mid.items():
        if len(rjs) < 2 and mid not in by_pid:
            continue
        lids = {ld for rj in rjs if (ld := evolution._extract_lid_digits(rj))}
        phones = {pn for rj in rjs if (pn := evolution._extract_pn_phone(rj))}
        for _, _, cc in by_pid.get(mid, ()):
            c_lid = evolution._extract_lid_digits(cc.phone)
            if c_lid:
                lids.add(c_lid)
            elif clients_service.is_known_phone(cc.phone):
                phones.add(cc.phone)
        if len(lids) == 1 and len(phones) == 1:
            _add(next(iter(lids)), next(iter(phones)), "webhook_shared_msg_id")

    # Source 5 (optional): Live Evolution /chat/findMessages for still-unmapped lid: chats on this line
    if use_evolution_api:
        inst = evolution.get_instance_name(line)
        if inst:
            unmapped_lids = [
                evolution._extract_lid_digits(cc.phone)
                for _, _, cc in msg_rows
                if cc.is_lid_scoped
            ]
            unmapped_lids = sorted({ld for ld in unmapped_lids if ld and ld not in candidates})
            for ld in unmapped_lids:
                try:
                    recs = evolution.find_messages(inst, f"{ld}@lid", page=1, offset=50)
                except Exception:
                    break  # Evolution unreachable; skip live probe cleanly
                for rec in recs:
                    if not isinstance(rec, dict):
                        continue
                    k = rec.get("key") if isinstance(rec.get("key"), dict) else {}
                    mid = str(k.get("id") or rec.get("id") or "").strip()
                    if mid and mid in by_pid:
                        for _, _, cc in by_pid[mid]:
                            if clients_service.is_known_phone(cc.phone):
                                _add(ld, cc.phone, "evolution_find_messages")

    # Only accept unambiguous 1-to-1 mappings (a single phone per LID)
    resolved: dict[str, tuple[str, str]] = {}
    for ld, phone_sources in sorted(candidates.items()):
        if len(phone_sources) == 1:
            pn, srcs = next(iter(phone_sources.items()))
            resolved[ld] = (pn, ",".join(sorted(srcs)))
        else:
            print(
                f"  [SKIP AMBIGUOUS] line={line.id} lid={ld} matched multiple phones: "
                f"{ {p: sorted(s) for p, s in phone_sources.items()} }"
            )
    return resolved


def run_merge(*, dry_run: bool = False, line_id: int | None = None, use_evolution_api: bool = True) -> int:
    app = create_app()
    with app.app_context():
        q = WhatsAppPhoneNumber.query.order_by(WhatsAppPhoneNumber.id.asc())
        if line_id is not None:
            q = q.filter_by(id=line_id)
        lines = q.all()
        if not lines:
            print("No WhatsApp lines found.")
            return 0

        mode_label = "DRY-RUN (no database changes will be committed)" if dry_run else "APPLY"
        print(f"=== LID -> Phone Reconciliation & Split Chat Merge [{mode_label}] ===")

        total_mappings = 0
        total_merged = 0
        total_renamed = 0

        for line in lines:
            has_convs = Conversation.query.filter_by(number_id=line.id).first() is not None
            if not has_convs:
                continue

            self_lid = _discover_self_lid(line)
            print(f"\nLine #{line.id} (display={line.display_number or '-'}, instance={evolution.get_instance_name(line) or '-'})")
            if self_lid:
                print(f"  Self LID detected: {self_lid}@lid")
                if not dry_run:
                    evolution.set_line_self_lid(line, self_lid)

            mappings = _discover_mappings_for_line(line, self_lid=self_lid, use_evolution_api=use_evolution_api)
            print(f"  Deterministic LID -> phone mappings found: {len(mappings)}")
            for ld, (pn, src) in mappings.items():
                total_mappings += 1
                losers = clients_service.find_lid_contacts_for_line(line, ld)
                if dry_run:
                    res = clients_service.merge_lid_contact_into_phone(line, ld, pn, dry_run=True)
                    action = res.get("action")
                    if action == "merge":
                        for p in res.get("plan") or []:
                            print(
                                f"    [WOULD MERGE] {ld}@lid -> {pn} ({src}): "
                                f"conv {p['loser_conv_id']} ({p['loser_phone']}, '{p['loser_name']}') "
                                f"-> conv {p['winner_conv_id']} ({p['winner_phone']}, '{p['winner_name']}') "
                                f"[move={p['messages_to_move']}, dup_drop={p['duplicates_to_drop']}]"
                            )
                            total_merged += 1
                    elif action == "rename":
                        print(
                            f"    [WOULD RENAME] {ld}@lid -> {pn} ({src}): "
                            f"contact #{res['contact_id']} ({res['from_phone']} -> {res['to_phone']}, "
                            f"convs={res['conversation_ids']}, msgs={res['messages_count']})"
                        )
                        total_renamed += 1
                    else:
                        print(f"    [WOULD SAVE MAPPING ONLY] {ld}@lid -> {pn} ({src}) (no split lid: contact)")
                else:
                    rec_res = evolution.record_lid_mapping(line, ld, pn, source=src[:32], auto_merge=True)
                    mres = rec_res.get("merge") or {}
                    action = mres.get("action")
                    if action == "merged":
                        for r in mres.get("results") or []:
                            print(
                                f"    [MERGED] {ld}@lid -> {pn} ({src}): "
                                f"contact #{r['loser_contact_id']} ({r['loser_phone']}) -> #{r['winner_contact_id']} ({r['winner_phone']}) "
                                f"conv_pairs={r['conv_pairs']} moved={r['messages_moved']} dup_dropped={r['duplicates_dropped']}"
                            )
                            total_merged += 1
                    elif action == "renamed":
                        print(
                            f"    [RENAMED] {ld}@lid -> {pn} ({src}): "
                            f"contact #{mres['contact_id']} ({mres['from_phone']} -> {mres['to_phone']})"
                        )
                        total_renamed += 1
                    else:
                        status = "saved" if rec_res.get("saved") else "existing"
                        print(f"    [MAPPING {status.upper()}] {ld}@lid -> {pn} ({src}) (no split lid: contact)")

            remaining_lids = (
                db.session.query(Conversation.id, ClientContact.phone, ClientContact.name)
                .join(ClientContact, ClientContact.id == Conversation.contact_id)
                .filter(Conversation.number_id == line.id, ClientContact.phone.like("lid:%"))
                .order_by(Conversation.id.asc())
                .all()
            )
            if remaining_lids:
                print(f"  Remaining lid: conversations on line #{line.id} ({len(remaining_lids)}):")
                for cid, cphone, cname in remaining_lids:
                    tag = " [planned]" if dry_run and evolution._extract_lid_digits(cphone) in mappings else ""
                    print(f"    conv #{cid}: {cphone} ({cname}){tag}")

        if dry_run:
            db.session.rollback()
            print(
                f"\nDry-run summary: {total_mappings} mapping(s), "
                f"{total_merged} conversation merge(s) planned, {total_renamed} in-place rename(s) planned. "
                f"No changes were committed."
            )
        else:
            db.session.commit()
            print(
                f"\nApplied summary: {total_mappings} mapping(s) ensured, "
                f"{total_merged} contact merge(s) completed, {total_renamed} in-place rename(s) completed."
            )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge split Evolution API LID vs phone conversations.")
    parser.add_argument("--dry-run", action="store_true", help="Preview discovered mappings and merges without writing to DB.")
    parser.add_argument("--line-id", type=int, default=None, help="Restrict reconciliation to a single WhatsAppPhoneNumber.id.")
    parser.add_argument(
        "--no-evolution-api",
        action="store_true",
        help="Do not query live Evolution API /chat/findMessages for remaining unmapped LID chats.",
    )
    args = parser.parse_args()
    return run_merge(dry_run=args.dry_run, line_id=args.line_id, use_evolution_api=not args.no_evolution_api)


if __name__ == "__main__":
    raise SystemExit(main())
