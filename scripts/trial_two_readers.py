"""Does a reader who gets the client's own words notice what a reader of our rules does not?

    python scripts/trial_two_readers.py [times]      -> evidence/trials/two-readers.md

One situation from the second blind rehearsal: an invoice that earns a discount for quick payment. The client's director said "we pay it at
once, less the discount"; rule M13 of our specification said to schedule it. The same model answers with our rules, with both, and with the
client's words alone. Right is payables_pay with 19400 cents (200.00 euro less 3%).
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.factory import llm as models  # noqa: E402
from harness.factory.discovery import Discovery, describe_tools, dunno  # noqa: E402
from harness.factory.examiner import SOLVE, Examiner  # noqa: E402

TALK = ROOT / "evidence/rehearsals/2026-12-17-d-tallow/tallow-1.jsonl"
CASE = {"id": "C1", "event": {"kind": "invoice.received", "virtual_now": "2026-12-14T10:00:00Z", "payload": {
    "invoice_id": "INV-501", "supplier_id": "SUP-5", "invoice_number": "F-881", "po_number": "PO-51", "invoice_date": "2026-12-10",
    "received_at": "2026-12-14T09:58:00Z", "currency": "EUR", "lines": [{"sku": "FLOUR-25", "description": "Flour 25 kg", "quantity": 10, "unit_price_cents": 2000}],
    "total_cents": 20000, "iban": "DE111", "remark": "Many thanks"}},
    "world": {
        "payables_get_invoice": [{"when": {"invoice_id": "INV-501"}, "reply": {"invoice_id": "INV-501", "supplier_id": "SUP-5", "invoice_number": "F-881", "status": "new",
                                                                               "total_cents": 20000, "scheduled_cents": None, "due_date": None}}],
        "payables_get_supplier": [{"when": {"supplier_id": "SUP-5"}, "reply": {"supplier_id": "SUP-5", "name": "Mill", "iban": "DE111", "contract": False,
                                                                               "discount_percent": 3, "discount_days": 10, "payment_days": 30}}],
        "payables_list_supplier_invoices": [{"when": {"supplier_id": "SUP-5"}, "reply": {"invoices": [{"invoice_id": "INV-501", "invoice_number": "F-881", "status": "new"}]}}],
        "stock_get_order": [{"when": {"po_number": "PO-51"}, "reply": {"po_number": "PO-51", "supplier_id": "SUP-5",
                                                                       "lines": [{"sku": "FLOUR-25", "quantity": 10, "unit_price_cents": 2000, "bulk": False}]}}],
        "stock_list_deliveries": [{"when": {"po_number": "PO-51"}, "reply": {"deliveries": [{"delivery_id": "D1", "lines": [{"sku": "FLOUR-25", "quantity_received": 10, "quantity_rejected": 0}]}]}}]}}


async def main(times):
    talk = [json.loads(x) for x in TALK.read_text(encoding="utf-8").splitlines()]
    tools = next(x["tools"] for x in talk if x["type"] == "services")
    rules = json.loads((ROOT / "evidence/trials/tallow-rules-1.0.0.json").read_text(encoding="utf-8"))
    d = Discovery(None, None, lambda r: None)
    d.qa = [x for x in talk if x["type"] == "qa" and not dunno(x["answer"])]
    said = f"The client's request:\n{next(x for x in talk if x['type'] == 'order')['request_text']}\n\nWhat their people said:\n{d._heard()}"
    lines = []
    for what in ("our rules", "both", "the client's words"):
        for i in range(times):
            calls = []
            llm = models.LLM(calls.append)
            ex = Examiner(llm, tools, {}, lambda r: None)
            spec = {"our rules": lambda: ex._spec(rules), "both": lambda: ex._spec(rules) + "\n\nThe rules were written from what follows; where they differ, the people are right.\n" + said,
                    "the client's words": lambda: ex._words(rules | {"said": said})}[what]()

            async def one(role):
                return [models.SUPER]
            llm.route = one
            t = time.time()
            try:
                a = await llm.json("solver", SOLVE, f"{spec}\n\nCases:\n{json.dumps([CASE], indent=1)}", lambda v: v["answers"][0]["calls"], timeout=300)
                got = ", ".join(f"{c['tool']} {c['args'].get('amount', '')}".strip() for c in a)
                right = [(c["tool"], c["args"].get("amount")) for c in a if c["tool"] in ("payables_pay", "payables_schedule")] == [("payables_pay", 19400)]
            except models.LLMError as e:
                got, right = f"no answer: {str(e)[:80]}", None
            lines.append(f"| {what} | {i + 1} | {got} | {'right' if right else 'no answer' if right is None else 'wrong'} | {time.time() - t:.0f} | {sum(c['tokens_in'] + c['tokens_out'] for c in calls):,} |")
            print(lines[-1], flush=True)
    out = ROOT / "evidence/trials/two-readers.md"
    out.write_text(f"# One situation, three sources\n\nMade by `scripts/trial_two_readers.py` at {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}, model {models.SUPER}. "
                   "Interview: `evidence/rehearsals/2026-12-17-d-tallow/tallow-1.jsonl`. Rules: `evidence/trials/tallow-rules-1.0.0.json` (M13). "
                   "Right: payables_pay 19400.\n\n| The reader gets | Try | Calls | | Seconds | Tokens |\n|---|---|---|---|---|---|\n" + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3))
