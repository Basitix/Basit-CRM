"""Stores an approval-mode suggestion the same way the AI pipeline does (Gemini is unreachable from the sandbox)."""
from app import create_app
from app.extensions import db
from app.models import AIProcessingRun, AIResponseDecision, CentralProperty, Conversation, Message

app = create_app()
with app.app_context():
    conv = Conversation.query.first()
    msg = Message.query.filter_by(direction="in").first()
    run = AIProcessingRun.query.filter_by(message_id=msg.id).first() or AIProcessingRun(message_id=msg.id)
    run.status = "done"
    db.session.add(run)
    db.session.flush()
    prop = CentralProperty.query.first()
    fields = {"transaction": "buy", "address": "Cairo", "property_type": "apartment", "price_min": None, "price_max": 4000000, "size_min": None,
              "size_max": None, "bedrooms_min": 3, "bathrooms_min": None, "name": None, "property_id": None, "features": [], "other": {}}
    db.session.add(AIResponseDecision(run_id=run.id, conversation_id=conv.id, decision="approval", reason="Waiting for your approval.",
                                      explanation="Customer wants a 3-bedroom apartment in Cairo within budget. Closest match by price.",
                                      classification="property_request", language="en", mode="approval",
                                      suggested_reply=f"Hello! We have {prop.title} ({prop.code}): 3 bedrooms, 3,500,000 EGP in Cairo.",
                                      property_codes=[prop.code], requirements={"fields": fields, "confidence": 0.95}, status="pending"))
    db.session.commit()
    print("seeded decision for conversation", conv.id)
