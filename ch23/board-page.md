# Kestrel Payments: SRE agent programme, year one (board page)

**Reliability.** Median time to detect fell from 38 to 14 minutes and median time to mitigate from 71 to 34, both confirmed by engineers. Alert precision rose from 7% to 44%. One incident was caused by an agent, in August, on the payments path; the action was demoted and the Bound corrected.

**Toil.** Toil fell from 34% to 17% of SRE time, measured from tickets.

**Authority.** 3 actions run autonomously within Bounds (1,100 executions); 2 demotions this year. No agent identity holds cluster-admin (4 at the start); 31 scoped roles.

**Cost.** Savings proposed $1,900,000; realised $1,200,000, measured on the bill. A median investigation costs $0.90; the spend contract caps one at $40.

**Decisions requested.** (1) Approve the programme for year two at the current team size. (2) Approve the payments-path restart action returning to act within bounds only after it passes the shadow standard again. (3) Note that realised savings, not proposed, are the cost measure from now on.
