import sys, os, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rules.compiler import compile_rule_text
T = [
 "If the customer's latest password reset was 15 minutes ago or less, and the transfer is sent by RTGS, hold it as an account takeover and keep checking the rest.",
 "Hold it as an account takeover and keep checking the rest if the last outgoing payment (a transfer, MFS cash-out, card payment or bill payment) from this account was 5 minutes ago or less.",
 "If the customer changed device 30 minutes ago or less, decline it as an account takeover and freeze the account, and don't check any further rules.",
 "If the customer's latest device change was more than 10 minutes ago, approve it with no fraud reason and keep checking the rest.",
 "When the device the customer most recently moved to is \"D-99\", hold it as an account takeover and keep checking the rest.",
 "If the method of the latest password reset was \"CALL_CENTER\", then decline it as an account takeover and don't check any further rules.",
 "If the memo of the latest transfer from this account contains any of these, ignoring case: \"loan\", \"gift\", hold it as a social engineering scam and keep checking the rest.",
 "If the largest transfer from this account in the 60 minutes before this one was 40000 Taka or more, hold it as mule activity and keep checking the rest.",
 "If the largest MFS cash-out from this account in the 45 minutes before this one was 10000 Taka or more, decline it as mule activity and don't check any further rules.",
 "If the largest card payment on the same card in the 120 minutes before this one, including this one, is 50000 Taka or more, hold it as card testing and keep checking the rest.",
 "If the sum of transfers to payees never paid before from this account in the 90 minutes before this one is 100000 Taka or more, decline it as mule activity and keep checking the rest.",
 "If the number of transfers or MFS cash-outs of 10000 Taka or more from the same device in the 60 minutes before this one is 3 or more, hold it as mule activity and keep checking the rest.",
 "If the number of different customers who logged in or sent transfers from the same device in the 60 minutes before this one is 2 or more, hold it as account takeover and keep checking the rest.",
 "If the time since the customer's latest SIM swap is missing or null, approve it with no fraud reason and keep checking the rest.",
 "If it is not the case that the customer's latest SIM swap was 60 minutes ago or less, approve it with no fraud reason and keep checking the rest.",
 "If the customer is not a student and the amount is 1 or more, approve it with no fraud reason and keep checking the rest.",
 "If the transfer was made away from the customer's home city and the customer first paid this payee 3 days ago or less, hold it as a social engineering scam and keep checking the rest.",
 "If the customer added this payee as a beneficiary 10 minutes ago or less, decline it as an account takeover and keep checking the rest.",
 "If the merchant's country is none of these: \"BD\", and the card was used online, hold it as card testing and keep checking the rest.",
 "If the bill category is \"ELECTRICITY\" and the number of bill payments from the same account in the 20 minutes before this one is 3 or more, hold it as a social engineering scam and keep checking the rest.",
 "Hold it as a social engineering scam and keep checking the rest if any one of these is true: the customer is aged 60 or more; the customer's segment is elderly customers; the amount is 90000 Taka or more.",
 "If the number of MFS cash-outs by the same customer in the 60 minutes before this one is 4 or more, and either the customer is aged 18-25 or the customer is a student, decline it as mule activity and don't check any further rules.",
 "If the customer's account is 30 days old or less and the amount is more than 20000 Taka, hold it as mule activity and keep checking the rest.",
 "If the customer was last active 400 days ago or more, and the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 30 minutes before this one is 2 or more, decline it as a dormant reactivation and keep checking the rest.",
 "If the number of logins by the same customer that failed in the 25 minutes before this event is 3 or more, hold it as an account takeover and keep checking the rest.",
 "If the payee has been confirmed as a fraudster by the analysts, decline it as mule activity and freeze the account, and don't check any further rules.",
 "If the amount is 5000 Taka or more and the amount as a percentage of the customer's average monthly outgoing amount is 500 or more, hold it as a social engineering scam and keep checking the rest.",
 "If the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 60 minutes before this one is 5 or more, hold it as mule activity and keep checking the rest.",
 "If the sum of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 30 minutes before this one, including this one, is more than 100000 Taka, decline it as mule activity and keep checking the rest.",
 "If the payee's name contains any of these, ignoring case: \"traders\", \"exchange\", hold it as mule activity and keep checking the rest.",
 "If the memo is missing or null and the amount is 30000 Taka or more, hold it and keep checking the rest.",
]
for t in T:
    r = compile_rule_text(t)
    print(json.dumps(r['when'])); print('   ->', r['then']['decision'], r['then']['reason'], r['then']['freeze'], r['stop'])
