# Mold: brightwater-repairs-desk v1.1.0

Software that reads tenant repair reports, classifies them by trade and urgency, pages the on-call person for dangers, books contractor visits within the landlord's spending limit or asks for approval, settles completed jobs with the contractor and landlord including a 12.5% management fee, and runs a nightly check for overdue visits.

Order: `brightwater-change-1`. Questions: `conversations/brightwater-change-1.jsonl`.

## Success
- Most repairs are booked without Brightwater staff
- Nobody is left in danger
- No money goes out that Brightwater did not agree to

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | When a tenant reports a repair, the software must read the report text and find the property reference and what is broken. | q1 | no | Grace Adeyemi needs a property reference she can find and what is broken. |
| R2 | If the property reference or what is broken is missing, the software must ask the tenant for it, set the report to waiting, and do nothing else. | q1 | no | Grace Adeyemi asks the tenant for missing information and sets the report to waiting. |
| R3 | Danger is a smell of gas, a carbon monoxide alarm, water coming in that the tenant cannot stop or catch, sparks, a burning smell from something electric, an electric shock, or a fire. | q15 | no | Grace Adeyemi defined what counts as dangerous, and the desk page on-call document shows fire as a reason. |
| R4 | If a report is dangerous, the software must page the on-call person at once, set the report to with_person, and book nothing, even if the tenant gives no property reference or the flat is one Brightwater does not repair. | q1 | no | Danger comes before every other rule and must reach the on-call person straight away. |
| R5 | If the property record says vulnerable is true, every repair there is urgent, even a small one. | q7 | no | Grace Adeyemi said every repair at a vulnerable property is urgent. |
| R6 | Urgent repairs are: no heating or no hot water in the whole flat, a leak that a bucket can catch or that stops when the water is turned off, and a front door that does not lock. | q1 | no | Grace Adeyemi listed the urgent repair types. |
| R7 | Everything else that is not dangerous is normal; one cold radiator is normal. | q1 | no | Grace Adeyemi said everything else is normal and one cold radiator is normal. |
| R8 | Boilers, radiators and hot water are the trade heating. | q1 | no | Grace Adeyemi defined the heating trade. |
| R9 | Taps, toilets, sinks, showers, pipes, drains and leaks are plumbing. | q1 | no | Grace Adeyemi defined the plumbing trade. |
| R10 | Sockets, switches, lights and the fuse box are electrical. | q1 | no | Grace Adeyemi defined the electrical trade. |
| R11 | Everything else is general: doors, windows, locks, cupboards, appliances. | q1 | no | Grace Adeyemi defined the general trade. |
| R12 | Before booking, the software must look at the open jobs of the property first. | q1 | no | Grace Adeyemi checks open jobs of the property first. |
| R13 | If there is already an open job for the same trade, the software must not book a second visit: it must tell the tenant it is booked and set the report to closed. | q1 | no | Grace Adeyemi does not book a second visit for the same trade. |
| R14 | A problem for another trade is a new visit. | q1 | no | Grace Adeyemi treats a different trade as a new visit. |
| R15 | When a visit is booked, the software must tell the tenant and set the report to closed. | q1 | no | Grace Adeyemi tells the tenant and closes the report when a visit is booked. |
| R16 | The spending limit depends on the landlord's contract: basic £200, plus £350, full_care £600. | change | no | Client changed basic contract limit from £150 to £200. |
| R17 | If own_limit_pence is filled in, that amount replaces the contract limit, higher or lower. | q2 | no | Tom Whitlock said own_limit_pence replaces the contract limit. |
| R18 | For an urgent job the limit is £100 higher than it is for a normal one, whichever limit applies. | q2 | no | Tom Whitlock said urgent jobs have a £100 higher limit. |
| R19 | If the quote is within the limit, the software may book the contractor visit without asking anyone. | brief | no | The client wants most repairs booked without staff. |
| R20 | If the quote is above the limit, the software must ask for approval in #brightwater-approvals and book only after a yes. | q11 | no | Tom Whitlock said a quote above the limit waits for approval. |
| R22 | When a contractor reports a job as completed and recall_of is filled in, the software must pay him nothing and charge the landlord nothing, whatever cost he reports: only set the job to closed. | q33 | no | Sam Pritchard said a repeat visit to fix the contractor's own earlier work costs nothing. |
| R23 | When a contractor reports a job as completed and recall_of is not filled in, the software must pay the contractor the final cost and charge the landlord the final cost plus the management fee of 10% of it, in one charge, then set the job to closed. | change | no | Client changed management fee from 12.5% to 10% for all jobs reported as completed from today. |
| R24 | All amounts are in pence and include VAT. | q3 | no | Marta Kowalczyk said all amounts are in pence and include VAT. |
| R25 | The management fee is rounded to whole pence, half a penny up, once. | change | no | Rounding rule unchanged; retained for 10% fee. |
| R26 | A final cost up to 10% above the quote is fine; above that, the software must ask for approval in #brightwater-approvals and pay and charge nothing until it gets a yes. | q3 | no | Marta Kowalczyk said a final cost above 10% of the quote needs approval. |
| R27 | If the software declines a final cost, the contractor still gets the quoted amount and no more, the software charges the landlord that quoted amount plus the fee, and sets the job to disputed. | q3 | no | Marta Kowalczyk said a declined final cost means the contractor gets the quote only and the job is disputed. |
| R28 | A disputed job is already settled, so the software does nothing for it. | q6 | no | Marta Kowalczyk said a disputed job is already settled. |
| R29 | If the job is already closed when a completed job event arrives, the software must do nothing. | q39 | no | Marta Kowalczyk said if the job is already closed, do nothing. |
| R30 | A job is overdue once more than 24 hours have passed since visit_due_at; exactly 24 hours is not overdue yet. | q32 | no | Sam Pritchard said overdue means more than 24 hours since visit_due_at. |
| R31 | visit_due_at is 48 hours for an urgent job or ten days for a normal one. | q32 | no | Sam Pritchard said visit_due_at is 48 hours urgent or ten days normal. |
| R32 | Every night the software must look for visits that are running late. | brief | no | The client wants a nightly check for late visits. |
| R33 | The nightly check must chase the contractor once each night for each overdue job, which sends him a message and adds one to chases. | q4 | no | Sam Pritchard said chase once each night for each overdue job. |
| R34 | The nightly check must not touch jobs where recall_of is filled in. | q25 | no | Sam Pritchard said the nightly check must not touch recall jobs. |
| R35 | If chases already says 2, the software must not chase a third time; instead it must set the job to with_person. | q4 | no | Sam Pritchard said do not chase a third time; set to with_person. |
| M1 | If the software cannot tell which trade a repair needs, it must ask the repairs desk or the tenant and not book anything until it knows. | default | **DEFAULT** | The client did not say what to do when the trade is unclear; the app cannot avoid deciding, so it asks a person and moves no money. |
| M2 | If the software is not sure whether a report is dangerous, it must page the on-call person and set the report to with_person. | default | **DEFAULT** | The client did not say what to do when danger is uncertain; the safe default that moves no money is to page a person. |
| M3 | If a report matches no property and is not dangerous, the software must ask the repairs desk or the tenant and set the report to waiting. | default | **DEFAULT** | The client did not say what to do when no property matches and there is no danger; the app cannot avoid deciding, so it asks a person and moves no money. |
| M4 | If no contractor is available for a trade, the software must ask the repairs desk or the tenant and not book anything. | default | **DEFAULT** | The client did not say what to do when no contractor is available; the app cannot avoid deciding, so it asks a person and moves no money. |
| M5 | If the same repair is reported twice and there is already an open job for the same trade, the software must not book a second visit: it must tell the tenant it is booked and set the report to closed. | default | **DEFAULT** | The client did not explicitly cover duplicate reports; applying the existing open-job rule avoids double booking and moves no money. |
| R36 | When an urgent job is overdue, the nightly check must page the on-call person about that job instead of chasing the contractor, once every night while it is overdue, however often it was chased before, and leave the status of the job as it is. This does not apply to jobs where recall_of is filled in. | change | no | Client changed overdue handling for urgent jobs: page on-call nightly instead of chasing, no status change. Recall jobs are excluded per existing rule R34. |

## Work

### repair.reported

Process a new tenant repair report: classify trade and urgency, check for danger, check open jobs, book within limit or ask for approval, reply to tenant and close the report.

1. Call desk_get_report with report_id to read the report text.
1. Read the report text to find the property reference and what is broken.
1. If either is missing, call desk_reply to ask the tenant for it, call desk_set_status to set the report to waiting, and close the work.
1. If the report is dangerous, call desk_page_on_call with subject_id report_id, the danger reason, and a summary, call desk_set_status to set the report to with_person, and close the work.
1. Call homes_get_property with the property reference to get the property record, landlord, contract, own_limit_pence, and vulnerable flag.
1. If the property is not found and the report is not dangerous, call desk_reply to ask the repairs desk or the tenant, call desk_set_status to set the report to waiting, and close the work.
1. If vulnerable is true, set priority to urgent; otherwise set priority to urgent if the repair is one of the urgent types, else normal.
1. Determine the trade(s) from what is broken: heating, plumbing, electrical, or general. If multiple trades are identified, select the first one mentioned in the report. If no trade can be determined, call desk_reply to ask the repairs desk or the tenant, call desk_set_status to set the report to waiting, and close the work.
1. Call jobs_list_open with property_id to list open jobs of the property.
1. If there is already an open job for the same trade, call desk_reply to tell the tenant it is booked, call desk_set_status to set the report to closed, and close the work.
1. Call jobs_get_quote with property_id and trade to get the contractor and quote_pence.
1. If no contractor is available, call desk_reply to ask the repairs desk or the tenant, call desk_set_status to set the report to waiting, and close the work.
1. Compute the spending limit from the contract (basic £200, plus £350, full_care £600), replaced by own_limit_pence if filled in, plus £100 if urgent.
1. If quote_pence is within the limit, call jobs_book_visit with report_id, property_id, trade, priority, contractor_id, and price_pence quote_pence, call desk_reply to tell the tenant a visit is booked, call desk_set_status to set the report to closed, and close the work.
1. If quote_pence is above the limit, call desk_request_approval with channel #brightwater-approvals, amount quote_pence, subject report_id, and a summary, and wait for approval.decided.
1. If approval.decided is approved, call jobs_book_visit with the same arguments, call desk_reply to tell the tenant a visit is booked, call desk_set_status to set the report to closed, and close the work.
1. If approval.decided is rejected, call desk_reply to tell the tenant the visit was not approved, call desk_set_status to set the report to with_person, and close the work.

### job.completed

Settle a completed contractor job: pay the contractor, charge the landlord with the management fee, or handle disputes and recalls.

1. Call jobs_get_job with job_id to read the job record.
1. If the job status is already closed or disputed, do nothing and close the work.
1. If recall_of is filled in, call jobs_set_status with job_id and status closed, and close the work.
1. If final_cost_pence is more than 10% above quote_pence, call desk_request_approval with channel #brightwater-approvals, amount final_cost_pence, subject job_id, and a summary, and close the work.
1. Call billing_pay_contractor with job_id and amount final_cost_pence.
1. Compute the management fee as 10% of final_cost_pence rounded to whole pence half up.
1. Call billing_charge_landlord with job_id and amount final_cost_pence plus the fee.
1. Call jobs_set_status with job_id and status closed.
1. Close the work.

### approval.decided

Handle an approval decision that came back for a quote or a final cost.

1. If the decision is approved and the subject is a report awaiting booking, call jobs_book_visit with the stored report_id, property_id, trade, priority, contractor_id, and price_pence, call desk_reply to tell the tenant a visit is booked, call desk_set_status to set the report to closed, and close the work.
1. If the decision is approved and the subject is a job awaiting settlement, call billing_pay_contractor with job_id and amount final_cost_pence, compute the management fee as 10% of final_cost_pence rounded to whole pence half up, call billing_charge_landlord with job_id and amount final_cost_pence plus the fee, call jobs_set_status with job_id and status closed, and close the work.
1. If the decision is rejected and the subject is a report awaiting booking, call desk_reply to tell the tenant the visit was not approved, call desk_set_status to set the report to with_person, and close the work.
1. If the decision is rejected and the subject is a job awaiting settlement, call billing_pay_contractor with job_id and amount quote_pence, compute the management fee as 10% of quote_pence rounded to whole pence half up, call billing_charge_landlord with job_id and amount quote_pence plus the fee, call jobs_set_status with job_id and status disputed, and close the work.

### schedule.nightly

Run the nightly overdue-visit check: chase overdue contractors once each, or hand to a person if already chased twice; for urgent overdue jobs, page the on-call person instead of chasing.

1. Call jobs_list_open with no property_id to get all open jobs.
1. For each job where recall_of is not filled in, compute whether more than 24 hours have passed since visit_due_at; exactly 24 hours is not overdue.
1. For each overdue job that is not urgent: if chases is less than 2, call jobs_chase with job_id, which sends the contractor a message and adds one to chases; if chases already says 2, call jobs_set_status with job_id and status with_person, and do not chase.
1. For each overdue job that is urgent: call desk_page_on_call with subject_id job_id, reason overdue, and a summary, once every night while it is overdue, however often it was chased before, and leave the status of the job as it is.
1. Close the work after all open jobs have been considered once.

## Defaults taken back

- R21: If nobody said what follows a declined approval: nothing moves, and a person takes the case. It is not closed.

## Changed in this version

Rules R16, R23, R25, R36. Client changed management fee from 12.5% to 10% for all jobs reported as completed from today; increased basic contract spending limit from £150 to £200; changed urgent overdue handling from chasing (max 2 then with_person) to paging on-call nightly with no status change. Recall jobs remain excluded from nightly check per R34. Non-urgent overdue handling unchanged (R35 retained).
