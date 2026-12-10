import sys, os, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rules.compiler import compile_rule_text
T = [
 "If the number of different devices used for logins by the same customer in the 60 minutes before this one is 3 or more, and the amount is more than 20000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
 "Decline it as mule activity and don't check any further rules when the number of different accounts that sent transfers to the same payee account in the 60 minutes before this one, not counting this one, is 3 or more.",
 "Hold it as mule activity and keep checking the rest if the number of different accounts that sent transfers to the same payee account in the 15 minutes before this one, including this one, is at least 3.",
 "If the card has made 4 or more card payments in the 10 minutes before this one, and the card payment is at most 100 Taka, decline it as card testing, freeze the account, and don't check any further rules.",
 "If the number of card payments of at most 100 Taka from the same card in the 10 minutes before this one is 3 or more, then decline it as card testing and keep checking the rest.",
 "Hold it as a social engineering scam when the customer is aged 60 or more, the payee is something other than a payee they have paid before ... and the amount is 25000 Taka or more, and keep checking the rest.",
 "If it is not the case that both the customer's segment is elderly customers and the amount is 5000 Taka or less, then approve it with no fraud reason and don't check any further rules.",
 "Decline it as a dormant reactivation when the customer was last active 365 days or more ago and the sum of outgoing payments in the 30 minutes before this one is more than 100000 Taka, and keep checking the rest.",
 "If the memo contains any of these, ignoring case: \"urgent\", \"gift\", \"loan\", then hold it as a social engineering scam and keep checking the rest.",
 "If the rail is one of \"NPSB\", \"RTGS\" and the amount as a percentage of the customer's average monthly outgoing amount is 300 or more, decline it as an account takeover and don't check any further rules.",
 "If the available balance is less than 1000 Taka and the hour of the day is 2 or more, approve it with no fraud reason and keep checking the rest.",
 "If the risk score is more than 70, hold it as mule activity and keep checking the rest.",
 "When the customer's most recent password reset was 30 minutes ago or less and the transfer is to a payee who has been confirmed as a fraudster, decline it as an account takeover and freeze the account, and don't check any further rules.",
 "If the number of different MFS agents used for cash-outs from the same account in the 90 minutes before this one, including this one, is 3 or more, then hold it as mule activity and keep checking the rest.",
 "If the number of failed logins by the same customer in the 20 minutes before this event is 3 or more, or the number of failed logins on the same device in the 30 minutes before this event is 4 or more, hold it as an account takeover and keep checking the rest.",
 "If the sum of transfers and logins ... in the 60 minutes before this event by the same customer is 50000 Taka or more, hold it and keep checking the rest.",
]
for t in T:
    r = compile_rule_text(t)
    print(json.dumps(r['when'])); print('   ->', r['then'], r['stop']); print()
