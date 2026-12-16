"""Idempotent fake-data seeder for Phases 1-5 (property assignments + assigned reach analytics).

Run:
    python3 scripts/seed_assignments_and_reach_demo.py

Safe to re-run: checks by title / idempotency_key / synthetic message_id so nothing duplicates.
"""
from __future__ import annotations

import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import assignments as asvc
from app import create_app, properties as props_svc, workflow
from app.extensions import db
from app.models import (
    AssignmentBatch,
    AssignmentPreset,
    BatchAgent,
    CentralProperty,
    ClientContact,
    ClientPropertyRecord,
    Inventory,
    InventoryEntry,
    PropertyAssignment,
    UserAccount,
    utcnow,
)

DEMO_PROPERTIES = [
    {
        "title": "شقة 3 غرف بإطلالة مفتوحة — التجمع الخامس",
        "city": "Cairo",
        "address": "القاهرة الجديدة، التجمع الخامس، الحي الخامس",
        "property_type": "apartment",
        "transaction": "sale",
        "price": 5650000,
        "area": 185,
        "bedrooms": 3,
        "bathrooms": 2,
        "floor": "3",
        "furnishing": "semi_furnished",
        "source": "Facebook",
    },
    {
        "title": "Sunlit 4BR Corner Villa — Sheikh Zayed",
        "city": "Giza",
        "address": "Sheikh Zayed, Westown Compound",
        "property_type": "villa",
        "transaction": "sale",
        "price": 15400000,
        "area": 360,
        "bedrooms": 4,
        "bathrooms": 4,
        "floor": "G+1",
        "furnishing": "unfurnished",
        "source": "Developer",
    },
    {
        "title": "دوبلكس مفروش بالكامل — حي الجامعة المنصورة",
        "city": "Dakahlia",
        "address": "المنصورة، حي الجامعة، شارع جيهان",
        "property_type": "duplex",
        "transaction": "sale",
        "price": 6900000,
        "area": 240,
        "bedrooms": 3,
        "bathrooms": 3,
        "floor": "2",
        "furnishing": "furnished",
        "source": "Facebook",
    },
    {
        "title": "Modern 2BR Garden Apartment — Maadi Degla",
        "city": "Cairo",
        "address": "Maadi, Degla, Road 216",
        "property_type": "apartment",
        "transaction": "rent",
        "price": 46000,
        "area": 165,
        "bedrooms": 2,
        "bathrooms": 2,
        "floor": "G",
        "furnishing": "furnished",
        "source": "Direct",
    },
    {
        "title": "فيلا مستقلة بحمام سباحة — الساحل الشمالي",
        "city": "Matrouh",
        "address": "الساحل الشمالي، سيدي عبد الرحمن، الكيلو 129",
        "property_type": "villa",
        "transaction": "sale",
        "price": 22500000,
        "area": 410,
        "bedrooms": 5,
        "bathrooms": 5,
        "floor": "G+1",
        "furnishing": "furnished",
        "source": "Facebook",
    },
    {
        "title": "مكتب إداري متشطب — مدينة نصر عباس العقاد",
        "city": "Cairo",
        "address": "مدينة نصر، شارع عباس العقاد",
        "property_type": "office",
        "transaction": "sale",
        "price": 4200000,
        "area": 120,
        "bedrooms": 0,
        "bathrooms": 2,
        "floor": "6",
        "furnishing": "semi_furnished",
        "source": "Direct",
    },
    {
        "title": "Penthouse with Roof Terrace — New Cairo",
        "city": "Cairo",
        "address": "New Cairo, Mivida Compound",
        "property_type": "penthouse",
        "transaction": "sale",
        "price": 11900000,
        "area": 275,
        "bedrooms": 3,
        "bathrooms": 3,
        "floor": "5",
        "furnishing": "semi_furnished",
        "source": "Facebook",
    },
    {
        "title": "شقة استلام فوري — طلخا المنصورة",
        "city": "Dakahlia",
        "address": "طلخا، شارع صلاح سالم، المنصورة",
        "property_type": "apartment",
        "transaction": "sale",
        "price": 3450000,
        "area": 150,
        "bedrooms": 3,
        "bathrooms": 2,
        "floor": "4",
        "furnishing": "unfurnished",
        "source": "Facebook",
    },
]


def _ensure_properties(owner: UserAccount, inv: Inventory | None) -> list[CentralProperty]:
    props: list[CentralProperty] = []
    now = utcnow()
    for idx, spec in enumerate(DEMO_PROPERTIES):
        existing = CentralProperty.query.filter_by(title=spec["title"]).first()
        if existing is not None:
            props.append(existing)
            continue
        code = props_svc.new_central_code(owner)
        p = CentralProperty(
            code=code,
            status="published",
            is_incomplete=False,
            source=spec["source"],
            title=spec["title"],
            address=spec["address"],
            city=spec["city"],
            property_type=spec["property_type"],
            transaction=spec["transaction"],
            price=spec["price"],
            currency="EGP",
            bedrooms=spec["bedrooms"],
            bathrooms=spec["bathrooms"],
            area=spec["area"],
            area_unit="m2",
            floor=spec["floor"],
            furnishing=spec["furnishing"],
            availability="available",
            description=f"{spec['title']} — {spec['address']}.",
            ad=f"{spec['title']}\n{spec['address']}\nPrice: {spec['price']:,} EGP | Ref: {code}",
            created_by_code=owner.account_code,
            published_at=now - timedelta(days=25 - idx),
        )
        db.session.add(p)
        db.session.flush()
        props.append(p)

        # Link first 4 demo properties into the first sub-inventory so branch inventory shows Assigned column too
        if inv is not None and idx < 4:
            e_code = props_svc.new_entry_code(owner, inv, p)
            db.session.add(InventoryEntry(
                code=e_code,
                inventory_id=inv.id,
                account_id=owner.id,
                central_property_id=p.id,
                status="active",
            ))
            db.session.flush()
    db.session.commit()
    return props


def _ensure_batch(
    *,
    idem_key: str,
    name: str,
    preset: AssignmentPreset | None,
    starts_at,
    ends_at,
    status: str,
    owner: UserAccount,
    agents: list[UserAccount],
    props: list[CentralProperty],
) -> AssignmentBatch:
    existing = AssignmentBatch.query.filter_by(idempotency_key=idem_key).first()
    if existing is not None:
        return existing

    batch = AssignmentBatch(
        name=name,
        preset_id=preset.id if preset else None,
        starts_at=starts_at,
        ends_at=ends_at,
        status=status,
        created_by=owner.id,
        idempotency_key=idem_key,
    )
    db.session.add(batch)
    db.session.flush()

    for ag in agents:
        db.session.add(BatchAgent(batch_id=batch.id, agent_id=ag.id))
        for p in props:
            db.session.add(PropertyAssignment(
                batch_id=batch.id,
                agent_id=ag.id,
                property_id=p.id,
                starts_at=starts_at,
                ends_at=ends_at,
                status=status,
                notified_expired_at=ends_at if status == "expired" else None,
            ))
    db.session.flush()

    # Emit one sample notification so the notification bell displays assignment events too
    if status == "active":
        for ag in agents:
            workflow.emit(
                [ag],
                "assignment_created",
                f"Assigned {len(props)} properties to you ({name})",
                link="#workspace",
                meta={"batch_id": batch.id, "batch_name": name, "agent_id": ag.id, "property_count": len(props)},
                allow_self=True,
            )
    elif status == "expired":
        for ag in agents:
            workflow.emit(
                [ag],
                "assignment_expired",
                f"Property assignment expired ({name}, {len(props)} properties)",
                link="#workspace",
                meta={"batch_id": batch.id, "batch_name": name, "agent_id": ag.id, "property_count": len(props)},
                allow_self=True,
            )

    db.session.commit()
    return batch


def seed() -> dict:
    app = create_app()
    with app.app_context():
        asvc.ensure_default_presets()
        owner = UserAccount.query.filter_by(role="owner", status="active").order_by(UserAccount.id.asc()).first()
        agents = (
            UserAccount.query.filter_by(role="agent", status="active")
            .order_by(UserAccount.id.asc())
            .all()
        )
        if not owner or not agents:
            raise RuntimeError("Need at least one active owner and one active agent in DB.")

        a1 = agents[0]  # e.g. Omar Hassan (A003)
        a2 = agents[1] if len(agents) > 1 else agents[0]  # e.g. Sara Mansour (A004)
        inv = Inventory.query.order_by(Inventory.id.asc()).first()

        props = _ensure_properties(owner, inv)
        presets = {p.label: p for p in AssignmentPreset.query.all()}
        now = utcnow()

        # 4 varied batches (active, multi-agent, expired historical, until_next)
        b_new_cairo = _ensure_batch(
            idem_key="demo-phase5-new-cairo",
            name="حملة التجمع الخامس",
            preset=presets.get("Week"),
            starts_at=now - timedelta(days=6, hours=3),
            ends_at=now + timedelta(days=1, hours=6),
            status="active",
            owner=owner,
            agents=[a1, a2],
            props=[props[0], props[3], props[6]],
        )
        b_zayed = _ensure_batch(
            idem_key="demo-phase5-zayed-villas",
            name="Sheikh Zayed Villas",
            preset=presets.get("Month"),
            starts_at=now - timedelta(days=18, hours=2),
            ends_at=now + timedelta(days=12),
            status="active",
            owner=owner,
            agents=[a1],
            props=[props[1], props[4], props[6]],  # props[6] overlaps with b_new_cairo for a1!
        )
        b_mansoura = _ensure_batch(
            idem_key="demo-phase5-mansoura-expired",
            name="عروض المنصورة",
            preset=presets.get("Week"),
            starts_at=now - timedelta(days=16, hours=4),
            ends_at=now - timedelta(days=9),
            status="expired",
            owner=owner,
            agents=[a2],
            props=[props[2], props[7]],
        )
        b_vip = _ensure_batch(
            idem_key="demo-phase5-vip-open",
            name="VIP Priority Listings",
            preset=presets.get("Until next assignment"),
            starts_at=now - timedelta(days=10, hours=1),
            ends_at=None,
            status="active",
            owner=owner,
            agents=[a2],
            props=[props[4], props[5]],
        )

        # Pick existing clients (with real Arabic/English names & phones)
        clients = ClientContact.query.order_by(ClientContact.id.asc()).all()
        if len(clients) < 10:
            raise RuntimeError("Expected at least 10 clients in DB.")

        # Build realistic daily reach activity across the last 18 days.
        # Format: (days_ago, hour_offset, batch, agent, prop_idx, client_indices)
        schedule = [
            # Sheikh Zayed Villas (a1, days 17..0)
            (17, 10, b_zayed, a1, 1, [0, 1]),
            (16, 12, b_zayed, a1, 1, [2]),
            (15, 11, b_zayed, a1, 4, [0, 3, 4]),
            (14, 15, b_zayed, a1, 6, [5, 6]),
            (13, 14, b_zayed, a1, 1, [7, 8, 8]),  # repeat inquiry same client -> inquiries > unique_clients
            (12, 16, b_zayed, a1, 4, [9]),
            (10, 11, b_zayed, a1, 1, [10, 11, 12]),
            (9, 13, b_zayed, a1, 4, [2, 13]),
            (8, 17, b_zayed, a1, 6, [14, 15, 15]),
            (6, 11, b_zayed, a1, 1, [3, 16]),
            (5, 14, b_zayed, a1, 4, [17, 18, 19]),
            (4, 12, b_zayed, a1, 1, [4, 20]),
            (3, 16, b_zayed, a1, 4, [5, 21, 22]),
            (2, 11, b_zayed, a1, 1, [6, 23]),
            (1, 15, b_zayed, a1, 4, [7, 8, 24, 24]),
            (0, 0, b_zayed, a1, 1, [9, 10]),

            # عروض المنصورة (a2, expired window: days 15..10)
            (15, 10, b_mansoura, a2, 2, [1, 2, 11]),
            (14, 13, b_mansoura, a2, 7, [12, 13]),
            (13, 11, b_mansoura, a2, 2, [14, 15, 16, 16]),
            (12, 15, b_mansoura, a2, 7, [3, 17]),
            (11, 12, b_mansoura, a2, 2, [18, 19, 20]),
            (10, 16, b_mansoura, a2, 7, [4, 21]),

            # VIP Priority Listings (a2, until_next: days 9..0)
            (9, 11, b_vip, a2, 4, [5, 22]),
            (8, 14, b_vip, a2, 5, [6, 23, 24]),
            (7, 12, b_vip, a2, 4, [7, 25]),
            (5, 16, b_vip, a2, 5, [8, 9, 9]),
            (4, 11, b_vip, a2, 4, [10, 11, 26]),
            (2, 15, b_vip, a2, 5, [12, 13]),
            (1, 12, b_vip, a2, 4, [14, 15, 16]),
            (0, 0, b_vip, a2, 5, [17, 18]),

            # حملة التجمع الخامس (a1 & a2, active recent week: days 5..0)
            (5, 10, b_new_cairo, a1, 0, [0, 2, 12]),
            (5, 13, b_new_cairo, a2, 3, [13, 14]),
            (4, 11, b_new_cairo, a1, 6, [15, 16, 16]),
            (4, 15, b_new_cairo, a2, 0, [17, 18]),
            (3, 10, b_new_cairo, a1, 0, [1, 19, 20, 21]),
            (3, 14, b_new_cairo, a2, 3, [22, 23]),
            (2, 12, b_new_cairo, a1, 6, [3, 24, 25]),
            (2, 16, b_new_cairo, a2, 0, [4, 26, 26]),
            (1, 11, b_new_cairo, a1, 0, [5, 6, 18, 19]),
            (1, 14, b_new_cairo, a2, 3, [20, 21]),
            (0, 0, b_new_cairo, a1, 0, [7, 11, 22]),
            (0, 0, b_new_cairo, a2, 6, [8, 23]),
        ]

        created_assigned = 0
        created_unassigned = 0
        # Use negative synthetic message_ids (-500001, -500002, ...) so they never collide with real messages.id
        synth_msg_id = -500000

        for days_ago, hr_off, batch, agent, prop_idx, c_idxs in schedule:
            prop = props[prop_idx]
            for seq_i, ci in enumerate(c_idxs):
                synth_msg_id -= 1
                client = clients[ci % len(clients)]
                occ = now - timedelta(days=days_ago, hours=hr_off, minutes=seq_i * 7)
                # Clamp to now so no timestamp is in the future
                if occ > now - timedelta(minutes=2):
                    occ = now - timedelta(minutes=2 + seq_i * 3)
                exists = ClientPropertyRecord.query.filter_by(
                    client_id=client.id, property_id=prop.id, agent_id=agent.id, message_id=synth_msg_id,
                ).first()
                if exists is not None:
                    if days_ago == 0 and exists.occurred_at < now - timedelta(minutes=45):
                        exists.occurred_at = occ
                    continue
                db.session.add(ClientPropertyRecord(
                    client_id=client.id,
                    property_id=prop.id,
                    agent_id=agent.id,
                    message_id=synth_msg_id,
                    channel="whatsapp",
                    occurred_at=occ,
                    batch_id=batch.id,
                    was_assigned=True,
                    client_name_snapshot=(client.label or f"Client #{client.id}")[:160],
                    property_code_snapshot=prop.code[:64],
                    property_title_snapshot=prop.title[:200],
                    batch_name_snapshot=batch.name[:120],
                    backfilled=False,
                ))
                created_assigned += 1

        # Add 6 unassigned records (was_assigned=False) to demonstrate they are saved but excluded from the reach chart
        for u_idx in range(6):
            synth_msg_id -= 1
            client = clients[(u_idx * 3) % len(clients)]
            prop = props[2]  # Not assigned to a1
            occ = now - timedelta(days=u_idx + 1, hours=9)
            exists = ClientPropertyRecord.query.filter_by(
                client_id=client.id, property_id=prop.id, agent_id=a1.id, message_id=synth_msg_id,
            ).first()
            if exists is not None:
                continue
            db.session.add(ClientPropertyRecord(
                client_id=client.id,
                property_id=prop.id,
                agent_id=a1.id,
                message_id=synth_msg_id,
                channel="whatsapp",
                occurred_at=occ,
                batch_id=None,
                was_assigned=False,
                client_name_snapshot=(client.label or f"Client #{client.id}")[:160],
                property_code_snapshot=prop.code[:64],
                property_title_snapshot=prop.title[:200],
                batch_name_snapshot="",
                backfilled=False,
            ))
            created_unassigned += 1

        db.session.commit()
        return {
            "properties_total": CentralProperty.query.filter(CentralProperty.status != "deleted").count(),
            "batches_total": AssignmentBatch.query.count(),
            "assignments_total": PropertyAssignment.query.count(),
            "reach_created_assigned": created_assigned,
            "reach_created_unassigned": created_unassigned,
            "reach_total": ClientPropertyRecord.query.count(),
        }


if __name__ == "__main__":
    summary = seed()
    print("Seeded successfully:", summary)
