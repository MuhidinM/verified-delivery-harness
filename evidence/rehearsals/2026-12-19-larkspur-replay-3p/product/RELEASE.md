# larkspur-pantry 1.1.0

Order `larkspur-change-1`, run `larkspur-rehearsal-1797667448`. 10 of 16 checks pass.

- Known gap on R12, M2: payments_refund was not called and should have been; helpdesk_set_status was called with a wrong status
- Known gap on R9, M1: payments_refund was not called and should have been; helpdesk_set_status was called with a wrong ticket_id
- Known gap on M1, R9, R6, R10: it sent no helpdesk_reply to the person who wrote, also needed when a person takes over or nothing is done
- Known gap on M1, R9, R8, R6, R10: it sent no helpdesk_reply to the person who wrote, also needed when a person takes over or nothing is done
- Known gap on M1, R9, R4, R1, R10: it sent no helpdesk_reply to the person who wrote, also needed when a person takes over or nothing is done
- Known gap on M1, R9, R5, R1, R10: it sent no helpdesk_reply to the person who wrote, also needed when a person takes over or nothing is done
- Our own default D1 was withdrawn, the app did not follow it: To hand a case to a person, or where an approval would be asked in team chat, set the ticket to pending and post nothing in team chat.
- Released before any check tested the altered rule R1; new checks run after the release
- Released before any check tested the altered rule R2; new checks run after the release
- Released before any check tested the altered rule R7; new checks run after the release