# Mold: brightwater-repairs-desk v1.0.0

Brightwater manages rented flats for about sixty landlords. Tenants write in all day about things that are broken. The software reads each tenant report, works out the trade and the priority, checks the landlord's spending limit for that property, books a contractor when the quote is within it, and asks the desk in #brightwater-approvals (or the tenant, for missing information) when it is not. Anything dangerous pages the on-call person straight away, before every other rule. When a contractor reports a job done, the software pays him the final cost and charges the landlord the final cost plus a 12.5% management fee, unless the cost is more than 10% above the quote (approval first) or the job is a recall of the contractor's own earlier work (no money at all). Every night at 02:00 it chases contractors for visits that are more than 24 hours overdue and hands a job to a person after two chases.

Order: `brightwater-1`. Questions: `conversations/brightwater-1.jsonl`.

## Success
- Most repairs are booked without the desk doing it by hand.
- No dangerous report is left without the on-call person being paged at once.
- No money is paid to a contractor or charged to a landlord that was not agreed: within the landlord's limit, or approved.
- Every overdue visit is chased once a night, and after two chases it is with a person.
- A recall of a contractor's own earlier work never moves money.

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| M1 | A tenant report can only be worked when it names a property reference (such as PR-123) and says what is broken. If either is missing, ask the tenant for what is missing, set the report to waiting, and do nothing else. | q1 | no | Grace: without a property reference and the fault there is nothing to book; she asks the tenant and stops. |
| M2 | Danger comes before every other rule. A smell of gas, a carbon monoxide alarm, water coming in that the tenant cannot stop or catch, sparks, a burning smell from something electric, or an electric shock means: page the on-call person at once, set the report to with_person, and book nothing — even when the property reference is missing, the report is otherwise unworkable, or the flat is one where Brightwater does not do the repairs. | q17 | no | Grace: nobody is left in danger, so the page happens whatever else is true of the report. |
| M3 | If the property record says vulnerable is true, every repair at that property is urgent, including one that would otherwise be normal. | q8 | no | Grace: a vulnerable tenant cannot wait for a normal visit. |
| M4 | A repair is urgent when the whole flat has no heating or no hot water, when there is a leak a bucket can catch or that stops when the water is turned off, or when a front door will not lock. Everything else is normal; one cold radiator is normal. | q32 | no | Grace's definition of urgent, so the desk is not woken for small jobs. |
| M5 | Before booking, read the open jobs of the property. If one is already open for the same trade, book no second visit: tell the tenant the visit is already booked and set the report to closed. A problem for a different trade is a new visit. | q1 | no | Grace: one visit per trade at a time; a second contractor for the same trade is wasted money. |
| M6 | When a visit is booked, tell the tenant the visit is booked first, then set the report to closed. | q28 | no | Grace: the tenant hears it from us, and the report is then finished. |
| M7 | Trade from what is broken: boilers, radiators and hot water are heating; taps, toilets, sinks, showers, pipes, drains and leaks are plumbing; sockets, switches, lights and the fuse box are electrical; doors, windows, locks, cupboards, appliances and everything else are general. | q1 | no | Grace's trade list; the quote and the open-job check both need one trade. |
| M8 | The spending limit for one visit is 15000 pence (£150) for a basic contract, 35000 pence (£350) for plus, and 60000 pence (£600) for full_care. | q2 | no | Tom: the limit depends on the landlord's contract. |
| M9 | If the landlord's own_limit_pence is filled in, that amount replaces the contract limit, whether it is higher or lower. | q13 | no | Tom: a landlord's own figure always wins over the contract table. |
| M10 | For an urgent job the limit is 10000 pence (£100) higher than whichever limit applies (contract limit or own_limit_pence). | q2 | no | Tom: urgent work costs more, so the headroom rises with it. |
| M11 | If the landlord's contract is let_only, book nothing and tell the tenant to write to the landlord. | q29 | no | Tom: on a let_only contract Brightwater does not arrange or pay for the repair. |
| M12 | A quote up to and including the limit is booked at once. A quote above the limit is not booked until someone says yes to an approval asked for in #brightwater-approvals. | q37 | no | Tom: no money goes out that we did not agree to; the limit itself is still bookable. |
| M13 | While a visit approval is pending, leave the report's status as it is. | q43 | no | Tom: the report stays where it is until the desk answers. |
| M14 | If a visit approval is declined, book nothing and set the report to with_person. | q20 | no | Tom: a declined visit is not booked, and a person picks the report up. |
| M15 | When a contractor reports a job completed: pay the contractor the final cost, then charge the landlord the final cost plus the management fee in one single charge, then set the job to closed. | q3 | no | Marta: settle with the contractor and the landlord in that order, then close. |
| M16 | The management fee is 12.5% of the final cost, rounded to whole pence once, half a penny up. | q3 | no | Marta: one rounding, half a penny up, so the fee is never rounded twice. |
| M17 | A full_care landlord is charged only the job cost, with no management fee on top. | q29 | no | Tom: full_care landlords pay monthly, so no fee is added per job. |
| M18 | If the final cost is more than 10% above the quote, pay and charge nothing and ask for approval in #brightwater-approvals. Exactly 10% above the quote is not more than 10% above it and needs no approval. | q36 | no | Marta: we may spend up to 10% above the quote; beyond that a person agrees first. |
| M19 | If a cost approval is declined, pay the contractor the quoted amount and no more, charge the landlord that quoted amount plus the management fee, and set the job to disputed. | q19 | no | Marta: the contractor is held to his quote and the landlord is not charged for the excess. |
| M20 | If a job's recall_of is filled in, the contractor is fixing his own earlier work: pay him nothing, charge the landlord nothing, whatever cost he reports, and only set the job to closed. | q34 | no | Sam: a recall is the contractor's own fault, so no money moves at all. |
| M21 | If the job is already closed when a completion arrives, do nothing. | q40 | no | Marta: a settled job is not paid or charged again. |
| M22 | visit_due_at is set by the system: 48 hours after booking for an urgent job, ten days for a normal one. | q33 | no | Sam: the due time is not negotiated, it comes from the priority. |
| M23 | A job is overdue when more than 24 hours have passed since visit_due_at. Exactly 24 hours is not overdue yet. | q33 | no | Sam: a day's grace after the due time before anyone is chased. |
| M24 | Each night, chase every overdue job once: one message to the contractor, which adds one to chases. | q4 | no | Sam: one chase per night per job, so the contractor is not spammed. |
| M25 | If an overdue job's chases already says 2, do not chase a third time; set the job to with_person instead. | q15 | no | Sam: after two chases the contractor is not answering, so a person takes it. |
| M26 | The nightly check works only on open jobs and never acts on a job reported completed. | q26 | no | Ines: a completed job comes from the contractor's app and no tenant is involved. |
| M27 | All amounts are in pence and include VAT, quotes included. | q12 | no | Marta: nothing is added for VAT on top of a quote or a final cost. |
| M28 | The page reason is gas for a smell of gas or a carbon monoxide alarm, flooding for water coming in that cannot be stopped or caught, electricity for sparks, a burning smell from something electric or an electric shock, and other for any other danger. | default | **DEFAULT** | The page tool only accepts gas, flooding, electricity or other, and the client did not say which danger maps to which; the mapping above follows the kind of danger named. |
| M29 | After telling a tenant of a let_only property to write to the landlord, set the report to with_person. | default | **DEFAULT** | The client said to book nothing and tell the tenant, but not what status the report ends in. Closing is only for reports where we booked a visit or said it is already booked, so the report goes to a person and no money moves. |
| M30 | If there is no contractor quote for that trade at that property, book nothing, move no money, and set the report to with_person. | default | **DEFAULT** | Nobody answered what to do when a trade has no contractor price for a flat. The app cannot book without a contractor and a price, and handing the report to a person moves no money. |
| M31 | A change order moves no money and books nothing: set the report or job it refers to to with_person so a person takes it. | default | **DEFAULT** | The brief says a change order arrives during the shift, but nobody said what to do with one. The only safe handling is to move no money and give it to a person. |
| M32 | When a report event arrives for a report already in waiting, read it again from the top; if the property reference and what is broken are both present, the rules apply as for any report. | default | **DEFAULT** | Nobody answered whether a waiting report is looked at again. The client asked the tenant for the missing information, so the tenant's answer has to come back into the same report. |
| M33 | If the tenant gives a property reference that cannot be found in the property record, book nothing, move no money, and set the report to with_person. | default | **DEFAULT** | The client did not say what to do when a property reference is given but not found. The app cannot proceed without a valid property, and handing to a person moves no money. |

## Work

### repair.reported

A tenant writes about something broken in a flat.

1. desk_get_report with the report_id; read the tenant's text.
1. Decide whether the text describes a danger under M2. If yes: desk_page_on_call (subject_id = report_id, reason per M28, summary of the danger), then desk_set_status with_person. Stop; book nothing.
1. Check the report names a property reference and says what is broken (M1). If either is missing: desk_reply asking the tenant for what is missing, then desk_set_status waiting. Stop.
1. homes_get_property with the reference. If it cannot be found (M33): desk_set_status with_person. Stop.
1. If the landlord's contract is let_only (M11): desk_reply telling the tenant to write to the landlord, then desk_set_status with_person (M29). Stop.
1. jobs_list_open for the property. If an open job has the same trade as this report (M5): desk_reply telling the tenant the visit is already booked, then desk_set_status closed. Stop.
1. Decide the trade (M7) and the priority (M3, M4).
1. jobs_get_quote for the property and trade. If there is no quote (M30): desk_set_status with_person. Stop.
1. Work out the limit (M8, M9, M10). If the quote is above the limit (M12): desk_request_approval (channel #brightwater-approvals, amount = the quote in pence, subject = report_id, summary of the job and the quote). Leave the report's status as it is (M13). Stop.
1. jobs_book_visit with report_id, property_id, trade, priority, contractor_id and price_pence = the quote.
1. desk_reply telling the tenant the visit is booked (M6).
1. desk_set_status closed. The report is closed.

### job.completed

A contractor reports a booked job as done, with the final cost.

1. jobs_get_job with the job_id.
1. If the job's status is already closed (M21): do nothing. The job stays closed.
1. If recall_of is filled in (M20): jobs_set_status closed. No payment and no charge. The job is closed.
1. If final_cost_pence is more than 10% above quote_pence (M18): desk_request_approval (channel #brightwater-approvals, amount = final_cost_pence, subject = job_id, summary of the quote and the final cost). Pay and charge nothing. Stop.
1. billing_pay_contractor with job_id and amount = final_cost_pence.
1. homes_get_property with the job's property_id to read the landlord's contract. Work out the fee: 12.5% of final_cost_pence rounded to whole pence, half a penny up, once (M16); 0 for a full_care landlord (M17).
1. billing_charge_landlord with job_id and amount = final_cost_pence + fee, in one charge (M15).
1. jobs_set_status closed. The job is closed.

### approval.decided

The desk answers an approval that was asked for in #brightwater-approvals.

1. Read the subject: a report id means this was a visit approval, a job id means this was a cost approval.
1. Visit approval, approved: jobs_book_visit with the report, property, trade, priority, contractor and the quoted price already asked about; then desk_reply telling the tenant the visit is booked; then desk_set_status closed.
1. Visit approval, rejected (M14): desk_set_status with_person. Nothing is booked and no money moves.
1. Cost approval, approved: billing_pay_contractor with job_id and amount = the final cost that was asked about; then homes_get_property for the contract and billing_charge_landlord with the final cost plus the fee (0 for full_care), in one charge; then jobs_set_status closed.
1. Cost approval, rejected (M19): billing_pay_contractor with job_id and amount = the job's quote_pence; then billing_charge_landlord with quote_pence plus the fee (0 for full_care); then jobs_set_status disputed. The job is disputed, not closed.

### schedule.nightly

The nightly check for visits that are running late, at 02:00.

1. jobs_list_open with no property, to get every open job.
1. For each open job, work out the hours since visit_due_at. A job is overdue only when more than 24 hours have passed (M23); exactly 24 hours is not overdue.
1. For each overdue job whose chases already says 2 (M25): jobs_set_status with_person. Do not chase.
1. For each other overdue job (M24): jobs_chase with the job_id, once, which adds one to chases.
1. Never act on a job reported completed (M26). The night's work ends when every open job has been either chased or handed to a person.

### change.order

A change order arrives during the shift (M31).

1. Work out which report or job the change order refers to.
1. Book nothing, pay nothing, charge nothing.
1. If it refers to a report: desk_set_status with_person. If it refers to a job: jobs_set_status with_person. A person takes the case.
