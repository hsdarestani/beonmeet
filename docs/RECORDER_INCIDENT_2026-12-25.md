# December 25 recorder incident

## Confirmed sequence (UTC)

Both jobs landed on port 9126 (beonmeet-worker-five, paired with beonmeet-chrome-single). The primary browser had 230 tasks allowed, versus 450 on each peer. Chrome logged pthread_create EAGAIN immediately before both incident pages crashed. Its current cgroup showed two PID limit hits after its 07:48 restart. Those counters cannot establish the count before that restart.

- First request at 06:39:09. The application detected signed-in prejoin and clicked Join now. Entry logic ran but Chrome failed to create a thread at 06:39:33 and the page crashed at 06:39:34. Prejoin failed on retry. Another thread failure and page crash occurred at 06:41:55. A disconnected target was treated as a retryable DOM check until the wait expired at 06:51:52. The controller reported idle without handoff at 06:54:36, 927 seconds after request.
- Second request at 11:23:55. Chrome thread failures at 11:24:00 and 11:24:01 preceded a page crash at 11:24:02. The worker logged Ask to join but no confirmed knock. Its lobby observer waited from 11:24:03 until 11:34:03. Neither a host rejection nor a completed recording was established.
- The guest-access warning was driven by a 180-second timer. It had no evidence about host policy. The watchdog tested prejoin only. One primary browser advertised five jobs. The shared production pool had five URLs for each tier and zero separate reserved premium slots.
- Lane 3 had one OOM kill and repeated probe timeouts. Its last OOM time was not established. An idle, leased restart restored prejoin. Lane 2 had an inconclusive account check, a session marker and inconsistent room errors. A cookie alone is not proof of sign-in.
- At 11:28:55 host available memory was 12,392 MiB, swap used was 1,048 MiB, disk free was 22.9 GB, one-minute load was 1.12 and host DNS resolved Meet. These are sample values after the first incident.

## Evidence

- [Capacity, signals and host snapshot](https://github.com/hsdarestani/beonmeet/actions/runs/51777937121)
- [Worker lifecycle and DOM classifications](https://github.com/hsdarestani/beonmeet/actions/runs/51778015912)
- [Container limits](https://github.com/hsdarestani/beonmeet/actions/runs/51778151110)
- [Chrome thread and page crash correlation](https://github.com/hsdarestani/beonmeet/actions/runs/51778233294)
- [Live limit update](https://github.com/hsdarestani/beonmeet/actions/runs/51778296072)
- [Recovery](https://github.com/hsdarestani/beonmeet/actions/runs/51778348685)
- [Release](https://github.com/hsdarestani/beonmeet/actions/runs/51779472166)

## Operator checks

Keep each browser at 450 tasks on recreation. The monitor fails closed below that ceiling or below 100 spare tasks. Verify the per-lane lock, an idle worker and the correct persistent profile before browser maintenance. Never copy cookies. For a confirmed challenge, sign in through the protected private browser console for the affected profile and complete Google's challenge. Wait for fresh authenticated prejoin and a successful controlled recording before accepting the lane.

The controller reserves credit before dispatch. Only persisted media can trigger the recording notice. An idle observation alone cannot authorize reassignment. The current failover requires a manual job under four minutes, an explicit infrastructure failure, two idle observations, no waiting or capture, no pending or completed delivery, and an absent or provably empty spool folder. Uncertain POST outcomes keep the original owner. Delivery accounting uses the existing owner and stable filename transaction after verified media delivery.

The daily canary rotates one private room, checks spare capacity and holds its browser lease. The QA recorder uses an isolated private callback sink and temporary output. A pass requires joined evidence, saved chunk bytes, upload, both media tracks and decoding. A deferred run proves nothing. This test excludes actual Telegram, wallet and customer scheduling. Repeated consented recordings with a second participant and independently verified sound, delivery and wallet entries are still required.

## Release correction and customer audit

The first release inserted a Node crash guard into browser-side capture after a line-offset change. A [diagnostic canary](https://github.com/hsdarestani/beonmeet/actions/runs/51780127437) reproduced a deadPage ReferenceError. The [idle-only correction](https://github.com/hsdarestani/beonmeet/actions/runs/51780267200) verified the fixed worker SHA-256 8e560df16f345b7541c1a63c9577742e30031d8f47082c86030d20fec1878573 on all five workers. The [assignment audit](https://github.com/hsdarestani/beonmeet/actions/runs/51780359328) found zero production assignments during that window. The [first corrected test](https://github.com/hsdarestani/beonmeet/actions/runs/51780344680) decoded a 35-second VP8/Opus recording. [Read-only incident accounting](https://github.com/hsdarestani/beonmeet/actions/runs/51780670291) found no recording debit on either affected account that day through the query time. No customer data or credit was changed.
