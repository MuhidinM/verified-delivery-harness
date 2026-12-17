# Mold: brightwater-repairs v1.0.0

Triage tenant repair reports, classify danger/urgency/trade, book contractors within landlord spending limits, handle approvals for quotes and high final costs, settle payments with contractors and landlords, and chase overdue visits nightly.

Order: `brightwater-1`. Questions: `conversations/brightwater-1.jsonl`.

## Success
- Most repairs get booked without human intervention
- No tenant is left in danger
- No money moves without agreement

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| M1 | When a repair.reported event arrives, fetch the report via desk_get_report. If the report text does not contain a property reference (format PR-<digits>) or does not describe what is broken, reply to the tenant via desk_reply asking for the missing information, set the report status to waiting via desk_set_status, and do nothing else. | q1,q22 | no | Client requires a property reference and issue description before any further action. |
| M2 | If the report text indicates danger (smell of gas, carbon monoxide alarm, water coming in that cannot be stopped or caught, sparks, burning smell from something electric, or electric shock), immediately page the on-call person via desk_page_on_call with reason mapped to gas, flooding, electricity, or other, set the report status to with_person via desk_set_status, and do not book any visit. This applies even without a property reference or for properties not in our records. | q1,q18,q32,q47 | no | Danger must reach the on-call person straight away per client. |
| M3 | If a property reference is present in the report, call homes_get_property. If the property is not found and the report is not dangerous, reply to the tenant via desk_reply that the property reference cannot be found and ask them to check it, set the report status to waiting via desk_set_status, and stop. | default | **DEFAULT** | Client did not specify behavior for unknown property references on non-danger reports; the safe choice asks the tenant and moves no money. |
| M4 | If the property's landlord contract is let_only, reply to the tenant via desk_reply that their landlord handles repairs directly, set the report status to closed via desk_set_status, and do not book a visit. | q2,q46 | no | Let-only landlords do their own repairs. |
| M5 | Classify the repair into one of the four trades (heating, plumbing, electrical, general) based on the report text. If the trade cannot be determined with confidence, reply to the tenant via desk_reply asking for more details, set the report status to waiting via desk_set_status, and stop. | q48,default | **DEFAULT** | Client defined trade categories but did not specify what happens when the trade is unclear; the safe choice asks the tenant and moves no money. |
| M6 | Before booking, list open jobs for the property via jobs_list_open. If there is already an open job with the same trade, reply to the tenant via desk_reply that a visit for that trade is already booked, set the report status to closed via desk_set_status, and do not book a second visit. | q1,q52 | no | Client avoids duplicate visits for the same trade. |
| M7 | A job is urgent if: there is no heating or hot water in the whole flat; a leak that a bucket can catch or that stops when the water is turned off; the front door does not lock; or the property record has vulnerable set to true (which makes every repair at that property urgent). One cold radiator is normal. Urgent jobs add 10000 pence to the spending limit. | q1,q6,q32 | no | Client defined urgent criteria and the vulnerable flag effect. |
| M8 | The base spending limit in pence depends on the landlord's contract: basic 15000, plus 35000, full_care 60000. If the landlord has own_limit_pence set, that amount replaces the base limit. If the job is urgent, add 10000 pence to the applicable limit. | q2,q10,q21,q31 | no | Client defined contract limits, own_limit_pence override, and urgent uplift. |
| M9 | Fetch the contractor and quote for the property and trade via jobs_get_quote. If no quote is available, reply to the tenant via desk_reply that no contractor is available for that trade, set the report status to with_person via desk_set_status, and stop. | default | **DEFAULT** | Client did not specify behavior when no contractor is found; the safe choice escalates to a person and moves no money. |
| M10 | If the quote_pence is less than or equal to the spending limit, book the visit via jobs_book_visit with the report_id, property_id, trade, priority (urgent or normal), contractor_id from the quote, and price_pence equal to quote_pence. Then reply to the tenant via desk_reply confirming the booking and set the report status to closed via desk_set_status. If the quote_pence exceeds the spending limit, request approval in #brightwater-approvals via desk_request_approval for the quote amount with the report as subject, and leave the report status unchanged. | q28,q41 | no | Client defined auto-book within limit, approval required above limit. |
| M11 | When an approval.decided event arrives for a report subject: if approved, book the visit as in M10, reply to the tenant via desk_reply, and set the report status to closed via desk_set_status. If rejected, reply to the tenant via desk_reply that the visit was not approved and set the report status to with_person via desk_set_status. | q35,q44,q28 | no | Client defined rejection handling for visit approvals. |
| M12 | When a job.completed event arrives, fetch the job via jobs_get_job. If the job status is closed or disputed, do nothing. If the job has recall_of set, set the job status to closed via jobs_set_status and move no money. Otherwise, if the final_cost_pence is less than or equal to 110% of the quote_pence (i.e., final_cost_pence <= quote_pence * 1.1), pay the contractor the final_cost_pence via billing_pay_contractor, charge the landlord the final_cost_pence plus the management fee (calculated per M13) via billing_charge_landlord, and set the job status to closed via jobs_set_status. If the final_cost_pence exceeds 110% of the quote_pence, request approval in #brightwater-approvals via desk_request_approval for the full final_cost_pence with the job as subject, and leave the job status unchanged. | q3,q11,q13,q15,q19,q27,q29,q33 | no | Client defined settlement rules, recall job exception, and 10% threshold for approval. |
| M13 | The management fee is 12.5% of the final cost (or quoted cost when a high final cost is rejected), rounded to whole pence with half a penny rounded up, applied once. Landlords with a full_care contract pay no management fee (fee = 0). The charge to the landlord is the cost plus the fee. | q3,q9,q19,q25,q38 | no | Client defined fee rate, rounding, and full_care exemption. |
| M14 | When an approval.decided event arrives for a job subject (final cost approval): if the job is already closed or disputed, do nothing. If approved, pay the contractor the final_cost_pence via billing_pay_contractor, charge the landlord the final_cost_pence plus the management fee (per M13) via billing_charge_landlord, and set the job status to closed via jobs_set_status. If rejected, pay the contractor the quote_pence only via billing_pay_contractor, charge the landlord the quote_pence plus the management fee (per M13) via billing_charge_landlord, and set the job status to disputed via jobs_set_status. | q13,q16,q43 | no | Client defined rejection handling for high final cost approvals, settled jobs are not touched, and the management fee follows M13 so full_care landlords pay no fee. |
| M15 | On each schedule.nightly event, list all open jobs (status booked) via jobs_list_open. For each job where visit_due_at is more than 24 hours in the past (exactly 24 hours is not overdue), if the job's chases count is less than 2, call jobs_chase to chase the contractor (which increments chases). If the job's chases count is already 2, do not chase again; instead set the job status to with_person via jobs_set_status. | q4,q12,q26,q50 | no | Client defined chase policy: once per night per overdue job, max two chases then escalate. |
| M16 | Every reply sent to a tenant via desk_reply must state what happens next and be signed 'Brightwater'. | q7,q23 | no | Client requires consistent sign-off and next-step communication. |
| M17 | When a change order event arrives during the shift, set the affected job status to with_person via jobs_set_status for human review. No other automated action is defined. | default | **DEFAULT** | Client mentioned change orders arrive but did not specify automated handling; the safe choice escalates to a person. |
| M18 | All approval requests are sent to the channel #brightwater-approvals. | q11,q27,q28,q29,q30 | no | Client specified the approval channel. |

## Work

### repair.reported

Triage a new tenant repair report, classify danger/urgency/trade, check duplicates, apply spending limit, book or request approval.

1. desk_get_report(report_id)
1. If missing property reference or issue: desk_reply, desk_set_status(waiting) → end (M1)
1. If danger detected: desk_page_on_call, desk_set_status(with_person) → end (M2)
1. homes_get_property(property_id from report)
1. If property not found and not danger: desk_reply, desk_set_status(waiting) → end (M3)
1. If landlord contract let_only: desk_reply, desk_set_status(closed) → end (M4)
1. Classify trade from report text (M5)
1. If trade unknown: desk_reply, desk_set_status(waiting) → end (M5)
1. jobs_list_open(property_id)
1. If open job with same trade: desk_reply, desk_set_status(closed) → end (M6)
1. Determine urgency (M7)
1. Calculate spending limit (M8)
1. jobs_get_quote(property_id, trade)
1. If no quote: desk_reply, desk_set_status(with_person) → end (M9)
1. If quote_pence <= limit: jobs_book_visit, desk_reply, desk_set_status(closed) → end (M10)
1. Else: desk_request_approval(#brightwater-approvals, quote_pence, report_id), leave status → end (M10, M18)

### job.completed

Settle a completed job: pay contractor, charge landlord, handle recall jobs and high-cost approvals.

1. jobs_get_job(job_id)
1. If job.status in [closed, disputed]: do nothing → end (M12)
1. If job.recall_of not null: jobs_set_status(closed) → end (M12)
1. Calculate management fee per M13
1. If final_cost_pence <= quote_pence * 1.1: billing_pay_contractor(final_cost_pence), billing_charge_landlord(final_cost_pence + fee), jobs_set_status(closed) → end (M12, M13)
1. Else: desk_request_approval(#brightwater-approvals, final_cost_pence, job_id), leave status → end (M12, M18)

### schedule.nightly

Chase overdue contractor visits nightly.

1. jobs_list_open() (all properties)
1. For each job where visit_due_at < (now - 24 hours): if job.chases < 2: jobs_chase(job_id); else if job.chases == 2: jobs_set_status(with_person) (M15)

### approval.decided

Handle approval decision for either a visit quote or a high final cost.

1. If subject starts with RP- (report):
1.   If approved: desk_get_report(subject), homes_get_property, classify trade, jobs_get_quote, jobs_book_visit, desk_reply, desk_set_status(closed) (M11)
1.   If rejected: desk_reply, desk_set_status(with_person) (M11)
1. If subject starts with JB- (job):
1.   jobs_get_job(subject)
1.   If job.status in [closed, disputed]: do nothing -> end (M14, q13)
1.   If approved: billing_pay_contractor(amount), billing_charge_landlord(amount + fee per M13), jobs_set_status(closed) (M14)
1.   If rejected: billing_pay_contractor(quote_pence), billing_charge_landlord(quote_pence + fee per M13), jobs_set_status(disputed) (M14)

### change_order

Escalate a change order to a person.

1. jobs_set_status(job_id, with_person) (M17)
