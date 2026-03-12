import os
from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required, current_user

from .extensions import db
from .models import Customer, Expense, Transaction
from .utils import ensure_csrf_token, validate_csrf, plan_required, get_active_company_id, ensure_default_company

bp = Blueprint("ai", __name__, url_prefix="/ai")

def _build_context():
    cust = Customer.query.filter_by(user_id=current_user.id).count()
    exp = Expense.query.filter_by(user_id=current_user.id).count()
    txs = Transaction.query.filter_by(user_id=current_user.id).count()

    last_customers = Customer.query.filter_by(user_id=current_user.id).order_by(Customer.created_at.desc()).limit(5).all()
    last_expenses = Expense.query.filter_by(user_id=current_user.id).order_by(Expense.created_at.desc()).limit(5).all()
    last_txs = Transaction.query.filter_by(user_id=current_user.id).order_by(Transaction.created_at.desc()).limit(8).all()

    lines = []
    lines.append(f"Firma: {current_user.company_name} | Branche: {current_user.business_type} | Plan: {current_user.plan}")
    lines.append(f"Counts: customers={cust}, expenses={exp}, transactions={txs}")

    lines.append("Letzte Kunden:")
    for c in last_customers:
        lines.append(f"- {c.name} ({c.email}) tags={c.tags}")

    lines.append("Letzte Ausgaben:")
    for e in last_expenses:
        lines.append(f"- {e.supplier_name} invoice={e.invoice_number} gross={e.gross_amount} paid={e.paid}")

    lines.append("Letzte Transaktionen:")
    for t in last_txs:
        lines.append(f"- {t.date} {t.amount} {t.description}")

    return "\n".join(lines)

@bp.get("/")
@login_required
@plan_required("premium")
def board():
    csrf_token = ensure_csrf_token()
    return render_template("ai.html", user=current_user, csrf_token=csrf_token)

@bp.post("/chat")
@login_required
@plan_required("premium")
def chat():
    validate_csrf()
    msg = (request.form.get("message") or "").strip()
    if not msg:
        return jsonify({"ok": False, "error": "Leere Nachricht"}), 400

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return jsonify({"ok": True, "answer": "OPENAI_API_KEY ist nicht gesetzt. Setze ihn in deiner .env für echte Antworten."})

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        context = _build_context()

        resp = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[
                {"role": "system", "content": "Du bist ein Unternehmens-Assistent für kleine Unternehmen. Antworte kurz, klar und praxisnah."},
                {"role": "system", "content": f"Kontext (Datenübersicht):\n{context}"},
                {"role": "user", "content": msg},
            ],
            temperature=0.3,
        )
        answer = resp.choices[0].message.content
        return jsonify({"ok": True, "answer": answer})
    except Exception as e:
        return jsonify({"ok": True, "answer": f"KI ist aktuell nicht verfügbar: {e}"})
