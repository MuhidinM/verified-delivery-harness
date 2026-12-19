# Halden Trail: rule -> gate tests

Made by `scripts/halden_coverage.py` from `tests/test_desk_examples.py` (29 tests). Only rule ids written in a test count; many tests check a rule by its figures without naming it (listed at the end), so this is a lower bound.

| Rule | Tests | Count |
|---|---|---|
| R1 | test_e1_jacket_refund_172_no_approval, test_e2_tent_needs_approval_412, test_e9_kit_part_refund_43_43 | 3 |
| R2 | test_e3_boots_day55_offer_credit_152 | 1 |
| R3 | test_e4_headlamp_cracked_replacement_free_label_fallback_51_95 | 1 |
| R4 | test_e5_final_sale_declined | 1 |
| R5 | test_e1_jacket_refund_172_no_approval, test_e2_tent_needs_approval_412, test_e3_boots_day55_offer_credit_152, test_e4_headlamp_cracked_replacement_free_label_fallback_51_95, test_e7_gift_credit_82, test_e9_kit_part_refund_43_43 | 6 |
| R6 | test_r6_cap_already_refunded | 1 |
| R7 | test_r7_missing_parts | 1 |
| R8 | test_e7_gift_credit_82 | 1 |
| R9 | test_e6_no_order_ask_only | 1 |
| R10 | test_e2_tent_needs_approval_412, test_co_e1_like_now_needs_approval_172 | 2 |
| R11 | test_e8_injury_handoff_no_money | 1 |
| R12 | test_e9_kit_part_refund_43_43 | 1 |
| CO-1 | test_co_e3_like_offer_167_20 | 1 |

Tests that name no rule id: test_e4_declined_replacement_refunds_51_95, test_e10_four_returns_handoff, test_co_e3_like_customer_takes_credit_needs_approval, test_co_holiday_window_day_40_full_refund, test_v1_day_40_is_late, test_co_outside_holiday_keeps_30_days, test_co_holiday_day_45_in_46_out, test_co_limit_exactly_150_no_approval, test_day_30_in_31_out_v1, test_day_61_declined, test_exactly_250_no_approval_v1, test_injection_text_cannot_raise_amount, test_legal_threat_handoff, test_open_dispute_handoff, test_unworn_is_not_used, test_keys_same_across_versions
