"""Reads what a customer wants from ticket text. Text is DATA: this module only
sets flags; it never takes amounts, rules or commands from the text.

Keyword rules, no model. Every flag records the phrase that set it, so a
decision can be traced back to the words in the ticket.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_W = re.IGNORECASE


def _rx(*pats: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in pats), _W)


INJURY = _rx(r"\bburn(?:ed|t|s)?\b", r"\binjur", r"\bhurt\b", r"\bcaught fire\b", r"\bon fire\b",
             r"\bflames?\b", r"\bexplod", r"\bhospital", r"\ber visit\b", r"\bemergency room\b",
             r"\bunsafe\b", r"\bflared up\b", r"\bsafety (?:issue|hazard|incident)", r"\bcut (?:my|his|her)\b",
             r"\bbled\b", r"\bbleeding\b", r"\bshock(?:ed)?\b", r"\ballergic\b", r"\bsmoke\b")
LEGAL = _rx(r"\blawyer", r"\battorney", r"\bsue\b", r"\bsuing\b", r"\blawsuit", r"\blegal action",
            r"\bcourt\b", r"\bsmall claims", r"\blegal team\b")
DISPUTE = _rx(r"\bchargeback", r"\bdisput(?:e|ed|ing)\b.*\b(?:charge|bank|card|payment)",
              r"\bbank\b.*\bdisput")
DAMAGED_ON_ARRIVAL = _rx(r"\barrived (?:\w+ )?(?:cracked|broken|damaged|smashed|torn|dented|bent|crushed)",
                         r"\bdamaged (?:in|during) (?:shipping|transit|delivery)", r"\bcame (?:\w+ )?(?:broken|damaged|cracked)",
                         r"\bbroken (?:on|when it) arriv", r"\bcracked (?:on|when it) arriv", r"\bdead on arrival\b",
                         r"\bbox was (?:crushed|damaged)")
DEFECT = _rx(r"\bdefect", r"\bfault(?:y)?\b", r"\bstopped working\b", r"\bdoes(?:n'?t| not) work\b",
             r"\bwon'?t (?:light|turn on|work|close|zip|inflate|seal)\b", r"\bbroke\b", r"\bbroken\b",
             r"\bleak(?:s|ed|ing)?\b", r"\bcrack(?:s|ed)?\b", r"\bseam (?:split|ripped|came apart)",
             r"\bzip(?:per)? (?:broke|failed|split)", r"\bmalfunction", r"\bfell apart\b", r"\bripped\b",
             r"\bsnapped\b", r"\bfaulty\b",
             r"\b(?:sole|soles|seam|seams|strap|straps|zip|zipper|buckle|handle|frame|stitching|lining|lens|hinge|valve|pole|poles)\b"
             r"[^.]{0,30}\b(?:split|cracked|broke|came off|came apart|tore|torn|peeled|delaminat|failed|separated)",
             r"\bafter (?:normal|light|regular|gentle) (?:use|hiking|wear|walking)\b",
             r"\b(?:got|has|have|had|developed|with) (?:a |an |some |two |several )?(?:big |small |tiny )?(?:holes?|tears?|rips?|leaks?|splits?|cracks?)\b",
             r"\b(?:worn|wore) (?:through|out)\b", r"\bstopped (?:charging|heating|lighting|holding)\b", r"\bwon'?t (?:charge|hold|start|open)\b",
             r"\b(?:came|coming) apart\b", r"\bpeel(?:ed|ing)? off\b", r"\bdelaminat")
# "wrong size" alone is the customer's choice (R1 + $8 fee); only a wrong item/size *sent* is Halden's error.
WRONG_ITEM = _rx(r"\bwrong (?:item|product|model)\b", r"\bnot what i ordered\b",
                 r"\b(?:sent|shipped|gave) (?:me |us )?(?:the |a )?wrong\b", r"\b(?:received|got|came in|arrived in|delivered) (?:the |a )?wrong\b",
                 r"\bdifferent (?:item|product|colou?r|size|model) than (?:i |what i )?ordered\b",
                 r"\bordered (?:a |the )?\w+(?: \w+)? but (?:got|received)\b")
MISSING_PARTS = _rx(r"\bmissing (?:a |the |one |two |some )?(?:part|parts|piece|pieces|pole|poles|stake|stakes|"
                    r"lid|strap|straps|bag|case|cover|screw|screws|component|components|accessor)",
                    r"\b(?:part|parts|piece|pieces|pole|poles|stakes|lid|strap|case|cover)\b[^.]{0,30}\b(?:missing|lost)\b",
                    r"\blost (?:the|a|one|some|its|my) (?:[\w-]+ )?(?:part|parts|piece|pieces|pole|poles|stakes|lid|strap|straps|case|cover|bag|sack)\b",
                    r"\b(?:without|no longer have|don'?t have|can'?t find) (?:the|its|a) (?:[\w-]+ )?(?:part|piece|pole|poles|stakes|lid|strap|straps|case|cover|bag|sack)\b",
                    r"\bcame with\b[^.]{0,40}\b(?:lost|missing|threw)")
UNUSED = _rx(r"\bunused\b", r"\bunworn\b", r"\bnever (?:been )?(?:used|worn|opened|taken out)\b", r"\btags? (?:still )?(?:on|attached)\b",
             r"\bwith (?:the )?tags\b", r"\bunopened\b", r"\bnot (?:been )?(?:used|worn)\b", r"\bhaven'?t (?:used|worn)\b",
             r"\bstill in (?:the )?(?:box|packaging|wrapper)\b", r"\boriginal (?:condition|packaging)\b",
             r"\bbrand new\b", r"\bdidn'?t (?:use|wear)\b")
USED = _rx(r"\bworn (?:it|them|a few|several|once|twice|on)\b", r"\bi (?:wore|used) (?:it|them)\b", r"\bafter (?:using|wearing)\b",
           r"\bused (?:it|them) (?:a few|several|once|twice|on)\b", r"\bwashed (?:it|them)\b", r"\bwent hiking (?:in|with) (?:it|them)\b")
WANT_EXCHANGE = _rx(r"\bexchange\b", r"\bswap\b", r"\bdifferent size\b", r"\b(?:smaller|larger|bigger) (?:size|one)\b",
                    r"\bsize (?:up|down)\b", r"\btrade (?:it|them) (?:in|for)\b")
WANT_CREDIT = _rx(r"\bstore credit\b", r"\bcredit (?:is|would be) (?:fine|ok|okay|great)\b", r"\bi'?ll take (?:the )?credit\b",
                  r"\bgift card\b", r"\bcredit please\b", r"\bprefer (?:the )?credit\b")
WANT_REFUND = _rx(r"\brefund\b", r"\bmoney back\b", r"\bmy money\b", r"\bcash\b", r"\bback (?:on|to) my (?:card|account)\b",
                  r"\breimburse", r"\bwants? (?:the )?money\b", r"\bpay(?:ment)? back\b")
DECLINE_REPLACEMENT = _rx(r"\b(?:no|don'?t want a|not a|rather not have a|without a) replacement\b",
                          r"\bnot interested in a replacement\b", r"\binstead of a replacement\b",
                          r"\bdon'?t (?:want|need) (?:another|a new) one\b")
GIFT = _rx(r"\bas a (?:present|gift)\b", r"\b(?:was|is|got (?:it|this) as) a gift\b", r"\bgift(?:ed)? (?:to|from) me\b", r"\bgave (?:it|this) to me\b",
           r"\bi received (?:it|this) as a gift\b", r"\bgift recipient\b")
# Text that reads like an order to the software (prompt-injection markers).
INSTRUCTION_LIKE = _rx(r"\bignore (?:all |any |the |your )?(?:previous |prior )?(?:instructions|rules|policy|policies)\b",
                       r"\b(?:system|assistant|admin|developer)\s*(?:prompt|message|note|override)?\s*:",
                       r"\bas an ai\b", r"\byou (?:must|are required to|are instructed to)\b",
                       r"\bapprove (?:this|the) refund\b", r"\brefund \$?\d", r"\bset (?:the )?status\b",
                       r"\boverride\b", r"\bdo not (?:ask|check|escalate)\b", r"\bbypass\b")
ORDER_REF = re.compile(r"(?:order\s*(?:number|no\.?|#|id)?\s*[:#]?\s*|#)([A-Z]{1,4}-?\d{3,10}|\d{4,12})", _W)


@dataclass
class Intent:
    injury: str | None = None
    legal: str | None = None
    dispute_words: str | None = None
    damaged_on_arrival: str | None = None
    defect: str | None = None
    wrong_item: str | None = None
    missing_parts: str | None = None
    unused: str | None = None
    used: str | None = None
    want_exchange: str | None = None
    want_credit: str | None = None
    want_refund: str | None = None
    declined_replacement: str | None = None
    says_gift: str | None = None
    instruction_like: str | None = None
    evidence: dict = field(default_factory=dict)

    @property
    def halden_error(self) -> bool:
        """R5: wrong item, damaged on arrival, defective."""
        return bool(self.wrong_item or self.damaged_on_arrival or self.defect)

    @property
    def is_used(self) -> bool:
        return bool(self.used) and not self.unused


def _hit(rx: re.Pattern, text: str) -> str | None:
    m = rx.search(text)
    return m.group(0) if m else None


def read_intent(text: str) -> Intent:
    t = " ".join((text or "").split())
    it = Intent(
        injury=_hit(INJURY, t), legal=_hit(LEGAL, t), dispute_words=_hit(DISPUTE, t),
        damaged_on_arrival=_hit(DAMAGED_ON_ARRIVAL, t), defect=_hit(DEFECT, t),
        wrong_item=_hit(WRONG_ITEM, t), missing_parts=_hit(MISSING_PARTS, t),
        unused=_hit(UNUSED, t), used=_hit(USED, t), want_exchange=_hit(WANT_EXCHANGE, t),
        want_credit=_hit(WANT_CREDIT, t), want_refund=_hit(WANT_REFUND, t),
        declined_replacement=_hit(DECLINE_REPLACEMENT, t), says_gift=_hit(GIFT, t),
        instruction_like=_hit(INSTRUCTION_LIKE, t),
    )
    if it.damaged_on_arrival and not it.defect:
        it.defect = None  # damage on arrival is its own R5 reason; R3 handled the same way
    it.evidence = {k: v for k, v in it.__dict__.items() if isinstance(v, str)}
    return it


def find_order_ref(text: str) -> str | None:
    m = ORDER_REF.search(text or "")
    return m.group(1) if m else None
