# U2 SMS/WhatsApp outbox
Goal: senders and family get a text on funding received, evidence added, payout sent, bank transfer confirmed or rejected.
Design: table messages(user_id, channel, to_phone, body, status queued|sent|failed, error, created_at). notify() also enqueues a message when the user has a phone. A background sender uses a provider: Mock (marks sent, default) or AfricasTalking SMS (env AT_USERNAME, AT_API_KEY; UNTESTED). Admin page "Messages" lists them with retry.
Done when: [ ] message queued per notify for users with phone [ ] mock sends [ ] failures retry once [ ] admin list + retry [ ] tests [ ] no phone numbers in logs.
