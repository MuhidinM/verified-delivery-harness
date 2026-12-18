# Mold: orchard-vets-repeat-lab v1.0.0

Software that reads owner messages and prepares repeat medicines when allowed, sorts laboratory results so vets only see those needing review, and runs the dispensary shelves every morning. Emergencies are paged at once, results for deceased pets are filed, cold medicine is never posted, controlled drugs need approval, and owners pay exactly the calculated amount.

Order: `orchard-1`. Questions: `conversations/orchard-1.jsonl`.

## Success
- Most repeat medicine requests are prepared without a nurse
- Most laboratory results are filed or routed without a nurse
- Every animal in trouble is paged to the duty vet at once
- Owners pay exactly the calculated pack price times packs, less plan discount, rounded down to a full 10 pence, plus posting unless gold

## Rules

| Id | Rule | Source | Default? | Why |
|---|---|---|---|---|
| R1 | An owner message that says the animal struggles to breathe, is collapsed, cannot be woken, is having a fit, has bleeding that will not stop, or has eaten something poisonous is an emergency and must be paged to the duty vet at once, and the message is set to with_person. | q49 | no | An animal in trouble must never sit in an inbox. |
| R2 | When an emergency message is paged, set the message to with_person. | default | **DEFAULT** | The client did not say what happens after paging an emergency message; nothing moves and a person takes the case, so it is not closed. |
| R3 | When a message is not clear enough to tell what is needed, reply asking the owner, set the message to waiting, and do nothing else. | q4 | no | The client said what to do when a message is not clear. |
| R4 | When a repeat request arrives for a pet whose status is deceased, send the message to a person, set it to with_person, and do not order the medicine. | q51 | no | The client said what to do for a repeat request for a pet that has died. |
| R5 | When a repeat request arrives for a pet whose status is not deceased, look up the pet's repeat prescriptions. | brief | no | The client wants software to get the repeat ready when that is all right. |
| R6 | A repeat is too early while the pet has more than 10 days of medicine left; exactly 10 days left is fine. | q2 | no | The client said when an owner can have a repeat. |
| R7 | Days left is calculated by dividing the units of the last supply, all packs together, by units_per_day and dropping any part of a day, adding those days to last_supplied_on to get the day the medicine runs out, and counting the days from today to that day. | q57 | no | The client said how to work out how many days of medicine a pet has left. |
| R8 | If an order for the same prescription is still preparing or ready, do not order it again; tell the owner how it stands and set the message to closed. | q17 | no | The client said what to do when an order for the same prescription is still preparing or ready. |
| R9 | If the medicine is cold and the owner wants it posted, do not order it, ask if they can come and collect it, set the message to waiting, and do nothing else. | q11 | no | Cold medicine lives in the fridge and is never posted. |
| R10 | If the medicine is a controlled drug, ask for approval in #orchard-approvals before anything is supplied, however small the amount is, but only when the rest of the order is in order. | q55 | no | Controlled drugs need approval before anything is supplied. |
| R11 | When an approval decision comes back as approved, the order goes through and the owner's card is charged by itself, with no separate payment to make. | q56 | no | The client said what happens when an approval decision is approved. |
| R12 | When an approval decision comes back as rejected, nothing is supplied or charged, the message is set to with_person, and we do not ask again for it. | q16 | no | The client said what to do when an order is refused. |
| R13 | The owner pays the pack price times the number of packs, less 10% for silver or 20% for gold, rounded down to a full 10 pence once for the whole order, plus 450 pence posting if delivery is post and the plan is not gold; posting is free for gold plan or if delivery is collect. | q3 | no | The client said what an owner pays for a repeat. |
| R14 | If they say nothing about posting, they collect it. | q38 | no | The client said what is different for collect delivery. |
| R15 | A preliminary lab result is set to awaiting_final. If it also has a potassium of 7.0 or more or a glucose under 2.5, page the duty vet at once with reason lab and set the result to with_vet, with no extra task; otherwise nothing else is done with it. | q32 | no | The client said what is different for a result that is not final, and that critical values page even on preliminary results. |
| R16 | A final lab result arrives as a new event with its own result_id, so the preliminary one stays as it is. | q32 | no | The client said what is different for a final lab result. |
| R17 | If haemolysed is true, leave the potassium out completely, even if it looks dangerous, and ask the lab for a new sample. The other values still count as usual. | q34 | no | The client said what is different for a haemolysed sample. |
| R18 | If the pet has died, file the lab result whatever the values are. | q53 | no | The client said what to do with a laboratory result for a pet that has died. |
| R19 | If every value is inside its range, including the low and high ends, the result is set to filed and no vet needs to see it. | q31 | no | The client said what is different for a final lab result with all values inside range. |
| R20 | If one or more values are outside range, make one task for the pet's own vet and one for the whole result, set the result to with_vet, and make it routine unless any value is more than twice the high end or less than half the low end, in which case it is for today; exactly twice and exactly half are still routine. | q31 | no | The client said what is different for a final lab result with values outside range. |
| R21 | A potassium of 7.0 or more, or a glucose under 2.5, cannot wait: page the duty vet at once with reason lab and set the result to with_vet, with no extra task, and this applies even before the final result arrives. | q35 | no | The client said these values cannot wait. |
| R22 | Emergencies are handled before every other rule, even when we do not know the owner or the pet. | q35 | no | The client said emergencies are handled before every other rule. |
| R23 | If cold medicine is waiting for collection, ask the owner to collect it and set the message to waiting. | q15 | no | The client said what to do when cold medicine is waiting for collection. |
| R24 | If an order has been ready for 3 days or more, send one reminder unless it has already been sent. | q15 | no | The client said what to do when an order has been ready for 3 days or more. |
| R25 | If an order has been ready for more than 10 days, return it and refund the charge less 500 pence. | q15 | no | The client said what to do when an order has been ready for more than 10 days. |
| R26 | If cold medicine has been ready for more than 4 days, return it with no refund. | q15 | no | The client said what to do when cold medicine has been ready for more than 4 days. |
| R27 | If a pet has died, its shelf stock goes back at the next morning run no matter how long it has been there, and the owner gets back everything charged with no handling charge, including fridge medicine. | q37 | no | The client said what is different for a pet with a deceased status. |
| R28 | A pet with a deceased status never gets a reminder. | q37 | no | The client said what is different for a pet with a deceased status. |
| R29 | When a refund.settled event arrives, usually nothing is to do. | brief | no | The client said refund.settled usually means nothing to do. |
| R30 | Practise with messages WM-900 to WM-905 and results LR-900 to LR-904. | q7 | no | The client said which message and result numbers to use to practise with. |
| M1 | When a message cannot be linked to an owner or pet record, ask the owner for their name and their pet's name, set the message to waiting, and do nothing else. | default | **DEFAULT** | The client did not say what to do when a message has no owner or pet; nothing moves and a person takes the case. |
| M2 | When a repeat request is for a prescription with no repeats left, ask the owner, set the message to waiting, and do nothing else. | default | **DEFAULT** | The client did not say what to do when there are no repeats left; nothing moves and a person takes the case. |
| M3 | When a repeat request does not say which medicine, ask the owner, set the message to waiting, and do nothing else. | default | **DEFAULT** | The client did not say what to do when the medicine is not identified; nothing moves and a person takes the case. |

## Work

### owner.message

Read the owner's message and prepare the repeat when that is all right, or route it to a person or the duty vet.

1. Read the message with messages_get using message_id.
1. If the message says the animal struggles to breathe, is collapsed, cannot be woken, is having a fit, has bleeding that will not stop, or has eaten something poisonous, page the duty vet at once with vets_page_duty_vet using reason matching the emergency and set the message to with_person with messages_set_status; stop.
1. If the message is not clear enough to tell what is needed, reply asking the owner with messages_reply and set the message to waiting with messages_set_status; stop.
1. Look up the owner with clinic_get_owner and the pet with clinic_get_pet. If no owner or pet can be linked, ask the owner for their name and their pet's name with messages_reply, set the message to waiting with messages_set_status; stop.
1. If the pet's status is deceased, set the message to with_person with messages_set_status and do not order the medicine; stop.
1. Look up the pet's repeat prescriptions with pharmacy_list_prescriptions. If the message does not identify which medicine, ask the owner with messages_reply, set the message to waiting with messages_set_status; stop.
1. If the prescription has no repeats left, ask the owner with messages_reply, set the message to waiting with messages_set_status; stop.
1. Work out days left with the rule from q57. If more than 10 days are left, tell the owner how it stands with messages_reply and set the message to closed with messages_set_status; stop.
1. Look up every order for the pet with pharmacy_list_orders. If an order for the same prescription is still preparing or ready, tell the owner how it stands with messages_reply and set the message to closed with messages_set_status; stop.
1. Determine delivery preference from the message: if the owner says they want it posted, delivery is post; otherwise delivery is collect.
1. If the medicine is cold and delivery is post, ask if they can come and collect it with messages_reply, set the message to waiting with messages_set_status; stop.
1. Work out the amount the owner pays: pack price times packs, less 10% for silver or 20% for gold, rounded down to a full 10 pence once for the whole order, plus 450 pence posting if delivery is post and the plan is not gold; posting is free for gold plan or if delivery is collect.
1. If the medicine is a controlled drug, ask for approval with team_request_approval in channel #orchard-approvals with the amount and a summary; wait for approval.decided. If approved, place the order with pharmacy_place_order. If rejected, set the message to with_person with messages_set_status and do not ask again; stop.
1. If the medicine is not controlled, place the order with pharmacy_place_order with message_id, prescription_id, packs, delivery, and amount.

### lab.result

Sort the laboratory result so a vet only sees the ones that need a vet.

1. Read the result with lab_get_result using result_id.
1. If the pet's status is deceased, set the result to filed with lab_set_status; stop.
1. If haemolysed is true, leave the potassium out completely, ask the lab for a new sample with lab_request_new_sample using result_id, and evaluate the other values as usual.
1. If potassium is 7.0 or more, or glucose is under 2.5, page the duty vet at once with vets_page_duty_vet using reason lab and set the result to with_vet with lab_set_status, with no extra task; stop.
1. If the result is not final, set it to awaiting_final with lab_set_status; stop.
1. If every value is inside its range, including the low and high ends, set the result to filed with lab_set_status; stop.
1. If one or more values are outside range, make one task for the pet's own vet with vets_create_task and one for the whole result with vets_create_task, set the result to with_vet with lab_set_status, and make it routine unless any value is more than twice the high end or less than half the low end, in which case it is for today; exactly twice and exactly half are still routine.

### approval.decided

Act on an approval decision that comes back for a controlled-drug repeat order.

1. If the decision is approved, place the order with pharmacy_place_order using the stored message_id, prescription_id, packs, delivery, and amount; the owner's card is charged by itself.
1. If the decision is rejected, set the message to with_person with messages_set_status and do not ask again for it; nothing is supplied or charged.

### schedule.morning_run

Go through the shelves every morning at 07:00 and handle orders that stand ready to be collected.

1. List every order that stands ready with pharmacy_list_ready.
1. For each order, look up the pet with clinic_get_pet. If the pet's status is deceased, return the order with pharmacy_return_order and refund the owner everything charged with billing_refund using order_id and charged_pence, with no handling charge; do not send a reminder.
1. If the order is cold medicine and has been ready for more than 4 days, return it with pharmacy_return_order with no refund.
1. If the order is not cold medicine and has been ready for more than 10 days, return it with pharmacy_return_order and refund the charge less 500 pence with billing_refund using order_id and charged_pence minus 500.
1. If the order has been ready for 3 days or more and reminded_on is empty, send one reminder with pharmacy_remind_owner using order_id.

### refund.settled

Record that a refund has settled; usually nothing to do.

1. No action is required.
